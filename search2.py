"""Search agent, version 2.

Same idea as search.py (read my whole turn with a beam, then the
opponent's reply over re-dealt hidden hands), with:

* any Model (features v1 or v2, any net size) - see model.py;
* a stronger opponent model: the opponent's reply can itself be a small
  beam search over its whole turn (`opp_width` > 0) instead of a
  one-action-at-a-time greedy policy;
* no needless reshuffling inside simulations (they are already
  determinised), which made the old search ~3x slower;
* exploration for self-play: in the first `explore_turns` turns the plan
  is sampled among the best ones (softmax with temperature `temp`).
"""
import math
import random

import numpy as np

from agent import mull_candidates, mull_feat
from engine import Game

MAX_DEPTH = 30
USE_PRUNE = True   # prune() on (off only for A/B tests)


def det_clone(g, pi, hand=None, weights=None):
    """Clone in which pi sees nothing hidden: own deck order and the
    opponent's hand/deck are re-dealt at random.
    hand: None   every unseen card equally likely (the original search);
          "known" cards known to be in the opponent's hand stay there,
                 the other hand cards are re-dealt (with `weights`, a dict
                 card -> relative weight, if given: hand reading);
          "oracle" the opponent's true hand is kept (cheating: an upper
                 bound for what hand reading can give)."""
    c = g.clone()
    me, op = c.P[pi], c.P[1 - pi]
    c.rng.shuffle(me.deck)
    if hand == "oracle":
        c.rng.shuffle(op.deck)
        return c
    pool = op.deck + op.hand
    if hand is None:
        c.rng.shuffle(pool)
        n = len(op.hand)
        op.hand, op.deck = pool[:n], pool[n:]
        return c
    known = []
    for k in op.known:
        if k in pool:
            pool.remove(k)
            known.append(k)
    n = len(op.hand) - len(known)
    if weights is None:
        c.rng.shuffle(pool)
        drawn = pool[:n]
        pool = pool[n:]
    else:
        ws = [weights[k] for k in pool]
        drawn = []
        for _ in range(n):
            r = c.rng.random() * sum(ws)
            j = 0
            while j < len(ws) - 1 and r >= ws[j]:
                r -= ws[j]
                j += 1
            drawn.append(pool.pop(j))
            ws.pop(j)
        c.rng.shuffle(pool)
    op.hand, op.deck, op.known = known + drawn, pool, known
    return c


def sig(c, pi):
    me, op = c.P[pi], c.P[1 - pi]
    return (
        c.active, c.winner, tuple(sorted(me.hand)), me.ink, me.ink_ready, me.ink_used, me.ink_extra,
        me.lore, op.lore, len(me.deck), len(op.hand), op.ink,
        tuple(sorted((x.key, x.exerted, x.damage, x.loc is not None, x.dry, x.tmpS, x.rush_t, x.alert_t, x.noquest_t)
                     for x in me.chars)),
        tuple(sorted((x.key, x.exerted) for x in me.items)),
        tuple(sorted((x.key, x.damage) for x in me.locs)),
        tuple(sorted((x.key, x.exerted, x.damage, x.tmpS) for x in op.chars)),
        tuple(sorted(x.key for x in op.items)), tuple(sorted((x.key, x.damage) for x in op.locs)),
        tuple(sorted(me.discard)), tuple(sorted(op.discard)),
        tuple(p["kind"] for p in c.pending), me.lock_actions, me.lock_items, op.lock_actions, op.lock_items,
    )



