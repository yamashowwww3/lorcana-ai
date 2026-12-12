"""Search agent and game loop for the four-deck AI (engine4).

The search is search2's (my whole turn read with a beam, the opponent's
reply over re-dealt hidden cards). What changes:
* positions are compared with a signature that also has engine4's new
  state (once-per-turn uses, Kida's -S, the next-card discounts);
* the mulligan is the model's (Model4.mull_values: any deck, any matchup);
* agents are given per player, not per deck (mirror matches work).
"""
import numpy as np

import search2
from engine4 import Game
from search2 import SearchAgent2, det_clone, mull_candidates, OnePlyAgent  # noqa: F401


def sig4(c, pi):
    me, op = c.P[pi], c.P[1 - pi]
    return (
        c.active, c.winner, tuple(sorted(me.hand)), me.ink, me.ink_ready, me.ink_used, me.ink_extra,
        me.lore, op.lore, len(me.deck), len(op.hand), op.ink, me.next_royal, me.next_loc,
        tuple(sorted((x.key, x.exerted, x.damage, x.loc is not None, x.dry, x.tmpS, x.rush_t, x.alert_t,
                      x.noquest_t, x.nt0 + x.nt1, x.once) for x in me.chars)),
        tuple(sorted((x.key, x.exerted, x.loc is not None) for x in me.items)),
        tuple(sorted((x.key, x.damage, x.once) for x in me.locs)),
        tuple(sorted((x.key, x.exerted, x.damage, x.tmpS, x.nt0 + x.nt1) for x in op.chars)),
        tuple(sorted(x.key for x in op.items)), tuple(sorted((x.key, x.damage) for x in op.locs)),
        tuple(sorted(me.discard)), tuple(sorted(op.discard)),
        tuple(p["kind"] for p in c.pending), me.lock_actions, me.lock_items, op.lock_actions, op.lock_items,
        # environment decks (envdecks4): constant in games of the four decks
        me.next_char, me.songs_t if me.side not in _FOUR else (),
        tuple(sorted((x.key, x.chal_t, x.rchal_t) for x in me.chars if x.chal_t or x.rchal_t)),
    )


_FOUR = frozenset(("ES", "RS", "AE", "AR"))


# beam_turn and SearchAgent2.act look `sig` up in search2's namespace
search2.sig = sig4


_HAND = None


def hand_model():
    global _HAND
    if _HAND is None:
        import os
        from mull_hand import HandModel
        # LORCANA_HAND_MODEL: the opening-hand model fitted with the model under test
        # (checkpoints/fourb/mull_hand_gNN.json, as the advisor uses), else the default one
        p = os.environ.get("LORCANA_HAND_MODEL")
        _HAND = HandModel.load(p) if p else HandModel.load()
    return _HAND


def opp_mix_of(side):
    from mull_hand import opp_mix_of as f
    return f(side)


