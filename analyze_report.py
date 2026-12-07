"""Analyse raw search-vs-search games (analysis/raw/*.pkl.gz) for the report.

Outputs analysis/report_stats.json and prints a readable digest:
  - win turn, lore curves of winners vs losers
  - win rate by board/lore state after N rounds (bucket tables + small trees)
  - Sisu / Paradise / Dime specifics
  - opening lines (cards played on own turns 1..4) with frequency and win rate
  - a few fast wins following the most common good lines, turn by turn
"""
import collections
import glob
import gzip
import json
import os
import pickle
import sys

import numpy as np

from engine import DEFS

HERE = os.path.dirname(os.path.abspath(__file__))
SIDE_PI = {"ES": 0, "RS": 1}

SHORT = {
    "diablo_spy": "スパイ", "ursula_dec": "アースラ騙し屋", "diablo_servant": "石使いの召使い",
    "toulouse": "トゥルーズ", "ancient_ways": "昔ながら", "touch_sky": "TOUCH",
    "ursula_all": "アースラ七つの海", "max_goof": "マックス", "huntsman": "兵士",
    "diablo_herald": "忠実なる使い魔", "pete": "ピート", "malicious": "俺は悪党",
    "raging_fire": "熱い心", "storm": "風よ吹け", "muses": "ミューズ", "elinor": "エリノア",
    "paradise": "パラダイスの滝",
    "orb": "生命の宝球", "pawpsicle": "アイスポー", "liquidator": "リキッデーター",
    "jebidiah": "ジェデダイア", "hide_away": "隠すなら森", "azurite": "アズライト",
    "basil": "バジル", "coil": "コイル", "inkrunner": "インクランナー", "trap": "ワナ",
    "belle": "ベル", "brawl": "乱闘", "quill": "魚の骨ペン", "maurice": "モーリス",
    "scrooge": "スクルージ", "ariel": "アリエル", "tamatoa_gorgeous": "タマトアG",
    "scar": "スカー", "be_prepared": "BE PREPARED", "dime": "ダイム", "sisu": "シスー",
    "tamatoa_shiny": "タマトアS",
}


def own_turn(t):
    return (t + 1) // 2


def load_games():
    games = []
    for f in sorted(glob.glob(os.path.join(HERE, "analysis", "raw", "*.pkl.gz"))):
        with gzip.open(f, "rb") as fh:
            games.extend(pickle.load(fh))
    return games


def label_play(e):
    k, mode = e[3], e[4]
    s = SHORT[k]
    if mode == "sing":
        s += "(歌)"
    elif mode == "shift":
        s += "(変身)"
    elif mode in ("belle", "scrooge"):
        s += "(無料)"
    return s


def per_turn_actions(g, pi):
    """own turn -> dict(play=[...], ink=[...], quest=n, chal=n, move=n)."""
    out = collections.defaultdict(lambda: {"play": [], "ink": [], "quest": 0, "chal": 0, "move": 0, "act": []})
    for e in g["events"]:
        t, act, typ = e[0], e[1], e[2]
        if act != pi or typ in ("mulligan", "opening"):
            continue
        d = out[own_turn(t)]
        if typ == "play":
            d["play"].append(label_play(e))
        elif typ in ("ink", "ink_quill"):
            d["ink"].append(SHORT[e[3]])
        elif typ == "quest":
            d["quest"] += 1
        elif typ == "challenge":
            d["chal"] += 1
        elif typ == "move":
            d["move"] += 1
        elif typ == "act":
            d["act"].append(SHORT[e[3]])
    return out


def rich_at(g, turn):
    for r in g["rich"]:
        if r[0] == turn:
            return r
    return None


def board_feats(b, pi_side):
    chars = b["chars"]
    return {
        "lore": b["lore"], "ink": b["ink"], "hand": b["hand"], "n_chars": len(chars),
        "board_lore": sum(c[3] for c in chars), "n_items": len(b["items"]), "n_locs": len(b["locs"]),
        "small_chars": sum(1 for c in chars if c[1] <= 2),
    }