def prune(s, acts):
    """Moves the search never makes, because waiting is never worse and the
    value net cannot see why (it does not value next turn's choices).
    Diablo - Devoted Herald's shift (discard an action, no ink): only onto a
    Diablo that has already acted (the herald comes in exerted, so its draw
    works in the opponent's turn) or that can still act this turn. Onto a
    Diablo played this turn it gains nothing now, and next turn the action
    to discard can be chosen with one more card drawn. Never onto another
    herald (same card, an action lost for nothing)."""
    if not USE_PRUNE:
        return acts
    out = []
    for a in acts:
        if a[0] == "play" and a[1] == "diablo_herald" and a[2] == "shift":
            base = next((x for x in s.P[s.active].chars if x.uid == a[3]), None)
            if base is not None and (base.key == "diablo_herald" or not (base.dry or base.exerted)):
                continue
        out.append(a)
    return out or acts


def idle_shift(c, pi, root_uids):
    """A herald shifted in this turn that ends the turn ready: an action
    was discarded for nothing that waiting would not also give."""
    return any(x.key == "diablo_herald" and x.under and x.uid not in root_uids and not x.exerted
               for x in c.P[pi].chars)


def draw_first(root, pi, path):
    """Draw first, then choose. The beam reads one imagined order of my
    deck, so a plan "knows" its draws and puts them anywhere in the turn.
    This moves the first part of the plan that draws (or looks at my deck)
    as early as it can go while the turn still ends in the same position,
    so the rest is chosen with the real card in hand.
    Returns (path, n): n = the steps up to and including that draw
    (len(path) if the plan draws nothing)."""
    c = root.clone()
    blocks = []                       # [start, stop, draws]: a move and the choices it asks for
    for i, (_, a) in enumerate(path):
        if c.winner is not None or c.active != pi or a not in c.legal_actions():
            return path, len(path)
        if not c.pending or not blocks:
            blocks.append([i, i + 1, False])
        else:
            blocks[-1][1] = i + 1
        n = len(c.P[pi].deck)
        c.step(a)
        if a[0] != "end" and len(c.P[pi].deck) < n:
            blocks[-1][2] = True
    j = next((b for b, blk in enumerate(blocks) if blk[2]), None)
    if j is None:
        return path, len(path)
    if c.winner is not None:
        return path, blocks[j][1]
    end = sig(c, pi)
    for b in range(j):                # the earliest place first
        order = blocks[:b] + [blocks[j]] + blocks[b:j] + blocks[j + 1:]
        c = root.clone()
        new = []
        for s0, s1, _ in order:
            for t in range(s0, s1):
                a = path[t][1]
                if c.winner is not None or c.active != pi or a not in c.legal_actions():
                    new = None
                    break
                new.append((sig(c, pi), a))
                c.step(a)
            if new is None:
                break
        if new is not None and c.winner is None and sig(c, pi) == end:
            return new, sum(s1 - s0 for s0, s1, _ in order[:b + 1])
    return path, blocks[j][1]


def muse_then_song(path):
    """The plan plays the Muses and, after it, a song (whose play triggers the Muses' bounce)."""
    from engine4 import DEFS        # the Muses exist in the four-deck engine only
    seen = False
    for _, a in path:
        if a[0] == "play":
            if a[1] == "muses":
                seen = True
            elif seen and a[1] in DEFS and DEFS[a[1]].song:
                return True
    return False


