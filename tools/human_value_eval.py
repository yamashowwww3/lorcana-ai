"""How well each value net predicts the result of human games (not AI games).

For every duels.ink replay of the four decks (tools/replay_compare.py rebuilds the
states), the state at the start of each of the recording player's turns is converted
to the engine (the opponent's hidden cards sampled, several times) and each checkpoint
gives P(win) for the player. Scored against the real result: log loss, Brier score and
accuracy, overall, by deck and by turn. A net that only learned AI-vs-AI habits shows it
here. Baselines: the share of games won (a constant) and the lore lead alone.

Only aggregates are written (analysis/human_value_eval.md / .json); replays stay outside.

usage: python3 tools/human_value_eval.py REPLAY_DIR EXPORT.json CKPT [CKPT ...]
"""
import glob, gzip, json, math, os, sys
from collections import defaultdict

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "duels")); sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "tools"))
import convert as C                     # noqa: E402
import replay_compare as R              # noqa: E402
from model4 import Model4               # noqa: E402

SAMPLES = 4


def positions(path, opp_inks):
    """[(side, turn, won, [engine games...], lore lead)] of one replay."""
    d = json.loads(gzip.decompress(open(path, "rb").read()))
    side = R.deck_side(d.get("decklist") or [])
    if side is None:
        return []
    ts, _ = R.turns_of(d)
    won = d.get("winner") == d["perspective"]
    out = []
    for t in ts:
        st = C.compact(R.live_form(t["state"], opp_inks))
        gs = []
        try:
            for s in range(SAMPLES):
                conv = C.to_engine(st, seed=1000 + s)
                if conv.g.P[conv.me].side != side or conv.g.winner is not None:
                    break
                gs.append((conv.g, conv.me))
        except Exception:               # noqa: BLE001  a state the converter cannot read
            continue
        if len(gs) == SAMPLES:
            g, pm = gs[0]
            out.append((side, t["turn"], won, gs, g.P[pm].lore - g.P[1 - pm].lore))
    return out


def scores(p, y):
    p = np.clip(np.asarray(p, float), 1e-4, 1 - 1e-4); y = np.asarray(y, float)
    return {"n": int(len(y)), "logloss": float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p))),
            "brier": float(np.mean((p - y) ** 2)), "acc": float(np.mean((p > 0.5) == (y > 0.5)))}


