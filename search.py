"""Search agent: reads its whole turn, then the opponent's reply.

1. Turn search (beam): every sequence of its own actions up to "end turn"
   is explored, keeping the best `width` partial sequences at each depth
   (scored by the value net). Identical positions reached by different
   orders are merged.
2. Opponent reply: for the `topk` best end-of-turn positions, the hidden
   opponent hand is re-dealt `dets` times from the cards it could hold
   (its deck list minus what is public), the opponent plays its turn with
   the fast 1-ply policy, and the position at the start of our next turn is
   scored. The plan with the best average is chosen.

The plan is followed action by action and recomputed whenever the real
game diverges from what was simulated (e.g. a card drawn is different).
"""
import random

import numpy as np

from agent import FEAT, NetAgent, hidden_clone, mull_feat, mull_candidates

MAX_DEPTH = 30


def det_clone(g, pi):
    """Clone in which pi sees nothing hidden: own deck order and the
    opponent's hand/deck are re-dealt at random."""
    c = g.clone()
    me, op = c.P[pi], c.P[1 - pi]
    c.rng.shuffle(me.deck)
    pool = op.deck + op.hand
    c.rng.shuffle(pool)
    n = len(op.hand)
    op.hand, op.deck = pool[:n], pool[n:]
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


class SearchAgent:
    def __init__(self, nets, mull_nets, width=6, topk=3, dets=2, eps=0.0, rng=None):
        self.nets = nets
        self.mull_nets = mull_nets
        self.width, self.topk, self.dets = width, topk, dets
        self.eps = eps
        self.rng = rng or random.Random()
        self.fast = NetAgent(nets, eps=0.0, rng=self.rng)
        self.plan = []       # list of (expected sig before action, action)
        self.stats = {"plans": 0, "evals": 0}

    # ------------------------------------------------------------ mulligan
    def mulligan(self, g):
        pi = g.decider()
        side = g.P[pi].side
        hand = list(g.P[pi].hand)
        cands = mull_candidates(hand)
        q = self.mull_nets[side].predict([mull_feat(side, hand, c, g.first == pi) for c in cands])
        return cands[int(np.argmax(q))]

    # --------------------------------------------------------------- value
    def _values(self, side, pi, states):
        out = np.zeros(len(states))
        idx, X = [], []
        for i, c in enumerate(states):
            if c.winner is not None:
                out[i] = 1.0 if c.winner == pi else 0.0
            else:
                idx.append(i); X.append(FEAT[side](c, pi))
        if X:
            out[idx] = self.nets[side].predict(X)
            self.stats["evals"] += len(X)
        return out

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
        self.plan = self._plan_turn(g, pi)
        s, a = self.plan.pop(0)
        if a not in acts:     # should not happen; fall back to 1-ply
            self.plan = []
            return self.fast.act(g)
        return a

    def _plan_turn(self, g, pi):
        self.stats["plans"] += 1
        side = g.P[pi].side
        root = det_clone(g, pi)
        beam = [(root, [])]           # (state, [(sig, action), ...])
        finals = []
        for _ in range(MAX_DEPTH):
            children, seen = [], set()
            for s, path in beam:
                s_sig = sig(s, pi)
                for a in s.legal_actions():
                    c = s.clone()
                    c.step(a)
                    p2 = path + [(s_sig, a)]
                    if c.winner is not None or c.active != pi:
                        finals.append((c, p2))
                        continue
                    k = sig(c, pi)
                    if k in seen:
                        continue
                    seen.add(k)
                    children.append((c, p2))
            if not children:
                break
            v = self._values(side, pi, [c for c, _ in children])
            order = np.argsort(-v)[: self.width]
            beam = [children[i] for i in order]
        if not finals:   # depth cap: should be rare
            s, path = beam[0]
            return path
        # dedupe finals, score end-of-turn positions
        uniq, seen = [], set()
        for c, p in finals:
            k = sig(c, pi)
            if k not in seen:
                seen.add(k); uniq.append((c, p))
        v_end = self._values(side, pi, [c for c, _ in uniq])
        wins = [i for i, (c, _) in enumerate(uniq) if c.winner == pi]
        if wins:
            return uniq[wins[0]][1]
        order = list(np.argsort(-v_end)[: self.topk])
        if len(order) == 1 or self.dets == 0:
            return uniq[order[0]][1]
        best, best_v = order[0], -1.0
        for i in order:
            c0, path = uniq[i]
            if c0.winner is not None:
                val = 0.0
            else:
                vals = []
                for _ in range(self.dets):
                    c = det_clone(c0, pi)
                    self._opp_turn(c, pi)
                    vals.append(self._values(side, pi, [c])[0])
                val = 0.7 * float(np.mean(vals)) + 0.3 * float(v_end[i])
            if val > best_v:
                best, best_v = i, val
        return uniq[best][1]

    def _opp_turn(self, c, pi):
        """Let the opponent play its turn with the fast policy."""
        n = 0
        while c.winner is None and c.active != pi and n < 200:
            a = self.fast.act(c)
            c.step(a)
            n += 1


def play_game_search(agents, seed=None, first=None, log=False, record=False, max_steps=4000):
    """Like agent.play_game, but can record (side, features) after each decision."""
    from engine import Game
    g = Game(seed=seed, first=first, log=log)
    for p in g.P:
        p.stats = {}
    samples = {"ES": [], "RS": []}
    for _ in range(2):
        ag = agents[g.P[g.decider()].side]
        g.do_mulligan(ag.mulligan(g))
    n = 0
    while g.winner is None and n < max_steps:
        pi = g.decider()
        side = g.P[pi].side
        a = agents[side].act(g)
        if log:
            g.logs.append(f"T{g.turn} {g.P[g.active].side} L{g.P[0].lore}-{g.P[1].lore}: {g.describe(a)}")
        g.step(a)
        if record and g.winner is None:
            samples[side].append(FEAT[side](g, pi))
        n += 1
    return g, samples