def beam_turn(model, root, pi, width, want_paths=True, prior=0.0, ban=None, keep_ink=()):
    """Explore pi's turn from `root` (a determinised clone).
    Returns a list of (end_state, path) with distinct end states; path is a
    list of (sig before action, action) when want_paths.
    prior > 0 (needs policy nets): the beam keeps the children with the best
    value + prior * log(policy probability of the move among its siblings).
    ban: a card key that is neither played nor inked this turn (exploration:
    "hold this card").
    keep_ink: card keys not put into the inkwell while another card could be
    (a play-time rule, for A/B tests of the search's ink choice)."""
    side = root.P[pi].side
    use_prior = prior > 0 and model.pnets is not None
    beam = [(root, [])]
    finals = []
    for _ in range(MAX_DEPTH):
        children, parent, seen = [], [], set()
        for bi, (s, path) in enumerate(beam):
            s_sig = sig(s, pi) if want_paths else None
            acts = prune(s, s.legal_actions())
            if ban is not None:
                kept = [a for a in acts if not (a[0] in ("play", "ink") and a[1] == ban)]
                acts = kept or acts
            if keep_ink:
                inks = [a for a in acts if a[0] == "ink"]
                if any(a[1] not in keep_ink for a in inks):
                    acts = [a for a in acts if not (a[0] == "ink" and a[1] in keep_ink)]
            for a in acts:
                c = s.clone()
                c.step(a)
                p2 = path + [(s_sig, a)] if want_paths else path
                if c.winner is not None or c.active != pi:
                    finals.append((c, p2))
                    continue
                k = sig(c, pi)
                if k in seen:
                    continue
                seen.add(k)
                children.append((c, p2))
                parent.append(bi)
        if not children:
            break
        if len(children) > width:
            if use_prior:
                v, z = model.values_logits(side, pi, [c for c, _ in children])
                parent = np.asarray(parent)
                lp = np.empty(len(z))
                for b in np.unique(parent):
                    m = parent == b
                    zz = z[m]
                    lp[m] = zz - (zz.max() + np.log(np.exp(zz - zz.max()).sum()))
                v = v + prior * lp
            else:
                v = model.values(side, pi, [c for c, _ in children])
            order = np.argsort(-v)[:width]
            beam = [children[i] for i in order]
        else:
            beam = children
    if not finals:
        finals = beam[:1]
    uniq, seen = [], set()
    for c, p in finals:
        if c.winner is not None:
            k = ("win", c.winner, len(p))
        else:
            k = sig(c, pi)
        if k not in seen:
            seen.add(k)
            uniq.append((c, p))
    return uniq


def greedy_turn(model, c, pi_opp, use_policy=False):
    """The opponent plays its turn one action at a time (1-ply): the move
    whose next position its value net likes best, or (use_policy, with
    policy nets) the move its policy net rates highest."""
    side = c.P[pi_opp].side
    use_policy = use_policy and model.pnets is not None
    n = 0
    # a move back to a position already passed is dropped: with free moves (Carl's House) the
    # opponent shuffled characters between locations up to the 200-move cap, and one advice
    # took 25 min on duels.ink (12/12)
    seen = {sig(c, pi_opp)}
    while c.winner is None and c.active == pi_opp and n < 200:
        acts = prune(c, c.legal_actions())
        if len(acts) == 1:
            c.step(acts[0])
        else:
            kids = []
            for a in acts:
                x = c.clone()
                x.step(a)
                if x.winner is None and x.active == pi_opp and sig(x, pi_opp) in seen:
                    continue
                kids.append(x)
            if not kids:
                c.step(("end",) if ("end",) in acts else acts[0])
                n += 1
                continue
            if len(kids) == 1:
                c = kids[0]
                seen.add(sig(c, pi_opp))
                n += 1
                continue
            if use_policy:
                v = model.values_logits(side, pi_opp, kids)[1]
            else:
                v = model.values(side, pi_opp, kids)
            c = kids[int(np.argmax(v))]
            seen.add(sig(c, pi_opp))
        n += 1
    return c


def beam_opp_turn(model, c, pi_opp, width):
    """The opponent reads its own whole turn (beam), no further lookahead."""
    side = c.P[pi_opp].side
    finals = beam_turn(model, c, pi_opp, width, want_paths=False)
    for s, _ in finals:
        if s.winner == pi_opp:
            return s
    v = model.values(side, pi_opp, [s for s, _ in finals])
    return finals[int(np.argmax(v))][0]


