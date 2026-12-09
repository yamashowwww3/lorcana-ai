"""engine4 vs engine.py on ES vs RS: same legal moves and states, move for move.
  python tools/regress_engine4.py [games]"""
import random, sys
sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
import engine as A
import engine4 as B

def state(g):
    out = [g.turn, g.active, g.winner, g.phase, tuple(p["kind"] for p in g.pending)]
    for p in g.P:
        out.append((p.side, tuple(p.deck), tuple(p.hand), p.ink, p.ink_ready, tuple(p.discard), p.lore,
                    tuple((c.uid, c.key, c.exerted, c.dry, c.damage, c.loc, tuple(c.under), c.tmpS, c.rush_t, c.alert_t, c.noquest_t)
                          for z in (p.chars, p.items, p.locs) for c in z),
                    p.lock_actions, p.lock_items, p.ink_used, p.ink_extra, tuple(p.known)))
    return out

n_games = int(sys.argv[1]) if len(sys.argv) > 1 else 300
steps = 0
for seed in range(n_games):
    ga, gb = A.Game(seed=seed), B.Game(seed=seed)
    r = random.Random(1000 + seed)
    for _ in range(2):
        h = list(ga.P[ga.decider()].hand)
        pb = [k for k in h if r.random() < 0.3]
        ga.do_mulligan(pb); gb.do_mulligan(pb)
    assert state(ga) == state(gb), ("mull", seed)
    while ga.winner is None and steps < 10**7:
        la, lb = ga.legal_actions(), gb.legal_actions()
        assert la == lb, (seed, ga.turn, la, lb)
        # prefer non-end actions so games are long and varied
        nonend = [a for a in la if a[0] != "end"]
        a = r.choice(nonend) if nonend and r.random() < 0.85 else r.choice(la)
        ga.step(a); gb.step(a)
        steps += 1
        sa, sb = state(ga), state(gb)
        assert sa == sb, (seed, ga.turn, a)
        if ga.turn > 80:
            break
    assert gb.winner == ga.winner
print("ok", n_games, "games", steps, "steps")
