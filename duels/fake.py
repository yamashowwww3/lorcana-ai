"""A stand-in for duels.ink: an engine position written as a duels.ink
game state (the WebSocket/React form described in duels/NOTES.md), with
availableActions computed by the engine. Used to test convert.py and the
MCP server without the site; real recorded states replace it once they
exist (duels/samples/).

  python3 duels/fake.py --games 30      round trip: engine -> duels JSON -> engine
  python3 duels/fake.py --pairs AE-AR,AR-ES --games 30   other decks (engine4)
"""
import argparse
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import convert as C  # noqa: E402
from engine4 import DEFS, SIDES  # noqa: E402

KEY2ID = {}
for _d, _k in C.ID2KEY.items():
    KEY2ID.setdefault(_k, _d)
KEY2ID.setdefault("max_goof", "9-75")


def iid(uid):
    return f"u{uid}"


def card_json(g, pi, c, names=True):
    d = {"definitionId": KEY2ID[c.key], "instanceId": iid(c.uid), "damage": c.damage, "exerted": c.exerted,
         "justPlayed": not c.dry, "appliedEffects": [],
         "cardsUnder": [{"definitionId": KEY2ID[u], **({"fullName": C.EN[u]} if names else {})} for u in c.under]}
    if names:
        d["fullName"] = C.EN[c.key]
        d["cost"] = DEFS[c.key].cost
    if c.loc is not None:
        d["locationInstanceId"] = iid(c.loc)
    return d


def hand_json(k, n, names=True):
    d = {"definitionId": KEY2ID[k], "instanceId": f"h{n}-{k}", "damage": 0, "exerted": False}
    if names:
        d["fullName"] = C.EN[k]
        d["cost"] = DEFS[k].cost
    return d


def ink_json(keys, ready, hidden):
    out = []
    for j, k in enumerate(keys):
        ex = j >= ready
        if hidden:
            out.append({"hidden": True, "exerted": ex})
        else:
            out.append({"hidden": False, "exerted": ex, "card": {"definitionId": KEY2ID[k], "fullName": C.EN[k]}})
    return out


def available(g, pi, hand_ids):
    """availableActions as the engine sees it (my main phase only)."""
    p = g.P[pi]
    acts = g.legal_actions() if (g.active == pi and not g.pending and g.winner is None) else []
    res = {"canInk": any(a[0] == "ink" for a in acts), "canEndTurn": any(a[0] == "end" for a in acts),
           "availableInk": p.ink_ready if g.active == pi else 0,
           "remainingInkActions": max(0, 1 + p.ink_extra - p.ink_used) if g.active == pi else 0,
           "cards": {}}
    if p.lock_actions or p.lock_items:
        res["activePlayRestrictions"] = [{"blockedTypes": (["action"] if p.lock_actions else [])
                                          + (["item"] if p.lock_items else [])}]
    for k, ids in hand_ids.items():
        x = {"canInk": ("ink", k) in acts,
             "canPlay": any(a[0] == "play" and a[1] == k and a[2] == "ink" for a in acts),
             "validSingers": sorted({iid(a[3]) for a in acts if a[0] == "play" and a[1] == k and a[2] == "sing"}),
             "validShiftTargets": sorted({iid(a[3]) for a in acts
                                          if a[0] == "play" and a[1] == k and a[2] == "shift"})}
        x["canSing"] = bool(x["validSingers"])
        for i in ids:
            res["cards"][i] = x
    o = g.P[1 - pi]
    for c in p.chars:
        t = sorted({iid(a[2]) for a in acts if a[0] == "challenge" and a[1] == c.uid})
        info = []
        for u in t:
            _, _, tc = g.find(u)
            if tc is not None and tc.d.type == "char":
                info.append({"instanceId": iid(u), "damageToAttacker": max(0, g.strength(1 - pi, tc))})
        res["cards"][iid(c.uid)] = {"canQuest": ("quest", c.uid) in acts, "canChallenge": bool(t),
                                    "validChallengeTargets": t, "challengeTargetInfo": info,
                                    "effectiveStrength": g.strength(pi, c)}
    for l in p.locs:      # field name unverified (convert._turn_state)
        res["cards"][iid(l.uid)] = {"canActivate": any(a[0] == "act" and a[1] == l.uid for a in acts)}
    del o
    return res


def game_json(g, pi, names=True, my_ink_hidden=False):
    """The duels.ink `game` of player pi (seat 1 = pi)."""
    p, o = g.P[pi], g.P[1 - pi]
    seat = lambda i: 1 if i == pi else 2   # noqa: E731
    hand, hand_ids = [], {}
    for n, k in enumerate(p.hand):
        h = hand_json(k, n, names)
        hand.append(h)
        hand_ids.setdefault(k, []).append(h["instanceId"])
    k_turn = g.P[g.active].turns_taken

    def board(pl, i):
        return [card_json(g, i, c, names) for c in pl.chars + pl.locs]

    return {
        "id": "fake", "stateVersion": 1, "status": "playing" if g.winner is None else "finished",
        "currentPlayer": seat(g.active), "viewingAs": 1, "firstPlayer": seat(g.first), "turnNumber": k_turn,
        "hasInkedThisTurn": p.ink_used > 0 if g.active == pi else False,
        "winner": None if g.winner is None else seat(g.winner),
        "myPlayer": {"hand": hand, "field": board(p, pi), "items": [card_json(g, pi, c, names) for c in p.items],
                     "inkwell": ink_json(p.inked, p.ink_ready, my_ink_hidden),
                     "discard": [{"definitionId": KEY2ID[k], **({"fullName": C.EN[k]} if names else {})}
                                 for k in p.discard],
                     "lore": p.lore, "deckCount": len(p.deck)},
        "opponent": {"handCount": len(o.hand), "deckCount": len(o.deck), "field": board(o, 1 - pi),
                     "items": [card_json(g, 1 - pi, c, names) for c in o.items],
                     "inkwell": ink_json(o.inked, o.ink_ready if g.active != pi else o.ink, True),
                     "discard": [{"definitionId": KEY2ID[k], **({"fullName": C.EN[k]} if names else {})}
                                 for k in o.discard],
                     "lore": o.lore},
        "pendingPrompts": [],
        "availableActions": available(g, pi, hand_ids),
    }


