"""Play logged games with a trained model and aggregate strategy statistics.

Output: analysis/summary.json (+ a few sample game logs).
"""
import collections
import json
import os
import random
import sys
from multiprocessing import Pool

import numpy as np

from agent import NetAgent, play_game
from engine import DEFS, DECKS
from evaluate import agent_from

OUT = os.path.join(os.path.dirname(__file__), "analysis")


def own_turn(t):
    return (t + 1) // 2


def run(args):
    path, n, seed = args
    rng = random.Random(seed)
    ag = agent_from(path, rng)
    games = []
    for i in range(n):
        g = play_game({"ES": ag, "RS": ag}, seed=rng.random(), first=i % 2, log=True)
        if g.winner is None:
            continue
        games.append({
            "winner": g.P[g.winner].side, "first": g.P[g.first].side, "turn": g.turn,
            "reason": g.win_reason, "events": g.events, "snaps": g.snaps,
            "lore_src": {p.side: p.stats for p in g.P},
            "inked": {p.side: p.inked for p in g.P},
            "final_lore": {p.side: p.lore for p in g.P},
            "logs": g.logs if i < 3 else None,
        })
    return games


def aggregate(games):
    side_of = {0: "ES", 1: "RS"}
    A = {}
    n = len(games)
    A["n_games"] = n
    A["ES_win"] = sum(g["winner"] == "ES" for g in games) / n
    for s in ("ES", "RS"):
        gf = [g for g in games if g["first"] == s]
        gs = [g for g in games if g["first"] != s]
        A[f"{s}_win_first"] = sum(g["winner"] == s for g in gf) / max(1, len(gf))
        A[f"{s}_win_second"] = sum(g["winner"] == s for g in gs) / max(1, len(gs))
    A["avg_turns_total"] = float(np.mean([g["turn"] for g in games]))
    A["reasons"] = dict(collections.Counter(g["reason"] for g in games))
    A["winner_turn_hist"] = dict(sorted(collections.Counter(own_turn(g["turn"]) for g in games).items()))

    lead = {}
    for N in (3, 4, 5, 6, 7, 8):
        cnt = collections.Counter()
        for g in games:
            sn = [x for x in g["snaps"] if (x[0] + 1) // 2 == N]
            if len(sn) < 2:
                continue
            last = sn[-1]
            d = last[2] - last[3]   # ES - RS lore after both played N turns
            bucket = "ES+3以上" if d >= 3 else ("RS+3以上" if d <= -3 else "差2以内")
            cnt[(bucket, "n")] += 1
            cnt[(bucket, "ES")] += g["winner"] == "ES"
        lead[N] = {b: (cnt[(b, "n")], cnt[(b, "ES")] / max(1, cnt[(b, "n")])) for b in ("ES+3以上", "差2以内", "RS+3以上")}
    A["lore_lead_ES_win"] = lead
    per = {}
    for s in ("ES", "RS"):
        keys = sorted(set(DECKS[s]), key=lambda k: (DEFS[k].cost, k))
        st = {k: collections.Counter() for k in keys}
        opening = {"first": [], "second": []}
        lore_src = collections.Counter(); lore_src_w = collections.Counter(); nw = 0
        curve = collections.defaultdict(list)   # own turn -> (my lore, opp lore) at end of my turn
        ink_curve = collections.defaultdict(list)
        hand_keep_win = collections.defaultdict(lambda: [0, 0])  # card in final opening hand -> [games, wins]
        mull_count_win = collections.defaultdict(lambda: [0, 0])
        for g in games:
            pi = 0 if s == "ES" else 1
            won = g["winner"] == s
            pos = "first" if g["first"] == s else "second"
            nw += won
            for k, v in (g["lore_src"][s] or {}).items():
                lore_src[k] += v
                if won:
                    lore_src_w[k] += v
            first_play = {}
            for e in g["events"]:
                t, act = e[0], e[1]
                typ = e[2]
                if typ == "mulligan":
                    if e[3] != pi:
                        continue
                    put_back, hand = e[4], e[5]
                    for k in hand:
                        st[k][f"open_{pos}"] += 1
                    for k in put_back:
                        st[k][f"toss_{pos}"] += 1
                    mull_count_win[len(put_back)][0] += 1
                    mull_count_win[len(put_back)][1] += won
                    opening[pos].append(len(put_back))
                    continue
                if act != pi:
                    continue
                ot = own_turn(t)
                if typ == "ink":
                    st[e[3]]["ink"] += 1; st[e[3]]["ink_turn_sum"] += ot
                elif typ == "ink_quill":
                    st[e[3]]["ink_quill"] += 1
                elif typ == "play":
                    k, mode = e[3], e[4]
                    st[k]["play"] += 1; st[k][f"play_{mode}"] += 1; st[k]["play_turn_sum"] += ot
                    if k not in first_play:
                        first_play[k] = ot
                elif typ == "quest":
                    st[e[3]]["quest"] += 1
                elif typ == "challenge":
                    st[e[3]]["challenge"] += 1
                elif typ == "act":
                    st[e[3]]["activate"] += 1
                elif typ == "move":
                    st[e[3]]["move"] += 1
                elif typ == "ursula_replay":
                    st[e[3]]["replayed"] += 1
                elif typ == "muse_bounce":
                    st["muses"]["bounce"] += 1 if "muses" in st else 0
                elif typ == "sisu_kill":
                    st["sisu"]["kills"] += 1 if "sisu" in st else 0
                elif typ == "hide_away":
                    st["hide_away"]["hit_" + e[3]] += 1 if "hide_away" in st else 0
            for k in keys:
                if k in first_play:
                    b = min(first_play[k], 9)
                    st[k][f"fpw_n{b}"] += 1
                    st[k][f"fpw_w{b}"] += won
                if k in first_play:
                    st[k]["games_played"] += 1
                    st[k]["games_played_won"] += won
                    st[k][f"first_by_t{min(first_play[k], 9)}"] += 1
            # final opening hand (after mulligan): reconstruct from events
            for e in g["events"]:
                if e[2] == "opening" and e[3] == pi:
                    hand = e[4]
                    for k in set(hand):
                        hand_keep_win[(k, pos)][0] += 1
                        hand_keep_win[(k, pos)][1] += won
                    ninkable = sum(1 for k in hand if DEFS[k].inkable)
                    hand_keep_win[("_inkable%d" % min(ninkable, 7), "all")][0] += 1
                    hand_keep_win[("_inkable%d" % min(ninkable, 7), "all")][1] += won
                    cheap = sum(1 for k in hand if DEFS[k].cost <= 3 and DEFS[k].type == "char")
                    hand_keep_win[("_cheapchars%d" % min(cheap, 4), "all")][0] += 1
                    hand_keep_win[("_cheapchars%d" % min(cheap, 4), "all")][1] += won
            for snap in g["snaps"]:
                t, who = snap[0], snap[1]
                if who != pi:
                    continue
                my, op = (snap[2], snap[3]) if pi == 0 else (snap[3], snap[2])
                curve[own_turn(t)].append((my, op))
                ink_curve[own_turn(t)].append(snap[4] if pi == 0 else snap[5])
        rows = {}
        for k in keys:
            c = st[k]
            copies = DECKS[s].count(k)
            o = c["open_first"] + c["open_second"]
            used = c["ink"] + c["ink_quill"] + c["play"]
            rows[k] = {
                "jp": DEFS[k].jp, "copies": copies, "cost": DEFS[k].cost, "inkable": DEFS[k].inkable,
                "type": DEFS[k].type,
                "toss_rate_first": c["toss_first"] / max(1, c["open_first"]),
                "toss_rate_second": c["toss_second"] / max(1, c["open_second"]),
                "ink_share": (c["ink"] + c["ink_quill"]) / max(1, used),
                "ink_per_game": (c["ink"] + c["ink_quill"]) / n,
                "avg_ink_turn": c["ink_turn_sum"] / max(1, c["ink"]),
                "play_per_game": c["play"] / n,
                "avg_play_turn": c["play_turn_sum"] / max(1, c["play"]),
                "modes": {m: c[f"play_{m}"] for m in ("ink", "sing", "shift", "belle", "scrooge") if c[f"play_{m}"]},
                "quest_per_game": c["quest"] / n, "challenge_per_game": c["challenge"] / n,
                "activate_per_game": c["activate"] / n, "move_per_game": c["move"] / n,
                "games_played_rate": c["games_played"] / n,
                "win_when_played": c["games_played_won"] / max(1, c["games_played"]),
                "win_when_not_played": (nw - c["games_played_won"]) / max(1, n - c["games_played"]),
                "extra": {x: c[x] for x in c if x.startswith(("hit_", "bounce", "kills", "replayed"))},
                "win_by_first_play_turn": {str(b): (c[f"fpw_n{b}"], c[f"fpw_w{b}"] / max(1, c[f"fpw_n{b}"])) for b in range(1, 10) if c[f"fpw_n{b}"] >= 20},
                "first_play_turn_hist": {x[-1]: c[x] for x in sorted(c) if x.startswith("first_by_t")},
            }
        per[s] = {
            "cards": rows,
            "lore_sources_all": dict(lore_src), "lore_sources_wins": dict(lore_src_w),
            "avg_mull_first": float(np.mean(opening["first"])) if opening["first"] else 0,
            "avg_mull_second": float(np.mean(opening["second"])) if opening["second"] else 0,
            "opening_win": {f"{k}|{p}": (v[0], v[1] / max(1, v[0])) for (k, p), v in sorted(hand_keep_win.items())},
            "base_win_first": sum(1 for g in games if g["first"] == s and g["winner"] == s) / max(1, sum(1 for g in games if g["first"] == s)),
            "mull_count_win": {k: (v[0], v[1] / max(1, v[0])) for k, v in sorted(mull_count_win.items())},
            "lore_curve": {t: [float(np.mean([x[0] for x in v])), float(np.mean([x[1] for x in v])), len(v)]
                           for t, v in sorted(curve.items()) if len(v) >= 30},
            "ink_curve": {t: float(np.mean(v)) for t, v in sorted(ink_curve.items()) if len(v) >= 30},
        }
    A["sides"] = per
    return A


def main():
    tag = sys.argv[1] if len(sys.argv) > 1 else "latest"
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 2000
    path = os.path.join(os.path.dirname(__file__), "checkpoints", f"model_{tag}.npz")
    os.makedirs(OUT, exist_ok=True)
    with Pool(4) as pool:
        parts = pool.map(run, [(path, n // 4, 77 + k) for k in range(4)])
    games = [g for p in parts for g in p]
    A = aggregate(games)
    json.dump(A, open(os.path.join(OUT, f"summary_{tag}.json"), "w"), ensure_ascii=False, indent=1)
    samples = [g for g in games if g["logs"]][:6]
    with open(os.path.join(OUT, f"sample_games_{tag}.txt"), "w") as f:
        for g in samples:
            f.write(f"=== 先攻 {g['first']} / 勝者 {g['winner']} ({g['reason']}) 最終ロア {g['final_lore']}\n")
            f.write("\n".join(g["logs"]) + "\n\n")
    print(json.dumps({k: v for k, v in A.items() if k != "sides"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