class SearchAgent4(SearchAgent2):
    # mull_mode "net": the mulligan net alone picks what to put back.
    # mull_mode "value": the net's top `mull_top` choices are re-ranked by the
    # value net, on `mull_k` re-dealt starts of the game (below).
    mull_mode = "net"
    mull_samples = 64     # mull_mode "hand": random draws per option
    human_lam = 0.1       # mull_mode "hand_human": weight of the human prior (per card log-likelihood)
    mull_k = 8
    mull_top = 24

    def mulligan(self, g):
        pi = g.decider()
        me, op = g.P[pi], g.P[1 - pi]
        hand = list(me.hand)
        cands = mull_candidates(hand)
        rnd = bool(self.mull_eps and self.rng.random() < self.mull_eps)
        if rnd:
            # exploration: how many go back uniform in 0..7, then which ones
            # (uniform over the candidates would mostly put back 3 or 4)
            n = self.rng.randrange(len(hand) + 1)
            same = [i for i, c in enumerate(cands) if len(c) == n]
            j = self.rng.choice(same)
        elif self.mull_mode == "guide":
            # a human player's guidelines alone (mull_guide)
            from mull_guide import guide_put
            put = sorted(guide_put(me.side, hand))
            j = next(i for i, c in enumerate(cands) if sorted(c) == put)
        elif self.mull_mode in ("hand_guide", "hand_strict") and me.side in hand_model().p:
            # the opening-hand model chooses among the choices that keep to those guidelines
            # (hand_strict: and never puts back an inkable card costing 2 or less)
            from mull_guide import guide_ok
            strict = self.mull_mode == "hand_strict"
            res = hand_model().mulligan(me.side, hand, opp_mix_of(op.side), g.first == pi,
                                        samples=self.mull_samples, rng=self.rng)
            put = sorted(next((p for _, p in res if guide_ok(me.side, hand, p, strict)), res[0][1]))
            j = next(i for i, c in enumerate(cands) if sorted(c) == put)
        elif self.mull_mode == "hand_human" and me.side in hand_model().p:
            # the opening-hand model's value plus, weighted, how likely human players would be
            # to make that choice (human_mull: per-card put-back rates from kamishow games)
            from human_mull import human_prior
            hp = human_prior()
            first = g.first == pi
            res = hand_model().mulligan(me.side, hand, opp_mix_of(op.side), first,
                                        samples=self.mull_samples, rng=self.rng)
            if hp is not None:
                res = sorted(res, key=lambda r: -(r[0] + self.human_lam * hp.loglik(me.side, hand, r[1], first) / len(hand)))
            put = sorted(res[0][1])
            j = next(i for i, c in enumerate(cands) if sorted(c) == put)
        elif self.mull_mode == "hand_blind" and me.side in hand_model().p:
            # the opening-hand model without the opponent's deck (its shared weights only):
            # the mulligan of a player who has not seen the opponent's colours
            res = hand_model().mulligan(me.side, hand, {None: 1.0}, g.first == pi,
                                        samples=self.mull_samples, rng=self.rng)
            put = sorted(res[0][1])
            j = next(i for i, c in enumerate(cands) if sorted(c) == put)
        elif self.mull_mode == "hand" and me.side in hand_model().p:
            # the hand after the mulligan judged by the opening-hand model (mull_hand)
            res = hand_model().mulligan(me.side, hand, opp_mix_of(op.side), g.first == pi,
                                        samples=self.mull_samples, rng=self.rng)
            put = sorted(res[0][1])
            j = next(i for i, c in enumerate(cands) if sorted(c) == put)
        else:
            q = self.model.mull_values(me.side, op.side, hand, cands, g.first == pi)
            j = self.mull_by_value(g, pi, cands, q) if self.mull_mode == "value" else int(q.argmax())
        self.last_mull = (me.side, op.side, hand, cands[j], g.first == pi, rnd)
        return cands[j]

    def mull_by_value(self, g, pi, cands, q):
        """Index of the candidate whose kept hand the value net likes best.

        For each of mull_k samples the hidden cards are re-dealt (own deck
        order, the opponent's hand); every candidate is played out on the
        same sample (same cards drawn), the opponent's mulligan is the
        mulligan net's if it is still to come, and the game is started:
        the value net then judges the position at the start of turn 1."""
        order = [int(i) for i in np.argsort(-q)[: self.mull_top]]
        oi = 1 - pi
        opp_after = g.mull_idx == 0
        states = []
        for _ in range(self.mull_k):
            base = det_clone(g, pi)
            oput = None
            if opp_after:
                oh = list(base.P[oi].hand)
                oc = mull_candidates(oh)
                oq = self.model.mull_values(base.P[oi].side, base.P[pi].side, oh, oc, base.first == oi)
                oput = oc[int(oq.argmax())]
            for j in order:
                c = base.clone()
                c.mulligan(pi, cands[j])
                if opp_after:
                    c.mulligan(oi, oput)
                c.mull_idx = 2
                c.start_game()
                states.append(c)
        v = self.model.values(g.P[pi].side, pi, states).reshape(self.mull_k, len(order)).mean(0)
        return order[int(v.argmax())]


def play_game4(agents, decks, seed=None, first=None, record=None, max_steps=4000, log=False, events=False,
               teacher=None):
    """agents: [agent of player 0, agent of player 1]; decks: (deck of
    player 0, deck of player 1). record: a featurizer; if given, the
    position after each decision is recorded for the player who decided.
    events: keep the game's event log (g.events, g.snaps) for later analysis.
    teacher: (game, player) -> value; if given, its value of each recorded
    position is kept in g.teacher_vals (one list per player, like samples).
    Returns (game, samples [list per player], mulligans [(player, info, opening hand,
    value at the start of its 3rd turn)])."""
    g = Game(seed=seed, first=first, log=log or events, decks=decks)
    g.self_target = tuple(bool(getattr(a, "self_target", False)) for a in agents)
    for p in g.P:
        p.stats = {}
    samples = [[], []]
    g.teacher_vals = [[], []]
    mulls = []
    for _ in range(2):
        pi = g.decider()
        put = agents[pi].mulligan(g)
        lm = getattr(agents[pi], "last_mull", None)
        g.do_mulligan(put)
        if lm is not None:
            mulls.append((pi, lm, list(g.P[pi].hand)))    # the hand after the mulligan (no draw on turn 1)
    n = 0
    v3 = [None, None]     # each player's own value of its position at the start of its 3rd turn
    while g.winner is None and n < max_steps:
        pi = g.decider()
        if pi == g.active and v3[pi] is None and g.P[pi].turns_taken == 3:
            mdl = getattr(agents[pi], "model", None)
            if mdl is not None:
                v3[pi] = round(float(mdl.values(g.P[pi].side, pi, [g])[0]), 4)
        a = agents[pi].act(g)
        if log:
            g.logs.append(f"T{g.turn} {g.P[g.active].side} L{g.P[0].lore}-{g.P[1].lore}: {g.describe(a)}")
        g.step(a)
        if record is not None and g.winner is None:
            samples[pi].append(record(g, pi))
            if teacher is not None:
                g.teacher_vals[pi].append(teacher(g, pi))
        n += 1
    mulls = [(pi, lm, opening, v3[pi]) for pi, lm, opening in mulls]
    return g, samples, mulls