# ------------------------------------------------------------------ round-trip test
def public_view(g, pi):
    """What must survive the round trip (everything pi can see)."""
    me, op = g.P[pi], g.P[1 - pi]

    def chars(pl, own):
        # not recoverable from availableActions, and no effect on this turn's moves: an opponent
        # character's temporary strength while it cannot be challenged; "can't quest" of a wet one
        # strength as it is now (Kida's -S until a next turn comes back as this turn's change)
        return sorted((c.key, c.exerted, c.damage, c.loc is not None, c.dry,
                       g.strength(g.owner_of(c.uid), c) if (own or c.exerted) else 0,
                       c.rush_t if own else 0, c.alert_t if own else 0, (c.noquest_t and c.dry) if own else 0,
                       tuple(sorted(c.under))) for c in pl.chars)
    return {
        "active": g.active == pi, "first": g.first == pi, "turn": g.turn,
        "turns": (me.turns_taken, op.turns_taken),
        "hand": sorted(me.hand), "op_hand": len(op.hand), "deck": (len(me.deck), len(op.deck)),
        "ink": (me.ink, me.ink_ready, me.ink_used, me.ink_extra, op.ink), "lore": (me.lore, op.lore),
        "chars": chars(me, True), "op_chars": chars(op, False),
        "items": sorted((c.key, c.exerted, c.loc is not None) for c in me.items),
        "op_items": sorted((c.key, c.exerted) for c in op.items),
        "locs": sorted((c.key, c.damage) for c in me.locs), "op_locs": sorted((c.key, c.damage) for c in op.locs),
        "discard": sorted(me.discard), "op_discard": sorted(op.discard),
        "locks": (me.lock_actions, me.lock_items, op.lock_actions),
    }


def norm_actions(g, conv_uid2iid, acts):
    out = set()
    for a in acts:
        out.add(tuple(conv_uid2iid(x) if isinstance(x, int) and not isinstance(x, bool) else
                      (tuple(conv_uid2iid(y) for y in x) if isinstance(x, tuple) else x) for x in a))
    return out


class RandomAgent:
    """Random legal moves, ending the turn only now and then (busy boards)."""

    def __init__(self, rng):
        self.rng = rng

    def act(self, g):
        acts = g.legal_actions()
        busy = [a for a in acts if a[0] != "end"]
        if busy and self.rng.random() < 0.85:
            # ink first while it is allowed, so that cards get played
            ink = [a for a in busy if a[0] == "ink"]
            return self.rng.choice(ink if ink and self.rng.random() < 0.6 else busy)
        return self.rng.choice(acts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=20)
    ap.add_argument("--names", type=int, default=1)
    ap.add_argument("--show", type=int, default=5)
    ap.add_argument("--pairs", default="ES-RS", help="comma list of A-B deck pairs, or 'all' (16)")
    args = ap.parse_args()
    from engine4 import Game
    pairs = ([(a, b) for a in SIDES for b in SIDES] if args.pairs == "all"
             else [tuple(x.split("-")) for x in args.pairs.split(",")])
    rng = random.Random(1)
    n_pos = n_bad = n_check = n_act = 0
    seen = {}
    for gi in range(args.games):
        decks = pairs[gi % len(pairs)]
        g = Game(seed=gi, decks=decks)
        ag = [RandomAgent(random.Random(gi * 2 + s)) for s in (0, 1)]
        for _ in range(2):
            g.do_mulligan(())
        steps = 0
        while g.winner is None and steps < 3000:
            pi = g.decider()
            if not g.pending and rng.random() < 0.15:
                n_pos += 1
                gj = game_json(g, pi, names=bool(args.names), my_ink_hidden=rng.random() < 0.5)
                conv = C.to_engine(gj, seed=gi)
                a, b = public_view(g, pi), public_view(conv.g, conv.me)
                diff = {k: (a[k], b[k]) for k in a if a[k] != b[k]}
                la = norm_actions(g, iid, g.legal_actions())
                lb = norm_actions(conv.g, lambda u: conv.uid2iid.get(u, u), conv.g.legal_actions())
                # hand cards are named by key in both
                if la != lb:
                    n_act += 1
                    diff["actions"] = (sorted(map(str, la - lb))[:5], sorted(map(str, lb - la))[:5])
                if diff:
                    n_bad += 1
                    for k in diff:
                        seen[k] = seen.get(k, 0) + 1
                    if n_bad <= args.show:
                        print(f"game {gi} {decks} turn {g.turn}: {diff}")
                chk = C.check(gj)
                chk = [x for x in chk if "deck list" not in x]
                if chk:
                    n_check += 1
                    if n_check <= 5:
                        print("check:", chk)
            g.step(ag[pi].act(g))
            steps += 1
    print(f"{n_pos} positions, {n_bad} differ ({n_act} in legal moves), {n_check} with check() messages")
    if seen:
        print("differences by field:", seen)


if __name__ == "__main__":
    main()