class SearchAgent2:
    def __init__(self, model, width=8, topk=4, dets=3, opp_width=0, eps=0.0, rng=None,
                 explore_turns=0, temp=0.0, mull_eps=0.0, opp_model=None, prior=0.0, opp_policy=False,
                 hand=None, hand_model=None, redraw=False, alt_p=0.0, hold_p=0.0):
        self.model = model
        self.opp_model = opp_model or model   # how I imagine the opponent plays
        self.width, self.topk, self.dets, self.opp_width = width, topk, dets, opp_width
        self.eps = eps
        self.rng = rng or random.Random()
        self.explore_turns = explore_turns
        self.temp = temp
        self.mull_eps = mull_eps
        self.prior = prior              # policy prior in my own beam (0 = off)
        self.opp_policy = opp_policy    # imagine the opponent's moves with its policy net
        self.hand = hand                # how the opponent's hand is re-dealt (see det_clone)
        self.hand_model = hand_model    # hand reading (hand.HandModel); needs hand="known"
        # redraw: judge each candidate plan over fresh deals of my own deck as
        # well (the beam itself reads one imagined deck order, so it "knows"
        # what it will draw mid-turn). The plan is replayed in each deal; when
        # a step needs a card that this deal did not draw, the rest of the
        # turn is played 1-ply with what was drawn. Plans that rely on a lucky
        # draw lose value; drawing first and then choosing gains it.
        self.redraw = redraw
        # exploration for self-play: with probability alt_p a plan is taken
        # among the 2nd/3rd best; with probability hold_p per turn one card
        # that could be played is held back for the whole turn (tries
        # "waiting", which the search otherwise never does)
        self.alt_p, self.hold_p = alt_p, hold_p
        self.hold = (None, None)
        self.plan = []
        self.last_mull = None
        self.stats = {"plans": 0}

    # ------------------------------------------------------------ mulligan
    def mulligan(self, g):
        pi = g.decider()
        side = g.P[pi].side
        hand = list(g.P[pi].hand)
        cands = mull_candidates(hand)
        rnd = bool(self.mull_eps and self.rng.random() < self.mull_eps)
        if rnd:
            j = self.rng.randrange(len(cands))
        else:
            q = self.model.mnets[side].predict([mull_feat(side, hand, c, g.first == pi) for c in cands])
            j = int(np.argmax(q))
        self.last_mull = (side, hand, cands[j], g.first == pi, rnd)
        return cands[j]

    # ---------------------------------------------------------------- act
    def act(self, g):
        pi = g.decider()
        acts = g.legal_actions()
        if len(acts) == 1:
            self.plan = []
            return acts[0]
        if self.eps and self.rng.random() < self.eps:
            self.plan = []
            return self.rng.choice(acts)
        if self.plan:
            s, a = self.plan[0]
            if s == sig(g, pi) and a in acts:
                self.plan.pop(0)
                return a
        self.plan = self.plan_turn(g, pi)
        s, a = self.plan.pop(0)
        if a not in acts:      # should not happen
            self.plan = []
            return self.rng.choice(acts)
        return a

    # draw first, then choose (see draw_first); the plan is cut after the
    # draw so that the rest is planned again with the card actually drawn
    draw_first = True
    use_prune = True     # prune() and idle_shift() (see there)
    ink_keep = frozenset()   # card keys kept out of the inkwell while another card can go (beam_turn keep_ink)
    muse_song_bonus = 0.0    # added to a plan's value when it plays the Muses and then a song in the same turn (A/B of a human line)

    def evaluate_plans(self, g, pi, ban=None):
        """Returns [(value, end_state, path)] for the candidate plans, best
        first. With draw_first, each path starts with its draw where that
        changes nothing in the imagined deal, and self.cuts[i] is the number
        of steps of path i up to and including that draw."""
        global USE_PRUNE
        USE_PRUNE = self.use_prune
        res = self._evaluate_plans(g, pi, ban)
        if not self.draw_first:
            self.cuts = [len(p) for _, _, p in res]
            return res
        out, self.cuts = [], []
        for v, c, p in res:
            p, n = draw_first(self.root, pi, p)
            out.append((v, c, p))
            self.cuts.append(n)
        return out

    def _evaluate_plans(self, g, pi, ban=None):
        self.stats["plans"] += 1
        side = g.P[pi].side
        hw = self.hand_model.weights(g, pi) if self.hand_model is not None else None
        root = det_clone(g, pi, self.hand, hw)
        uniq = beam_turn(self.model, root, pi, self.width, prior=self.prior, ban=ban, keep_ink=self.ink_keep)
        root_uids = {x.uid for x in root.P[pi].chars}
        if USE_PRUNE:
            uniq = [u for u in uniq if not idle_shift(u[0], pi, root_uids)] or uniq
        self.root = root
        wins = [(c, p) for c, p in uniq if c.winner == pi]
        if wins and not (self.redraw and self.dets > 0):
            return [(1.0, wins[0][0], wins[0][1])]
        if wins:
            for c, p in wins:   # a win that does not depend on what I draw
                if all(self.replay(g, pi, p, hw).winner == pi for _ in range(self.dets)):
                    return [(1.0, c, p)]
        v_end = self.model.values(side, pi, [c for c, _ in uniq])
        bon = np.zeros(len(uniq))
        if self.muse_song_bonus:
            bon = np.array([self.muse_song_bonus if muse_then_song(p) else 0.0 for _, p in uniq])
        order = list(np.argsort(-(v_end + bon))[: self.topk])
        if len(order) == 1 or self.dets == 0:
            return [(float(v_end[i] + bon[i]), uniq[i][0], uniq[i][1]) for i in order]
        res = []
        for i in order:
            c0, path = uniq[i]
            if c0.winner is not None and not (self.redraw and c0.winner == pi):
                res.append((0.0, c0, path))
                continue
            vals, ends = [], []
            for _ in range(self.dets):
                e = self.replay(g, pi, path, hw) if self.redraw else c0
                ends.append(e)
                if e.winner is not None:
                    vals.append(e)
                    continue
                c = det_clone(e, pi, self.hand, hw)
                if self.opp_width > 0:
                    c = beam_opp_turn(self.opp_model, c, 1 - pi, self.opp_width)
                else:
                    c = greedy_turn(self.opp_model, c, 1 - pi, use_policy=self.opp_policy)
                vals.append(c)
            vv = self.model.values(side, pi, vals)
            ve = float(np.mean(self.model.values(side, pi, ends))) if self.redraw else float(v_end[i])
            res.append((0.7 * float(np.mean(vv)) + 0.3 * ve + float(bon[i]), c0, path))
        res.sort(key=lambda r: -r[0])
        return res

    def replay(self, g, pi, path, hw):
        """Plays the plan `path` in a fresh deal (own deck order and the
        opponent's hand); where a step is not possible in this deal, the
        rest of the turn is played 1-ply by my value net."""
        c = det_clone(g, pi, self.hand, hw)
        for _, a in path:
            if c.winner is not None or c.active != pi:
                return c
            if a not in c.legal_actions():
                break
            c.step(a)
        if c.winner is None and c.active == pi:
            c = greedy_turn(self.model, c, pi)
        return c

    def plan_turn(self, g, pi):
        ban = None
        if self.hold_p:
            if self.hold[0] != g.turn and not g.pending:
                card = None
                if self.rng.random() < self.hold_p:
                    cards = sorted({a[1] for a in g.legal_actions() if a[0] == "play"})
                    card = self.rng.choice(cards) if cards else None
                self.hold = (g.turn, card)
            if self.hold[0] == g.turn:
                ban = self.hold[1]
        res = self.evaluate_plans(g, pi, ban=ban)
        j = 0
        if self.alt_p and len(res) > 1 and self.rng.random() < self.alt_p:
            j = self.rng.randrange(1, min(3, len(res)))
        elif (self.temp > 0 and len(res) > 1 and g.P[pi].turns_taken < self.explore_turns):
            vs = np.array([r[0] for r in res])
            w = np.exp((vs - vs.max()) / self.temp)
            j = self.rng.choices(range(len(res)), weights=w)[0]
        return list(res[j][2])[: max(1, self.cuts[j])]


