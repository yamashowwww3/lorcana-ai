"""Mulligan by a human player's guidelines (the user's own, 2026-12-10).

1. Plays for turns 1, 2, 3: a good deck has enough cheap cards. If the hand
   has nothing to play on turns 1-2 (all 3+ cost), put back about half, the
   costliest first, to find cheaper cards.
2. Copies of a card that is not much needed: put back the extra copies
   (here: cards costing 4 or more; cheap cards are the curve of rule 1).
3. A weakness of the opponent my deck can attack: favour the cards for it if
   known; else my best plan. (Here: the opening-hand model's judgement of
   each card against this opponent, see hand_guide below.)
4. Uninkable cards: put them all back unless the deck needs them. Needed
   ones (location search, Maurice's Workshop, the 3-cost Diablo, Elinor):
   whether to keep one depends on the opponent and the rest of the hand.

Two uses:
  guide_put(side, hand)              the rules alone (an uninkable needed card is
                                     kept when the hand has inkable cards enough)
  guide_ok(side, hand, put)          whether a choice keeps to the rules, so that
                                     the opening-hand model can choose among the
                                     choices that do (SearchAgent4 mull_mode "hand_guide";
                                     "hand_strict" also never puts back a cheap inkable card)
"""
from collections import Counter

import engine4 as E

# rule 4: uninkable cards a deck needs (one may be kept); every other uninkable goes back
NEEDED = {"islands", "maurice", "diablo_herald", "elinor"}
DUP_COST = 4          # rule 2: extra copies of cards costing this or more go back
CHEAP = 2             # rule 1: a card for turn 1 or 2


def inkable(k):
    return E.DEFS[k].inkable


def cost(k):
    return E.DEFS[k].cost


def guide_ok(side, hand, put, strict=False):
    """Whether putting back `put` from `hand` keeps to the four rules.
    strict: also keep every inkable card for turns 1-2 (rule 1 read as "keep the curve")."""
    if strict and any(inkable(k) and cost(k) <= CHEAP for k in put):
        return False
    keep = list(hand)
    for k in put:
        keep.remove(k)
    unink = [k for k in keep if not inkable(k)]
    if any(k not in NEEDED for k in unink) or len(unink) > 1:              # rule 4
        return False
    c = Counter(keep)
    if any(n > 1 and cost(k) >= DUP_COST for k, n in c.items()):            # rule 2
        return False
    if not any(cost(k) <= CHEAP for k in hand) and len(put) < len(hand) // 2:   # rule 1
        return False
    return True


def guide_put(side, hand):
    """The rules alone: the cards to put back."""
    keep = list(hand)
    put = []

    def back(k):
        keep.remove(k)
        put.append(k)
    # rule 4: uninkables, keeping one needed card (the cheapest) if 4 inkable cards stay
    unink = sorted((k for k in keep if not inkable(k)), key=cost)
    keep_one = next((k for k in unink if k in NEEDED), None)
    if keep_one is not None and sum(inkable(k) for k in keep) < 4:
        keep_one = None
    for k in unink:
        if k == keep_one:
            keep_one = "__kept__"
            continue
        back(k)
    # rule 2: extra copies of costly cards
    for k, n in Counter(keep).items():
        if cost(k) >= DUP_COST:
            for _ in range(n - 1):
                back(k)
    # rule 1: nothing for turns 1-2 in the whole hand: about half back, costliest first
    if not any(cost(k) <= CHEAP for k in hand):
        for k in sorted(keep, key=lambda x: -cost(x)):
            if len(put) >= len(hand) // 2:
                break
            back(k)
    return put
