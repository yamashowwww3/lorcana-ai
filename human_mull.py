"""How often human players put each card back in the mulligan, per deck.

Fitted on the human games in a kamishow export (13 players' ranked games on duels.ink;
tools/kamishow_mulligan.py fit),
stored as counts in checkpoints/human_mull.json:
  {side: {"all": {key: [seen, back]}, "first": {...}, "second": {...}, "games": n,
          "nback": [games putting back 0..7 cards]}}

loglik(side, hand, put, first) is the log-probability of a choice under a
model where each card is put back independently with its own rate (smoothed
toward the deck's average). SearchAgent4's mull_mode "hand_human" adds it,
weighted, to the opening-hand model's value, so that when the model sees
little difference between choices, it chooses the way the players do.
"""
import json
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "checkpoints", "human_mull.json")
SMOOTH = 4.0          # pseudo-observations at the deck's average rate
COUNT_W = 1.0         # weight of the number-of-cards term


class HumanPrior:
    def __init__(self, p):
        self.p = p
        self.avg = {}
        for side, q in p.items():
            seen = sum(v[0] for v in q["all"].values())
            back = sum(v[1] for v in q["all"].values())
            self.avg[side] = back / seen if seen else 0.5

    @staticmethod
    def load(path=PATH):
        return HumanPrior(json.load(open(path))) if os.path.exists(path) else None

    def rate(self, side, key, first=None):
        q = self.p.get(side)
        if not q:
            return None
        a = self.avg[side]
        seen, back = q["all"].get(key, (0, 0))
        r = (back + SMOOTH * a) / (seen + SMOOTH)
        part = q.get("first" if first else "second") if first is not None else None
        if part and key in part:
            s2, b2 = part[key]
            r = (b2 + SMOOTH * r) / (s2 + SMOOTH)
        return min(max(r, 0.02), 0.98)

    def loglik(self, side, hand, put, first=None):
        if side not in self.p:
            return 0.0
        rest = list(put)
        ll = 0.0
        nb = self.p[side].get("nback")
        if nb and len(hand) == 7:
            # how many cards the players put back at all (they rarely send back a whole hand)
            ll += math.log((nb[len(put)] + 1.0) / (sum(nb) + 8.0)) * COUNT_W
        for k in hand:
            r = self.rate(side, k, first)
            if k in rest:
                rest.remove(k)
                ll += math.log(r)
            else:
                ll += math.log(1 - r)
        return ll


_PRIOR = None


def human_prior():
    global _PRIOR
    if _PRIOR is None:
        _PRIOR = HumanPrior.load() or False
    return _PRIOR or None