class OnePlyAgent:
    """No search: plays the move whose next position its policy net (or,
    with use_policy=False, its value net) rates highest."""

    def __init__(self, model, use_policy=True):
        self.model, self.use_policy = model, use_policy and model.pnets is not None
        self.last_mull = None

    def mulligan(self, g):
        pi = g.decider()
        side = g.P[pi].side
        hand = list(g.P[pi].hand)
        cands = mull_candidates(hand)
        q = self.model.mnets[side].predict([mull_feat(side, hand, c, g.first == pi) for c in cands])
        j = int(np.argmax(q))
        self.last_mull = (side, hand, cands[j], g.first == pi, False)
        return cands[j]

    def act(self, g):
        pi = g.decider()
        acts = g.legal_actions()
        if len(acts) == 1:
            return acts[0]
        side = g.P[pi].side
        kids = []
        for a in acts:
            x = g.clone()
            x.step(a)
            kids.append(x)
        if self.use_policy:
            v = self.model.values_logits(side, pi, kids)[1]
        else:
            v = self.model.values(side, pi, kids)
        return acts[int(np.argmax(v))]


def policy_sample(g, pi, feat):
    """The children of a decision, as features seen by pi (float16 rows), with
    the legal moves in the same order. None when there is only one move."""
    acts = g.legal_actions()
    if len(acts) < 2:
        return None, acts
    rows = []
    for a in acts:
        x = g.clone()
        x.step(a)
        rows.append(feat(x, pi))
    return np.asarray(rows, np.float16), acts


