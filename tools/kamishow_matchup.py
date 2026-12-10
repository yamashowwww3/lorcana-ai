"""Which opening cards matter against which opponent, from human games (kamishow).

usage: python3 tools/kamishow_matchup.py EXPORT.json [out.md]

The kamishow players mulliganed without seeing the opponent's colours, so the
hand they kept does not depend on the opponent. Comparing, opponent by
opponent, the games where a card was in the final hand (after the mulligan)
with those where it was not therefore measures how much that card helps in
that matchup, without the bias of matchup-aware mulligans.

Per deck, a logistic regression of the result on: first player, the count of
each card in the final hand (beta), the opponent's colours (the matchup), and
card x opponent colours (gamma). gamma is shrunk hard toward zero with a
weight chosen by 5-fold cross-validation: where the data cannot tell a
matchup apart, the correction stays zero and the mulligan aims for the best
hand regardless of the opponent. Writes checkpoints/human_matchup.json
(coefficients only) and a report.
"""
import json, os, random, sys
from collections import Counter

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools")); sys.path.insert(0, os.path.join(ROOT, "duels")); sys.path.insert(0, ROOT)
from kamishow_mulligan import COLOURS, DECKN, MIN_OVERLAP, cid, ekey, overlap  # noqa: E402
import convert as C  # noqa: E402

OUT = os.path.join(ROOT, "checkpoints", "human_matchup.json")
MIN_GROUP = 25        # opponent colour pairs with fewer games for the deck go to "other"
LAMS = (1e9, 300.0, 100.0, 30.0, 10.0)
LAM_BETA, LAM_OPP = 3.0, 3.0


def colours_key(cols):
    return "/".join(sorted(c.lower() for c in cols or []))


def load(path):
    d = json.load(open(path, encoding="utf-8"))
    out = []
    for x in (v["data"] for v in d["details"].values()):
        side = COLOURS.get(tuple(sorted(x.get("own_deck_colors") or [])))
        fh = (x.get("mulligan") or {}).get("final_hand") or []
        if not side or len(fh) != 7 or overlap(side, x) < MIN_OVERLAP:
            continue
        keys = [ekey(cid(c)) for c in fh]
        out.append({"side": side, "opp": colours_key(x.get("opponent_deck_colors")),
                    "first": x.get("turn") == "first", "win": x.get("result") == "win",
                    "hand": Counter(k for k in keys if k in DECKN[side])})
    return out


def design(gs, cards, groups):
    gi = {g: i for i, g in enumerate(groups)}
    nc, ng = len(cards), len(groups)
    X = np.zeros((len(gs), 2 + nc + ng + nc * ng))
    for r, g in enumerate(gs):
        o = gi.get(g["opp"], gi["other"])
        X[r, 0] = 1.0
        X[r, 1] = g["first"]
        for j, c in enumerate(cards):
            n = g["hand"].get(c, 0)
            X[r, 2 + j] = n
            X[r, 2 + nc + ng + o * nc + j] = n
        X[r, 2 + nc + o] = 1.0
    y = np.array([g["win"] for g in gs], float)
    return X, y


def penalty(cards, groups, lam):
    nc, ng = len(cards), len(groups)
    return np.concatenate([[0.0, 0.0], np.full(nc, LAM_BETA), np.full(ng, LAM_OPP), np.full(nc * ng, lam)])


def fit(X, y, pen, iters=50):
    w = np.zeros(X.shape[1])
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(X @ w)))
        g = X.T @ (p - y) + pen * w
        H = (X * (p * (1 - p))[:, None]).T @ X + np.diag(pen + 1e-6)
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-7:
            break
    return w


def logloss(X, y, w):
    p = np.clip(1 / (1 + np.exp(-(X @ w))), 1e-6, 1 - 1e-6)
    return float(-(y * np.log(p) + (1 - y) * np.log(1 - p)).mean())


def main(path, out_md=None):
    gs = load(path)
    res, lines = {}, ["# 相手の色ごとに効く初手の札（kamishow の13人、色非公開のマリガン）", "",
                      "最終手札（引き直した後）にある札と勝敗の関係を、相手の色ごとに比べた。マリガンは相手を知らずにしているので、"
                      "手札の中身は相手と無関係に決まっている。補正（γ）は交差検証で選んだ強さでゼロに寄せてある。"
                      "数字は「その札が1枚あるとき、その相手での勝率がおよそ何ポイント変わるか」（ほかの札・先後・相手の強さを調整したあと）。", ""]
    for side in ("ES", "RS", "AE", "AR"):
        sg = [g for g in gs if g["side"] == side]
        if len(sg) < 60:
            continue
        cards = sorted(DECKN[side])
        cnt = Counter(g["opp"] for g in sg)
        groups = sorted(o for o, n in cnt.items() if n >= MIN_GROUP) + ["other"]
        X, y = design(sg, cards, groups)
        idx = list(range(len(sg)))
        random.Random(0).shuffle(idx)
        folds = [idx[i::5] for i in range(5)]
        cv = {}
        for lam in LAMS:
            ll = 0.0
            for f in folds:
                tr = np.array(sorted(set(idx) - set(f)))
                te = np.array(f)
                w = fit(X[tr], y[tr], penalty(cards, groups, lam))
                ll += logloss(X[te], y[te], w) * len(te)
            cv[lam] = ll / len(sg)
        best = min(cv, key=cv.get)
        w = fit(X, y, penalty(cards, groups, best))
        nc, ng = len(cards), len(groups)
        gam = w[2 + nc + ng:].reshape(ng, nc)
        beta = w[2:2 + nc]
        res[side] = {"groups": groups, "lam": best, "games": len(sg),
                     "cv_logloss": {str(k): round(v, 4) for k, v in cv.items()},
                     "beta": {c: round(float(b), 4) for c, b in zip(cards, beta)},
                     "gamma": {g: {c: round(float(gam[i, j]), 4) for j, c in enumerate(cards) if abs(gam[i, j]) > 1e-4}
                               for i, g in enumerate(groups)}}
        gain = cv[1e9] - cv[best]
        lines += [f"## {side}（{len(sg)}戦）", "",
                  f"相手別の補正なし 対 あり（交差検証の対数損失）: {cv[1e9]:.4f} → {cv[best]:.4f}"
                  f"（{'補正が効いている' if gain > 0.002 else 'ほぼ差なし：相手によらず一番良い手を目指してよい'}）", ""]
        if best >= 1e9:
            continue
        lines += ["| 相手の色 | 試合 | この相手で残したい札 | この相手で戻したい札 |", "|---|---|---|---|"]
        for i, g in enumerate(groups):
            n = sum(1 for x in sg if (x["opp"] if x["opp"] in groups else "other") == g)
            order = np.argsort(gam[i])
            pos = [f"{C.jp(cards[j])} +{gam[i, j] * 25:.1f}" for j in order[::-1][:3] if gam[i, j] * 25 >= 0.5]
            neg = [f"{C.jp(cards[j])} {gam[i, j] * 25:.1f}" for j in order[:3] if gam[i, j] * 25 <= -0.5]
            lines.append(f"| {g} | {n} | {'、'.join(pos) or '-'} | {'、'.join(neg) or '-'} |")
        lines.append("")
    json.dump(res, open(OUT, "w"), indent=1, sort_keys=True)
    text = "\n".join(lines) + "\n"
    if out_md:
        open(out_md, "w", encoding="utf-8").write(text)
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
