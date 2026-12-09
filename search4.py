"""Search agent and game loop for the four-deck AI (engine4).

The search is search2's (my whole turn read with a beam, the opponent's
reply over re-dealt hidden cards). What changes:
* positions are compared with a signature that also has engine4's new
  state (once-per-turn uses, Kida's -S, the next-card discounts);
* the mulligan is the model's (Model4.mull_values: any deck, any matchup);
* agents are given per player, not per deck (mirror matches work).
"""
import search2
from engine4 import Game
from search2 import SearchAgent2, mull_candidates, OnePlyAgent  # noqa: F401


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
    )


# beam_turn and SearchAgent2.act look `sig` up in search2's namespace
search2.sig = sig4


class SearchAgent4(SearchAgent2):
    def mulligan(self, g):
        pi = g.decider()
        me, op = g.P[pi], g.P[1 - pi]
        hand = list(me.hand)
        cands = mull_candidates(hand)
        rnd = bool(self.mull_eps and self.rng.random() < self.mull_eps)
        if rnd:
            j = self.rng.randrange(len(cands))
        else:
            q = self.model.mull_values(me.side, op.side, hand, cands, g.first == pi)
            j = int(q.argmax())
        self.last_mull = (me.side, op.side, hand, cands[j], g.first == pi, rnd)
        return cands[j]


def play_game4(agents, decks, seed=None, first=None, record=None, max_steps=4000, log=False, events=False):
    """agents: [agent of player 0, agent of player 1]; decks: (deck of
    player 0, deck of player 1). record: a featurizer; if given, the
    position after each decision is recorded for the player who decided.
    events: keep the game's event log (g.events, g.snaps) for later analysis.
    Returns (game, samples [list per player], mulligans [(player, info)])."""
    g = Game(seed=seed, first=first, log=log or events, decks=decks)
    for p in g.P:
        p.stats = {}
    samples = [[], []]
    mulls = []
    for _ in range(2):
        pi = g.decider()
        put = agents[pi].mulligan(g)
        lm = getattr(agents[pi], "last_mull", None)
        if lm is not None:
            mulls.append((pi, lm))
        g.do_mulligan(put)
    n = 0
    while g.winner is None and n < max_steps:
        pi = g.decider()
        a = agents[pi].act(g)
        if log:
            g.logs.append(f"T{g.turn} {g.P[g.active].side} L{g.P[0].lore}-{g.P[1].lore}: {g.describe(a)}")
        g.step(a)
        if record is not None and g.winner is None:
            samples[pi].append(record(g, pi))
        n += 1
    return g, samples, mulls
