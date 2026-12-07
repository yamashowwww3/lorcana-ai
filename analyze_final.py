"""Statistics for the rewritten report, from logged games (collect_games2.py).

Usage: python3 analyze_final.py RAW_DIR OUT.json
Everything is from the point of view of a side (ES or RS); "round N" ends
after the second player's N-th turn (game turn 2N); "own turn" counts a
side's own turns.
"""
import collections
import glob
import gzip
import json
import os
import pickle
import sys

import numpy as np

from analyze_report import SHORT, own_turn, per_turn_actions, rich_at
from engine import DECK_KEYS, DECKS, DEFS

SIDE_PI = {"ES": 0, "RS": 1}


def load(raw):
    games = []
    for f in sorted(glob.glob(os.path.join(raw, "*.pkl.gz"))):
        with gzip.open(f, "rb") as fh:
            games.extend(pickle.load(fh))
    return games


def rate(v):
    return [len(v), float(np.mean(v)) if len(v) else None]


def main():
    raw, out_path = sys.argv[1], sys.argv[2]
    games = load(raw)
    n = len(games)
    R = {"n": n}
    es = np.array([g["winner"] == "ES" for g in games])
    R["es_win"] = float(es.mean())
    R["es_win_es_first"] = rate([g["winner"] == "ES" for g in games if g["first"] == "ES"])
    R["es_win_rs_first"] = rate([g["winner"] == "ES" for g in games if g["first"] == "RS"])
    R["first_player_win"] = float(np.mean([g["winner"] == g["first"] for g in games]))
    R["turns_mean"] = float(np.mean([g["turn"] for g in games]))
    R["reasons"] = dict(collections.Counter(g["reason"] for g in games))

    # ---- deciding round (the round in which the game ended) by winner side
    dist = {s: collections.Counter() for s in ("ES", "RS")}
    for g in games:
        dist[g["winner"]][(g["turn"] + 1) // 2] += 1
    R["end_round"] = {s: dict(sorted(c.items())) for s, c in dist.items()}
    R["end_round_mean"] = {s: float(np.mean([(g["turn"] + 1) // 2 for g in games if g["winner"] == s])) for s in ("ES", "RS")}

    # ---- lore at the end of each round, split by who won
    curve = {}
    for N in range(1, 12):
        row = {}
        for w in ("ES", "RS"):
            v = [rich_at(g, 2 * N) for g in games if g["winner"] == w]
            v = [r for r in v if r is not None]
            if len(v) >= 50:
                row[w] = [len(v), float(np.mean([r[2]["lore"] for r in v])), float(np.mean([r[3]["lore"] for r in v]))]
        alive = [rich_at(g, 2 * N) for g in games]
        row["alive"] = sum(r is not None for r in alive)
        curve[N] = row
    R["lore_by_round"] = curve

    # ---- ES win by lore difference after rounds 4 and 6
    R["lore_diff"] = {}
    for N in (4, 6):
        c = collections.defaultdict(list)
        for g in games:
            r = rich_at(g, 2 * N)
            if r is not None:
                d = r[2]["lore"] - r[3]["lore"]
                c[max(-6, min(9, d))].append(g["winner"] == "ES")
        R["lore_diff"][N] = {d: rate(v) for d, v in sorted(c.items())}

    # ---- lore sources
    src = {}
    for s in ("ES", "RS"):
        tot = collections.Counter()
        for g in games:
            tot.update(g["lore_src"][s] or {})
        src[s] = {k: v / n for k, v in tot.most_common()}
    R["lore_sources_per_game"] = src

    # ---- Paradise Falls
    loc = collections.defaultdict(list)
    first = collections.defaultdict(list)
    destroyed = []
    for g in games:
        pt = next((own_turn(e[0]) for e in g["events"] if e[2] == "play" and e[3] == "paradise" and e[1] == 0), None)
        ll = (g["lore_src"]["ES"] or {}).get("location", 0)
        if pt is None:
            loc["出せず"].append(g["winner"] == "ES")
            first["出せず"].append(g["winner"] == "ES")
            continue
        loc["0-3" if ll < 4 else "4-7" if ll < 8 else "8-11" if ll < 12 else "12+"].append(g["winner"] == "ES")
        first[str(min(pt, 7))].append(g["winner"] == "ES")
        destroyed.append((any(e[2] == "banish" and e[3] == "paradise" for e in g["events"]), g["winner"] == "ES"))
    R["paradise_lore"] = {k: rate(v) for k, v in loc.items()}
    R["paradise_first_turn"] = {k: rate(v) for k, v in sorted(first.items())}
    R["paradise_played_share"] = 1 - len(loc["出せず"]) / n
    R["paradise_destroyed"] = {"share": float(np.mean([d for d, _ in destroyed])) if destroyed else None,
                               "es_win_destroyed": rate([w for d, w in destroyed if d]),
                               "es_win_survived": rate([w for d, w in destroyed if not d])}

    # ---- Sisu
    sisu, without = [], []
    for g in games:
        ev = next((e for e in g["events"] if e[2] == "play" and e[3] == "sisu"), None)
        if ev is None:
            without.append(g["winner"] == "RS")
            continue
        prev = [r for r in g["rich"] if r[0] < ev[0]]
        lo = prev[-1] if prev else None
        el, rl = (lo[2]["lore"], lo[3]["lore"]) if lo else (0, 0)
        sisu.append({"turn": own_turn(ev[0]), "lead": el - rl, "es": el, "rs_win": g["winner"] == "RS"})
    lead = collections.defaultdict(list)
    for s in sisu:
        d = s["lead"]
        k = "RSリード以上" if d <= 0 else "ES+1〜4" if d <= 4 else "ES+5〜8" if d <= 8 else "ES+9以上"
        lead[k].append(s["rs_win"])
    R["sisu"] = {"share": len(sisu) / n, "rs_win_played": rate([s["rs_win"] for s in sisu]), "rs_win_not": rate(without),
                 "turn_mean": float(np.mean([s["turn"] for s in sisu])) if sisu else None,
                 "by_lead": {k: rate(lead[k]) for k in ("RSリード以上", "ES+1〜4", "ES+5〜8", "ES+9以上")},
                 "by_turn": {str(t): rate([s["rs_win"] for s in sisu if min(s["turn"], 9) == t]) for t in range(4, 10)}}

    # ---- RS characters after round 7 / ES characters after round 5
    c7 = collections.defaultdict(list)
    for g in games:
        r = rich_at(g, 14)
        if r:
            c7[min(len(r[3]["chars"]), 3)].append(g["winner"] == "ES")
    R["rs_chars_r7"] = {k: rate(v) for k, v in sorted(c7.items())}
    it5 = collections.defaultdict(list)
    for g in games:
        r = rich_at(g, 10)
        if r:
            it5[min(len(r[3]["items"]), 5)].append(g["winner"] == "RS")
    R["rs_items_r5"] = {k: rate(v) for k, v in sorted(it5.items())}

    # ---- board fight: banished characters per game (whose)
    ban = {"ES": [], "RS": []}
    for g in games:
        b = collections.Counter()
        for e in g["events"]:
            if e[2] == "banish" and DEFS[e[3]].type == "char":
                b[e[4]] += 1      # e[4] = owner
        ban["ES"].append(b[0]); ban["RS"].append(b[1])
    R["banished_per_game"] = {s: float(np.mean(v)) for s, v in ban.items()}

    # ---- card impact: played by the end of round 6 vs not (games that reached round 6)
    imp = {}
    reach = [g for g in games if rich_at(g, 12) is not None]
    R["reach_r6"] = len(reach)
    for s in ("ES", "RS"):
        pi = SIDE_PI[s]
        rows = []
        for k in DECK_KEYS[s]:
            yes, no, tt = [], [], []
            for g in reach:
                t = next((e[0] for e in g["events"] if e[2] == "play" and e[3] == k and e[1] == pi), None)
                w = g["winner"] == s
                if t is not None and t <= 12:
                    yes.append(w); tt.append(own_turn(t))
                else:
                    no.append(w)
            if len(yes) >= 40 and len(no) >= 40:
                rows.append({"card": k, "jp": SHORT[k], "cost": DEFS[k].cost, "share": len(yes) / len(reach),
                             "win_yes": float(np.mean(yes)), "win_no": float(np.mean(no)), "n_yes": len(yes),
                             "n_no": len(no), "turn": float(np.mean(tt))})
        imp[s] = sorted(rows, key=lambda r: -(r["win_yes"] - r["win_no"]))
    R["card_impact_r6"] = imp

    # ---- typical plays per own turn (most common, with win rate), and ink choices
    plays = {}
    inks = {}
    for s in ("ES", "RS"):
        pi = SIDE_PI[s]
        pt = [per_turn_actions(g, pi) for g in games]
        wins = [g["winner"] == s for g in games]
        base = float(np.mean(wins))
        out = {}
        for t in range(1, 8):
            c = collections.defaultdict(list)
            for a, w in zip(pt, wins):
                if t in a or any(tt >= t for tt in a):
                    key = "・".join(sorted(a[t]["play"])) if a[t]["play"] else "（プレイなし）"
                    c[key].append(w)
            tot = sum(len(v) for v in c.values())
            out[t] = [(k, len(v) / tot, float(np.mean(v))) for k, v in sorted(c.items(), key=lambda x: -len(x[1]))[:4]]
        plays[s] = {"base": base, "per_turn": out}
        ic = collections.Counter()
        for a in pt:
            for t, d in a.items():
                for x in d["ink"]:
                    ic[x] += 1
        tot = sum(ic.values())
        inks[s] = [(k, v / tot) for k, v in ic.most_common(8)]
    R["plays"] = plays
    R["inks"] = inks

    # ---- mulligan: how many cards put back, and the keep rate per card (final AI)
    mul = {}
    for s in ("ES", "RS"):
        pi = SIDE_PI[s]
        put = collections.Counter(); seen = collections.Counter(); nb = []
        for g in games:
            e = next((e for e in g["events"] if e[2] == "mulligan" and e[3] == pi), None)
            if e is None:
                continue
            pb, hand = e[4], e[5]
            nb.append(len(pb))
            seen.update(hand); put.update(pb)
        mul[s] = {"put_back_mean": float(np.mean(nb)),
                  "keep_rate": {SHORT[k]: 1 - put[k] / seen[k] for k in DECK_KEYS[s] if seen[k] >= 100}}
    R["mulligan_final"] = mul
    json.dump(R, open(out_path, "w"), ensure_ascii=False, indent=1, default=str)
    print(json.dumps({k: R[k] for k in ("n", "es_win", "es_win_es_first", "es_win_rs_first", "first_player_win",
                                        "end_round_mean", "paradise_lore", "sisu", "rs_chars_r7",
                                        "banished_per_game", "lore_sources_per_game")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