def main():
    rdir, export, ckpts = sys.argv[1], sys.argv[2], sys.argv[3:]
    ex = json.load(open(export, encoding="utf-8"))
    inks = {v["data"]["replay"]["url"].rsplit("/", 1)[-1]: v["data"].get("opponent_deck_colors")
            for v in ex["details"].values()}
    pos, games = [], defaultdict(int)
    for f in sorted(glob.glob(os.path.join(rdir, "*.json.gz"))):
        ps = positions(f, inks.get(os.path.basename(f)[:-8]))
        if ps:
            games[ps[0][0]] += 1
        pos += ps
    print("positions", len(pos), dict(games), flush=True)
    y = [1.0 if p[2] else 0.0 for p in pos]
    # baselines: the share of games won by deck; the lore lead through a logistic curve fitted here
    share = {s: np.mean([yy for p, yy in zip(pos, y) if p[0] == s] or [0.5]) for s in games}
    preds = {"定数（デッキ別の勝率）": [share[p[0]] for p in pos]}
    lead = np.asarray([p[4] for p in pos], float)
    a, b = 0.0, 0.1
    for _ in range(200):                # Newton on a 2-parameter logistic
        z = a + b * lead; q = 1 / (1 + np.exp(-z)); w = q * (1 - q) + 1e-9
        g = np.array([np.sum(q - y), np.sum((q - y) * lead)])
        H = np.array([[np.sum(w), np.sum(w * lead)], [np.sum(w * lead), np.sum(w * lead * lead)]])
        a, b = np.array([a, b]) - np.linalg.solve(H + 1e-6 * np.eye(2), g)
    preds["ロア差だけ（この試合で当てはめ）"] = list(1 / (1 + np.exp(-(a + b * lead))))
    for ck in ckpts:
        m = Model4.load(os.path.join(ROOT, ck))
        preds[ck] = [float(np.mean([m.values(g.P[pm].side, pm, [g])[0] for g, pm in p[3]])) for p in pos]
        print(ck, scores(preds[ck], y), flush=True)
    out = {"games": dict(games), "positions": len(pos), "samples": SAMPLES, "models": {}}
    for k, p in preds.items():
        r = {"all": scores(p, y)}
        for s in games:
            idx = [i for i, q in enumerate(pos) if q[0] == s]
            r[s] = scores([p[i] for i in idx], [y[i] for i in idx])
        for lo, hi in ((1, 3), (4, 6), (7, 99)):
            idx = [i for i, q in enumerate(pos) if lo <= (q[1] or 0) <= hi]
            if idx:
                r[f"turn{lo}-{hi}"] = scores([p[i] for i in idx], [y[i] for i in idx])
        out["models"][k] = r
    json.dump(out, open(os.path.join(ROOT, "analysis", "human_value_eval.json"), "w"), ensure_ascii=False, indent=1)
    L = ["# 人間の試合で価値ネットの予測を採点する", "",
         f"kamishow エクスポート（13人のランク戦）の4デッキのリプレイ {sum(games.values())} 試合"
         f"（{', '.join(f'{s} {n}' for s, n in sorted(games.items()))}）、自分の各ターン開始時の局面 {len(pos)} 個。"
         f"相手の見えない札は{SAMPLES}通りに引き直して平均。数値は小さいほど良い（対数損失・ブライア）、正答率は大きいほど良い。", "",
         "| 予測 | 対数損失 | ブライア | 正答率 | ターン1-3 | ターン4-6 | ターン7- |", "|---|---|---|---|---|---|---|"]
    for k, r in out["models"].items():
        t = lambda key: f"{r[key]['logloss']:.3f}" if key in r else "-"
        L.append(f"| {k} | {r['all']['logloss']:.3f} | {r['all']['brier']:.3f} | {100 * r['all']['acc']:.1f}% | "
                 f"{t('turn1-3')} | {t('turn4-6')} | {t('turn7-99')} |")
    L += ["", "デッキ別の対数損失:", "", "| 予測 | " + " | ".join(sorted(games)) + " |", "|---|" + "---|" * len(games)]
    for k, r in out["models"].items():
        L.append(f"| {k} | " + " | ".join(f"{r[s]['logloss']:.3f}" for s in sorted(games)) + " |")
    if ckpts:                           # calibration of the last checkpoint by turn and seat
        ck = ckpts[-1]
        first = [p[3][0][0].first == p[3][0][1] for p in pos]
        L += ["", f"## 序盤の見積もり（{ck.replace('checkpoints/', '').replace('.npz', '')}、先攻・後攻別）", "",
              "| ターン | 席 | 局面 | 予測の平均 | 実際の勝率 |", "|---|---|---|---|---|"]
        cal = []
        for lo, hi in ((1, 1), (2, 2), (3, 3), (4, 6), (7, 99)):
            for fi in (True, False):
                idx = [i for i, q in enumerate(pos) if lo <= (q[1] or 0) <= hi and first[i] == fi]
                if not idx:
                    continue
                mp, my = float(np.mean([preds[ck][i] for i in idx])), float(np.mean([y[i] for i in idx]))
                cal.append({"turns": [lo, hi], "first": fi, "n": len(idx), "pred": mp, "actual": my})
                L.append(f"| {lo if lo == hi else f'{lo}-' + ('' if hi == 99 else str(hi))} | {'先攻' if fi else '後攻'} | "
                         f"{len(idx)} | {mp:.3f} | {my:.3f} |")
        out["calibration"] = {"model": ck, "rows": cal}
        json.dump(out, open(os.path.join(ROOT, "analysis", "human_value_eval.json"), "w"), ensure_ascii=False, indent=1)
        L += ["", "価値ネットは同じ強さの相手（自己対戦）を前提にしている。この13人がランク戦の相手より強いぶんは、"
              "予測が実際より低く出るずれとして現れる。同じ局面で手を比べるときには影響しない。"]
    open(os.path.join(ROOT, "analysis", "human_value_eval.md"), "w", encoding="utf-8").write("\n".join(L) + "\n")
    print("\n".join(L))


if __name__ == "__main__":
    main()