def play_game2(agents, seed=None, first=None, log=False, record_feat=None, max_steps=4000, teacher=None,
               record_policy=None, record_hand=None):
    """agents: dict side -> agent. record_feat: dict side -> featurizer; if
    given, the position after each decision is recorded for that side
    (and, with a teacher model, the teacher's value of it under "tv_<side>").
    record_policy: dict side -> featurizer; if given, every decision with
    more than one legal move is recorded as (children features, index of the
    move played) under "P_<side>" (policy-net training data).
    record_hand: a function (g, pi) -> sample; if given, called at the first
    decision of each turn for the player to move (hand-reading training
    data, under "H_<side>").
    Returns (game, samples, mulligans)."""
    g = Game(seed=seed, first=first, log=log)
    for p in g.P:
        p.stats = {}
    samples = {"ES": [], "RS": [], "tv_ES": [], "tv_RS": [], "P_ES": [], "P_RS": [], "H_ES": [], "H_RS": []}
    last_turn = None
    mulls = []
    for _ in range(2):
        ag = agents[g.P[g.decider()].side]
        put = ag.mulligan(g)
        lm = getattr(ag, "last_mull", None)
        if lm is not None:
            mulls.append(lm)
        g.do_mulligan(put)
    n = 0
    while g.winner is None and n < max_steps:
        pi = g.decider()
        side = g.P[pi].side
        if record_hand is not None and g.turn != last_turn and pi == g.active and not g.pending:
            samples["H_" + side].append(record_hand(g, pi))
            last_turn = g.turn
        if record_policy is not None:
            rows, acts = policy_sample(g, pi, record_policy[side])
        a = agents[side].act(g)
        if record_policy is not None and rows is not None:
            samples["P_" + side].append((rows, acts.index(a)))
        if log:
            g.logs.append(f"T{g.turn} {g.P[g.active].side} L{g.P[0].lore}-{g.P[1].lore}: {g.describe(a)}")
        g.step(a)
        if record_feat is not None and g.winner is None:
            samples[side].append(record_feat[side](g, pi))
            if teacher is not None:
                samples["tv_" + side].append(float(teacher.values(side, pi, [g])[0]))
        n += 1
    return g, samples, mulls
