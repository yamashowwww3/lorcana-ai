"""Features 4b: features4 plus the cards by name.

features4 describes every card by what it is and does, so one net plays any
deck and judges cards it has never seen. What it cannot do well is tell
apart cards with similar descriptions, or learn what one card does with
another (a singer and its song, the location a racer moves to): the earlier
ES/RS nets, which saw each card by name, read those positions better.

4b keeps all of features4 and adds, for each card of the four decks (by name):
how many I hold, have in play, have ready, have at a location, have in my
discard; how many the opponent has in play, ready, in its discard, and known
in its hand. Plus which deck I play and which the opponent plays (one-hot over
the four decks). A card outside the four decks (a stand-in for a real-world
list) has no name slot: features4's description still carries it.

A model with 4b starts from a features4 model: the weights of the new inputs
start at zero (Model4.widen), so it plays exactly as before until trained.
"""
import numpy as np

import engine4 as E
from features4 import FEAT4

SIDES = ["ES", "RS", "AE", "AR"]
NAMES = sorted({k for s in SIDES for k in E.DECKS[s]})
NI = {k: i for i, k in enumerate(NAMES)}
PER = 9          # slots per card name


class Featurizer4B:
    version = "4b"

    def __init__(self):
        self.base = FEAT4
        self.n = len(NAMES)
        self.off = FEAT4.dim
        self.dim = FEAT4.dim + PER * self.n + 2 * len(SIDES)

    def ids(self, g, pi):
        n = self.n
        b = np.zeros((PER, n), np.float32)
        me, op = g.P[pi], g.P[1 - pi]

        def add(row, keys, w):
            for k in keys:
                i = NI.get(k)
                if i is not None:
                    b[row, i] += w
        add(0, me.hand, 0.5)
        for c in me.chars:
            i = NI.get(c.key)
            if i is not None:
                b[1, i] += 0.5
                if not c.exerted:
                    b[2, i] += 0.5
                if c.loc is not None:
                    b[3, i] += 0.5
        add(1, [x.key for x in me.items], 0.5)
        add(1, [x.key for x in me.locs], 0.5)
        add(4, me.discard, 0.25)
        for c in op.chars:
            i = NI.get(c.key)
            if i is not None:
                b[5, i] += 0.5
                if not c.exerted:
                    b[6, i] += 0.5
        add(5, [x.key for x in op.items], 0.5)
        add(5, [x.key for x in op.locs], 0.5)
        add(7, op.discard, 0.25)
        add(8, op.known, 0.5)
        d = np.zeros(2 * len(SIDES), np.float32)
        if me.side in SIDES:
            d[SIDES.index(me.side)] = 1.0
        if op.side in SIDES:
            d[len(SIDES) + SIDES.index(op.side)] = 1.0
        return np.concatenate([b.ravel(), d])

    def __call__(self, g, pi):
        return np.concatenate([self.base(g, pi), self.ids(g, pi)])


FEAT4B = Featurizer4B()