def tree(X, y, names, depth=2, min_leaf=80):
    """Tiny CART (gini) on numeric features; returns readable rules."""
    rules = []

    def gini(v):
        p = v.mean() if len(v) else 0
        return 2 * p * (1 - p)

    def rec(idx, d, path):
        v = y[idx]
        if d == depth or len(idx) < 2 * min_leaf:
            rules.append((path, len(idx), float(v.mean())))
            return
        best = None
        for j, nm in enumerate(names):
            xs = X[idx, j]
            for thr in np.unique(np.quantile(xs, np.linspace(0.1, 0.9, 17))):
                L, R = idx[xs <= thr], idx[xs > thr]
                if len(L) < min_leaf or len(R) < min_leaf:
                    continue
                s = (len(L) * gini(y[L]) + len(R) * gini(y[R])) / len(idx)
                if best is None or s < best[0]:
                    best = (s, j, thr, L, R)
        if best is None or best[0] >= gini(v) - 1e-4:
            rules.append((path, len(idx), float(v.mean())))
            return
        _, j, thr, L, R = best
        rec(L, d + 1, path + [f"{names[j]} <= {thr:g}"])
        rec(R, d + 1, path + [f"{names[j]} > {thr:g}"])

    rec(np.arange(len(y)), 0, [])
    return rules


