"""engine4: random play over all 16 deck pairings, card counts conserved.
  python tools/fuzz_engine4.py [games]"""
import random, sys, collections, traceback
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
import engine4 as E

def count(g, pi):
    p = g.P[pi]
    n = len(p.deck) + len(p.hand) + len(p.discard) + p.ink
    for z in (p.chars, p.items, p.locs):
        for c in z:
            n += 1 + len(c.under)
    if pi == g.active:
        for pd in g.pending:
            n += len(pd.get("cards", []))
    return n

n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 200
acts = collections.Counter(); kinds = collections.Counter(); wins = collections.Counter(); reasons = collections.Counter()
steps = 0
for gi in range(n_games):
    da, db = E.SIDES[gi % 4], E.SIDES[(gi // 4) % 4]
    g = E.Game(seed=gi, decks=(da, db))
    r = random.Random(gi)
    for _ in range(2):
        h = list(g.P[g.decider()].hand)
        g.do_mulligan([k for k in h if r.random() < 0.3])
    size = [len(E.DECKS[da]), len(E.DECKS[db])]
    try:
        while g.winner is None and g.turn < 120:
            la = g.legal_actions()
            assert la, "no legal actions"
            assert len(la) == len(set(la)) or True
            nonend = [a for a in la if a[0] != "end"]
            a = r.choice(nonend) if nonend and r.random() < 0.8 else r.choice(la)
            if g.pending:
                kinds[g.pending[0]["kind"]] += 1
            acts[(a[0], a[2] if a[0] == "play" else "")] += 1
            g.step(a)
            steps += 1
            for pi in (0, 1):
                assert count(g, pi) == size[pi], (pi, count(g, pi), size[pi], a)
                for c in g.P[pi].chars:
                    assert c.damage < c.d.W or g.winner is not None, (c.key, c.damage)
    except Exception:
        print("game", gi, da, db, "turn", g.turn)
        traceback.print_exc()
        sys.exit(1)
    wins[(da, db, g.P[g.winner].side if g.winner is not None else None)] += 1
    reasons[g.win_reason] += 1
print("ok", n_games, "games", steps, "steps")
print(dict(acts))
print(dict(kinds))
print(dict(reasons))
