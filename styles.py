"""Opponents with other play styles, for measuring real strength.

Every AI so far learned from games against itself or its own ancestors, so
a high win rate against them can hide holes that a differently-playing
opponent would find. These "style" opponents use the same search
(SearchAgent2: whole own turn + the opponent's reply) but judge positions
with a hand-written formula instead of a learned net, each with a
different idea of what matters:

  race     lore now and lore per turn; ignores the board otherwise
  control  board strength and number of characters; lore matters little
  hoard    card advantage (hand + board) over the opponent
  balanced the formula of agent.HeuristicAgent (lore, board, ink, hand)

They play the decks competently (the search finds combos and lethal) but
with priorities unlike the learned AI. The mulligan uses the base model's
mulligan nets.

Pure styles turned out weak (the learned AI beats them 93-100%), so a
style can also be laid on top of a learned net: "race*0.5" judges a
position by the net's opinion plus 0.5 x the race formula (in logit
units). These are strong players with a different personality: more
eager to race, to fight for the board, or to keep cards.
"""
import math

import numpy as np


def _rate(g, i):
    """Lore the player's board would give next turn (characters that can
    quest, plus locations)."""
    p = g.P[i]
    r = 0
    for c in p.chars:
        if not c.d.reckless:
            r += g.lore_of(i, c)
    for l in p.locs:
        r += g.lore_of(i, l)
    return r


def _power(g, i):
    return sum(max(0, g.strength(i, c)) + max(0, c.d.W - c.damage) for c in g.P[i].chars)


def score(style, g, pi):
    me, op = g.P[pi], g.P[1 - pi]
    dl = me.lore - op.lore
    if style == "race":
        s = 0.40 * dl + 0.80 * (_rate(g, pi) - _rate(g, 1 - pi)) + 0.10 * me.ink
        # close to 20: the race is all that matters
        s += 0.15 * max(0, me.lore - 12)
    elif style == "control":
        s = (0.15 * (_power(g, pi) - _power(g, 1 - pi)) + 0.35 * (len(me.chars) - len(op.chars))
             + 0.10 * dl + 0.05 * me.ink)
    elif style == "hoard":
        cards_me = len(me.hand) + len(me.chars) + len(me.items) + len(me.locs)
        cards_op = len(op.hand) + len(op.chars) + len(op.items) + len(op.locs)
        s = 0.35 * (cards_me - cards_op) + 0.12 * dl + 0.15 * (_rate(g, pi) - _rate(g, 1 - pi)) + 0.10 * me.ink
    elif style == "balanced":
        def board(p, i):
            t = 0
            for c in p.chars:
                t += 1.5 * g.lore_of(i, c) + 0.4 * max(0, g.strength(i, c)) + 0.3 * (c.d.W - c.damage) + 0.5
            for l in p.locs:
                t += 1.5 * g.lore_of(i, l)
            return t + 0.6 * len(p.items)
        s = 0.1 * (3 * dl + board(me, pi) - board(op, 1 - pi) + 0.9 * me.ink + 0.4 * len(me.hand)
                   - 0.2 * len(op.hand))
    else:
        raise ValueError(style)
    return s


class StyleModel:
    """Drop-in replacement for model.Model inside SearchAgent2.
    style: "race" (formula only) or "race*0.5" (base net + 0.5 x formula)."""

    def __init__(self, style, base):
        name, _, lam = style.partition("*")
        self.style = name
        self.lam = float(lam) if lam else None
        self.base = base
        self.mnets = base.mnets
        self.pnets = None
        self.fv = base.fv
        self.meta = {"style": style}
        self.n_evals = 0

    def values(self, side, pi, states):
        out = np.zeros(len(states))
        if self.lam is not None:
            v = np.clip(self.base.values(side, pi, states), 1e-4, 1 - 1e-4)
            z = np.log(v / (1 - v))
        for i, c in enumerate(states):
            if c.winner is not None:
                out[i] = 1.0 if c.winner == pi else 0.0
                continue
            x = score(self.style, c, pi)
            if self.lam is not None:
                x = z[i] + self.lam * x
            out[i] = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))
        self.n_evals += len(states)
        return out