def main():
    games = load_games()
    n = len(games)
    R = {"n": n}
    print("games", n)
    es_w = np.array([g["winner"] == "ES" for g in games])
    R["ES_win"] = float(es_w.mean())
    for s in ("ES", "RS"):
        R[f"{s}_win_first"] = float(np.mean([g["winner"] == s for g in games if g["first"] == s]))
        R[f"{s}_win_second"] = float(np.mean([g["winner"] == s for g in games if g["first"] != s]))
    print({k: round(v, 3) for k, v in R.items() if k != "n"})

    # ---- win turn per winner side
    wt = {s: collections.Counter(own_turn(g["turn"]) for g in games if g["winner"] == s) for s in ("ES", "RS")}
    R["win_turn"] = {s: dict(sorted(v.items())) for s, v in wt.items()}
    R["win_turn_mean"] = {s: float(np.mean([own_turn(g["turn"]) for g in games if g["winner"] == s])) for s in ("ES", "RS")}
    print("win turn", R["win_turn_mean"], R["win_turn"])

    # ---- lore curves (end of own turn N) winners vs losers
    curves = {}
    for s in ("ES", "RS"):
        pi = SIDE_PI[s]
        c = collections.defaultdict(lambda: {"win": [], "loss": []})
        for g in games:
            res = "win" if g["winner"] == s else "loss"
            for r in g["rich"]:
                if r[1] == pi:
                    c[own_turn(r[0])][res].append((r[2 + pi]["lore"], r[2 + 1 - pi]["lore"]))
        curves[s] = {t: {k: [float(np.mean([x[0] for x in v])), float(np.mean([x[1] for x in v])), len(v)]
                         for k, v in d.items() if len(v) >= 30} for t, d in sorted(c.items()) if t <= 12}
    R["lore_curves"] = curves
    for s in ("ES", "RS"):
        print("curve", s, {t: {k: [round(v[0], 1), round(v[1], 1)] for k, v in d.items()} for t, d in curves[s].items()})

    # ---- state after N rounds (end of second player's N-th turn) -> ES win
    names = ["lore_diff", "ES_board_lore", "RS_board_lore", "ES_chars", "RS_chars", "ES_ink", "RS_ink",
             "RS_items", "ES_small", "ES_paradise", "ES_hand", "RS_hand"]
    R["rounds"] = {}
    for N in (3, 4, 5, 6, 7, 8):
        X, y = [], []
        for g in games:
            r = rich_at(g, 2 * N)
            if r is None:
                continue
            e, rs = r[2], r[3]
            fe, fr = board_feats(e, "ES"), board_feats(rs, "RS")
            X.append([fe["lore"] - fr["lore"], fe["board_lore"], fr["board_lore"], fe["n_chars"], fr["n_chars"],
                      fe["ink"], fr["ink"], fr["n_items"], fe["small_chars"], fe["n_locs"], fe["hand"], fr["hand"]])
            y.append(g["winner"] == "ES")
        X = np.array(X, float); y = np.array(y, float)
        if len(y) < 200:
            continue
        # correlations & single-feature buckets
        corr = {nm: float(np.corrcoef(X[:, j], y)[0, 1]) for j, nm in enumerate(names) if X[:, j].std() > 0}
        rules = tree(X, y, names, depth=3, min_leaf=max(60, len(y) // 25))
        R["rounds"][N] = {"n": len(y), "ES_win": float(y.mean()), "corr": corr,
                          "rules": rules, "mean": {nm: float(X[:, j].mean()) for j, nm in enumerate(names)}}
        print(f"\n== round {N}: n={len(y)} ES win {y.mean():.3f}")
        print(" corr", {k: round(v, 2) for k, v in sorted(corr.items(), key=lambda x: -abs(x[1]))})
        print(" mean", {k: round(v, 1) for k, v in R["rounds"][N]["mean"].items()})
        for path, m, p in rules:
            print(f"   {' & '.join(path):70s} n={m:4d} ES {p:.2f}")
        # lore diff x board-lore diff table
        ld = X[:, 0]; bl = X[:, 1] - X[:, 2]
        tab = {}
        for a_name, amask in (("ES+3以上", ld >= 3), ("差2以内", np.abs(ld) <= 2), ("RS+3以上", ld <= -3)):
            for b_name, bmask in (("場のロアES多", bl >= 2), ("場のロア同程度", np.abs(bl) <= 1), ("場のロアRS多", bl <= -2)):
                m = amask & bmask
                tab[f"{a_name}|{b_name}"] = (int(m.sum()), float(y[m].mean()) if m.sum() else None)
        R["rounds"][N]["lore_x_board"] = tab
        print(" lore x board", {k: (v[0], round(v[1], 2) if v[1] is not None else None) for k, v in tab.items()})

    # ---- Sisu
    sisu = []
    for g in games:
        for i, e in enumerate(g["events"]):
            if e[2] == "play" and e[3] == "sisu":
                kills = 0
                for e2 in g["events"][i + 1:]:
                    if e2[2] == "sisu_kill" and e2[0] == e[0]:
                        kills += 1
                    elif e2[0] != e[0]:
                        break
                # lore at the start of that turn (end of previous turn)
                prev = [r for r in g["rich"] if r[0] < e[0]]
                lo = prev[-1] if prev else None
                es_lore = lo[2]["lore"] if lo else 0
                rs_lore = lo[3]["lore"] if lo else 0
                es_chars = len(lo[2]["chars"]) if lo else 0
                sisu.append({"turn": own_turn(e[0]), "kills": kills, "es_lore": es_lore, "rs_lore": rs_lore,
                             "es_chars": es_chars, "rs_win": g["winner"] == "RS", "mode": e[4]})
                break
    played = len(sisu)
    R["sisu"] = {"games_played": played, "rate": played / n,
                 "rs_win_when": float(np.mean([s["rs_win"] for s in sisu])) if sisu else None,
                 "rs_win_without": float(np.mean([g["winner"] == "RS" for g in games
                                                  if not any(e[2] == "play" and e[3] == "sisu" for e in g["events"])])),
                 "avg_turn": float(np.mean([s["turn"] for s in sisu])), "avg_kills": float(np.mean([s["kills"] for s in sisu]))}
    b = {}
    for lab, f in (("ES14以下", lambda s: s["es_lore"] <= 14), ("ES15-17", lambda s: 15 <= s["es_lore"] <= 17),
                   ("ES18以上", lambda s: s["es_lore"] >= 18)):
        v = [s["rs_win"] for s in sisu if f(s)]
        b[lab] = (len(v), float(np.mean(v)) if v else None)
    R["sisu"]["by_es_lore"] = b
    b = {}
    for k in range(0, 6):
        v = [s["rs_win"] for s in sisu if (s["kills"] == k if k < 5 else s["kills"] >= 5)]
        b[str(k)] = (len(v), float(np.mean(v)) if v else None)
    R["sisu"]["by_kills"] = b
    b = {}
    for t in range(5, 12):
        v = [s["rs_win"] for s in sisu if (s["turn"] == t if t < 11 else s["turn"] >= 11)]
        b[str(t)] = (len(v), float(np.mean(v)) if v else None)
    R["sisu"]["by_turn"] = b
    lead = {}
    for lab, f in (("RSがリード以上", lambda s: s["rs_lore"] >= s["es_lore"]),
                   ("ES+1〜4", lambda s: 1 <= s["es_lore"] - s["rs_lore"] <= 4),
                   ("ES+5〜8", lambda s: 5 <= s["es_lore"] - s["rs_lore"] <= 8),
                   ("ES+9以上", lambda s: s["es_lore"] - s["rs_lore"] >= 9)):
        v = [s["rs_win"] for s in sisu if f(s)]
        lead[lab] = (len(v), float(np.mean(v)) if v else None)
    R["sisu"]["by_lead"] = lead
    print("\nSisu", json.dumps(R["sisu"], ensure_ascii=False))

    # ---- Paradise: first play turn and location lore
    par = collections.defaultdict(list)
    locl = collections.defaultdict(list)
    for g in games:
        ft = None
        for e in g["events"]:
            if e[2] == "play" and e[3] == "paradise" and e[1] == 0:
                ft = own_turn(e[0]); break
        par["なし" if ft is None else str(min(ft, 9))].append(g["winner"] == "ES")
        ll = (g["lore_src"]["ES"] or {}).get("location", 0)
        locl[min(ll // 4, 4)].append(g["winner"] == "ES")
    R["paradise_first_turn"] = {k: (len(v), float(np.mean(v))) for k, v in sorted(par.items())}
    R["location_lore"] = {f"{4*k}-{4*k+3}" if k < 4 else "16+": (len(v), float(np.mean(v))) for k, v in sorted(locl.items())}
    print("paradise first turn", R["paradise_first_turn"])
    print("location lore", R["location_lore"])

    # ---- RS items on board after round 5
    it = collections.defaultdict(list)
    for g in games:
        r = rich_at(g, 10)
        if r:
            it[min(len(r[3]["items"]), 6)].append(g["winner"] == "RS")
    R["rs_items_r5"] = {k: (len(v), float(np.mean(v))) for k, v in sorted(it.items())}
    print("RS items after round 5", R["rs_items_r5"])

    # ---- Dime targets
    dt = collections.Counter(); dl = []
    for g in games:
        for e in g["events"]:
            if e[2] == "dime_target":
                dt[SHORT[e[3]]] += 1; dl.append(e[4])
    R["dime"] = {"targets": dict(dt.most_common()), "avg_lore": float(np.mean(dl)) if dl else None, "n": len(dl)}
    print("dime", R["dime"])

    # ---- opening lines
    R["lines"] = {}
    for s in ("ES", "RS"):
        pi = SIDE_PI[s]
        for pos in ("first", "second"):
            G = [g for g in games if (g["first"] == s) == (pos == "first")]
            base = float(np.mean([g["winner"] == s for g in G]))
            pt = [per_turn_actions(g, pi) for g in G]
            wins = [g["winner"] == s for g in G]
            out = {"n": len(G), "base": base, "per_turn": {}, "lines3": [], "lines4": []}
            for t in range(1, 6):
                c = collections.defaultdict(list)
                for a, w in zip(pt, wins):
                    key = " + ".join(sorted(a[t]["play"])) if a[t]["play"] else "（プレイなし）"
                    c[key].append(w)
                rows = sorted(((k, len(v), float(np.mean(v))) for k, v in c.items() if len(v) >= 25),
                              key=lambda x: -x[1])[:12]
                out["per_turn"][t] = rows
            for L, nm in ((3, "lines3"), (4, "lines4")):
                c = collections.defaultdict(list)
                for a, w in zip(pt, wins):
                    key = " ／ ".join(("・".join(sorted(a[t]["play"])) if a[t]["play"] else "—") for t in range(1, L + 1))
                    c[key].append(w)
                rows = sorted(((k, len(v), float(np.mean(v))) for k, v in c.items() if len(v) >= (15 if L == 3 else 10)),
                              key=lambda x: -x[2])
                out[nm] = rows[:15]
                out[nm + "_common"] = sorted(((k, len(v), float(np.mean(v))) for k, v in c.items()), key=lambda x: -x[1])[:10]
            # card first played by own turn t -> win rate (play early)
            early = {}
            for k in SHORT:
                if DEFS[k].key not in SHORT:
                    continue
            R["lines"][f"{s}|{pos}"] = out
            print(f"\n######## {s} {pos} n={len(G)} base {base:.3f}")
            for t, rows in out["per_turn"].items():
                print(f" T{t}:", "; ".join(f"{k} n{m} {p:.2f}" for k, m, p in rows[:8]))
            print(" best 3-turn lines:")
            for k, m, p in out["lines3"][:10]:
                print(f"   {k}  n{m} {p:.2f}")
            print(" common 3-turn lines:")
            for k, m, p in out["lines3_common"][:8]:
                print(f"   {k}  n{m} {p:.2f}")
            print(" best 4-turn lines:")
            for k, m, p in out["lines4"][:8]:
                print(f"   {k}  n{m} {p:.2f}")

    paradise_extra(games, R)
    milestones(games, R)
    json.dump(R, open(os.path.join(HERE, "analysis", "report_stats.json"), "w"), ensure_ascii=False, indent=1,
              default=str)


def paradise_extra(games, R):
    B = collections.defaultdict(list)
    played = destroyed = 0; win_d = []; win_nd = []; att = collections.Counter(); dt = collections.Counter()
    for g in games:
        pt = next((own_turn(e[0]) for e in g["events"] if e[2] == "play" and e[3] == "paradise" and e[1] == 0), None)
        if pt is None:
            B["none"].append(g["winner"] == "ES"); continue
        played += 1
        loc = (g["lore_src"]["ES"] or {}).get("location", 0)
        B["0-3" if loc < 4 else "4-7" if loc < 8 else "8-11" if loc < 12 else "12+"].append(g["winner"] == "ES")
        b = [own_turn(e[0]) for e in g["events"] if e[2] == "banish" and e[3] == "paradise"]
        for e in g["events"]:
            if e[2] == "challenge" and e[4] == "paradise":
                att[SHORT[e[3]]] += 1
        if b:
            destroyed += 1; win_d.append(g["winner"] == "ES"); dt[b[0] - pt] += 1
        else:
            win_nd.append(g["winner"] == "ES")
    R["paradise"] = {"buckets": {k: (len(v), float(np.mean(v))) for k, v in B.items()},
                     "played": played, "destroyed": destroyed,
                     "win_destroyed": float(np.mean(win_d)) if win_d else None,
                     "win_survived": float(np.mean(win_nd)) if win_nd else None,
                     "attackers": dict(att.most_common()), "turns_to_destroy": dict(sorted(dt.items()))}
    print("paradise", json.dumps(R["paradise"], ensure_ascii=False))
    # RS characters on board after round 7 -> ES win
    c = collections.defaultdict(list)
    for g in games:
        r = rich_at(g, 14)
        if r:
            c[min(len(r[3]["chars"]), 4)].append(g["winner"] == "ES")
    R["rs_chars_r7"] = {k: (len(v), float(np.mean(v))) for k, v in sorted(c.items())}
    print("RS chars after round 7", R["rs_chars_r7"])


def first_play_turns(g, pi):
    """card label -> first own turn played (any mode); also pseudo keys for move/shift/free."""
    out = {}
    for e in g["events"]:
        if e[1] != pi:
            continue
        t = own_turn(e[0])
        if e[2] == "play":
            out.setdefault(SHORT[e[3]], t)
            if e[4] == "shift":
                out.setdefault(SHORT[e[3]] + "(変身)", t)
            if e[4] in ("belle", "scrooge"):
                out.setdefault(SHORT[e[3]] + "(無料)", t)
            if e[4] == "sing":
                out.setdefault(SHORT[e[3]] + "(歌)", t)
        elif e[2] == "move":
            out.setdefault("場所へ移動", t)
        elif e[2] == "challenge":
            out.setdefault("チャレンジ", t)
    return out


def milestones(games, R):
    """Win rate when X happened by own turn T vs not (games where the side got its turn T)."""
    R["milestones"] = {}
    R["lore_diff_curve"] = {}
    for s in ("ES", "RS"):
        pi = SIDE_PI[s]
        fp = [first_play_turns(g, pi) for g in games]
        last = []   # last own turn the side actually played
        for g in games:
            lt = 0
            for r in g["rich"]:
                if r[1] == pi:
                    lt = max(lt, own_turn(r[0]))
            last.append(lt)
        wins = np.array([g["winner"] == s for g in games])
        rows = []
        keys = sorted({k for d in fp for k in d})
        for pos in ("all", "first", "second"):
            pm = np.array([pos == "all" or (g["first"] == s) == (pos == "first") for g in games])
            for k in keys:
                for T in range(1, 10):
                    reach = np.array([l >= T for l in last]) & pm
                    did = np.array([d.get(k, 99) <= T for d in fp]) & reach
                    nd = reach & ~did
                    if did.sum() >= 60 and nd.sum() >= 60:
                        rows.append({"pos": pos, "what": k, "by": T, "n_yes": int(did.sum()), "win_yes": float(wins[did].mean()),
                                     "n_no": int(nd.sum()), "win_no": float(wins[nd].mean()),
                                     "share": float(did.sum() / reach.sum())})
        R["milestones"][s] = rows
        print(f"\n==== milestones {s} (all positions), sorted by lift")
        best = {}
        for r in rows:
            if r["pos"] != "all":
                continue
            lift = r["win_yes"] - r["win_no"]
            if r["what"] not in best or lift > best[r["what"]][0]:
                best[r["what"]] = (lift, r)
        for k, (lift, r) in sorted(best.items(), key=lambda x: -x[1][0]):
            print(f"  {k:18s} by T{r['by']}: yes {r['win_yes']:.2f} (n{r['n_yes']}, {r['share']:.0%})  no {r['win_no']:.2f} (n{r['n_no']})  lift {lift:+.2f}")
    # ES win rate by lore diff after round N
    for N in (4, 5, 6, 7, 8):
        c = collections.defaultdict(list)
        for g in games:
            r = rich_at(g, 2 * N)
            if r is None:
                continue
            d = r[2]["lore"] - r[3]["lore"]
            c[max(-6, min(12, d))].append(g["winner"] == "ES")
        R["lore_diff_curve"][N] = {d: (len(v), float(np.mean(v))) for d, v in sorted(c.items())}
        print(f" round {N} ES win by lore diff:", {d: (len(v), round(float(np.mean(v)), 2)) for d, v in sorted(c.items())})


def show_game(g, max_turn=12):
    """Turn-by-turn digest of one game (for picking illustrative wins)."""
    for t in range(1, g["turn"] + 1):
        pi = (g["first"] == "RS") ^ (t % 2 == 0)
        pi = int(pi)
        side = "ES" if pi == 0 else "RS"
        d = per_turn_actions(g, pi)[own_turn(t)]
        r = rich_at(g, t)
        lore = f"{r[2]['lore']}-{r[3]['lore']}" if r else "end"
        board = ""
        if r:
            b = r[2 + pi]
            board = "場:" + ",".join(SHORT[c[0]] for c in b["chars"]) + (" 場所:" + ",".join(SHORT[x] for x in b["locs"]) if b["locs"] else "") + (" アイテム:" + ",".join(SHORT[x] for x in b["items"]) if b["items"] else "")
        print(f"T{own_turn(t)} {side} インク:{'/'.join(d['ink']) or '-'} プレイ:{'・'.join(d['play']) or '-'} 起動:{'・'.join(d['act']) or '-'} "
              f"クエスト{d['quest']} チャレンジ{d['chal']} 移動{d['move']} ロアES-RS {lore} {board}")


if __name__ == "__main__":
    main()
