"""Opening-hand value per matchup, and a mulligan that aims for a good hand.

The mulligan net (model4.mnet) scores the put-back itself (kept cards, how
many go back) and learned from the choices it made: it drifted into habits
(AR put its 1-cost Taffyta back in every hand; RS put all 7 back in a third
of its games). Here what is judged is the hand: P(win | the 7 cards after the
mulligan, my deck, the opponent's deck, who starts). Every recorded game has
an opening hand, whatever mulligan made it, so the habits do not feed
themselves.

Model, one per deck of mine: logistic regression on the hand's features
(each card of the deck: at least one copy, more copies; the curve: inkable
cards, 1/2/3-cost characters, cheap and expensive cards, card types), with a
weight per feature shared by all opponents plus one per opponent deck, and a
base rate per (opponent, who starts).

Training data: the mulligans recorded by play4 (hand, cards put back, ...,
won). The cards drawn in their place were not recorded, so a record stands
for its kept cards plus the put-back number of cards drawn at random from the
rest of the deck: its features are the average over such draws. (New games
record the hand after the mulligan, "opening", used as it is.)

Mulligan: every distinct set of cards to keep; for each, the hand value is
averaged over random draws of the replacements; the best set is kept. An
opponent not yet identified is a mixture (e.g. the archetype odds from its
colours).

  python mull_hand.py fit            # fit on selfplay/four/*/*.json -> checkpoints/mull_hand.json
  python mull_hand.py report         # good opening hands per matchup -> analysis/mull_hand.md
"""
import glob
import itertools
import json
import math
import os
import random
import sys
import zlib
from collections import Counter

import numpy as np

import engine4 as E

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "checkpoints", "mull_hand.json")
SIDES = ["ES", "RS", "AE", "AR"]
PAIRS = False      # card-pair features: no gain on held-out games with today's data (game results only)
CURVE = ["inkable", "ink<3", "char1", "char2", "char3", "cheap", "dear", "chars", "actions", "items", "locs"]


def card_list(side):
    return sorted(set(E.DECKS[side]), key=lambda k: (E.DEFS[k].cost, k))


def feature_names(side):
    out = []
    cards = card_list(side)
    for k in cards:
        out += [f"has:{k}", f"more:{k}"]
    out += [f"curve:{c}" for c in CURVE]
    if PAIRS:
        out += [f"pair:{a}+{b}" for a, b in itertools.combinations(cards, 2)]
    return out


def features(side, hand, cards=None):
    """Features of a 7-card hand of deck `side` (keys)."""
    cards = cards or card_list(side)
    c = Counter(hand)
    f = []
    for k in cards:
        n = c.get(k, 0)
        f += [1.0 if n else 0.0, min(max(n - 1, 0), 2) / 2]
    d = [E.DEFS[k] for k in hand]
    ink = sum(1 for x in d if x.inkable)
    chars = [x for x in d if x.type == "char"]
    f += [ink / 7, 1.0 if ink < 3 else 0.0,
          min(sum(1 for x in chars if x.cost == 1), 2) / 2,
          min(sum(1 for x in chars if x.cost == 2), 2) / 2,
          min(sum(1 for x in chars if x.cost == 3), 2) / 2,
          sum(1 for x in d if x.cost <= 2) / 7, sum(1 for x in d if x.cost >= 5) / 7,
          len(chars) / 7, sum(1 for x in d if x.type == "action") / 7,
          sum(1 for x in d if x.type == "item") / 7, sum(1 for x in d if x.type == "loc") / 7]
    # pairs of cards in hand together (a singer and a song, a location and
    # what moves to it, ...)
    if PAIRS:
        has = [1.0 if c.get(k) else 0.0 for k in cards]
        f += [has[i] * has[j] for i, j in itertools.combinations(range(len(cards)), 2)]
    return np.asarray(f, np.float32)


def rest_of_deck(side, hand):
    rest = list(E.DECKS[side])
    for k in hand:
        rest.remove(k)
    return rest


def expected_features(side, kept, hand, n_draw, rng, samples=24, cards=None):
    """Average features of kept + n_draw cards drawn from the deck minus the
    original hand (put-back cards go to the bottom first)."""
    if n_draw == 0:
        return features(side, kept, cards)
    rest = rest_of_deck(side, hand)
    acc = None
    for _ in range(samples):
        f = features(side, kept + rng.sample(rest, n_draw), cards)
        acc = f if acc is None else acc + f
    return acc / samples


# ---------------------------------------------------------------- the model
class HandModel:
    def __init__(self, params):
        self.p = params          # side -> {"names", "w", "v": {opp: [...]}, "b": {"opp|first": x}}
        self.cards = {s: card_list(s) for s in params}

    @staticmethod
    def load(path=PATH):
        return HandModel(json.load(open(path)))

    def save(self, path=PATH):
        json.dump(self.p, open(path, "w"))

    def logit(self, side, opp, first, F):
        """F: (n, d) features. opp: an engine deck of the four or None (shared only)."""
        q = self.p[side]
        w = np.asarray(q["w"], np.float32)
        if opp in q["v"]:
            w = w + np.asarray(q["v"][opp], np.float32)
        b = q["b"].get(f"{opp}|{int(bool(first))}", q["b0"][int(bool(first))])
        return F @ w + b

    def hand_value(self, side, opp_mix, first, hands):
        """P(win) of each hand; opp_mix: {opp deck: weight} (None: shared)."""
        F = np.stack([features(side, h, self.cards[side]) for h in hands])
        out = np.zeros(len(hands))
        for opp, wt in opp_mix.items():
            out += wt / (1 + np.exp(-self.logit(side, opp, first, F)))
        return out / sum(opp_mix.values())

    def mulligan(self, side, hand, opp_mix, first, samples=64, rng=None):
        """(cards to put back, value) and every option's value, best first."""
        rng = rng or random.Random(0)
        rest = rest_of_deck(side, hand)
        opts = keep_options(hand)
        draws = [rng.sample(rest, 7) for _ in range(samples)]   # the same draws for every option
        res = []
        for keep in opts:
            put = list(hand)
            for k in keep:
                put.remove(k)
            hands = [list(keep) + d[:len(put)] for d in draws] if put else [list(keep)]
            v = float(self.hand_value(side, opp_mix, first, hands).mean())
            res.append((v, put))
        res.sort(key=lambda r: -r[0])
        return res


def keep_options(hand):
    """Every distinct multiset of cards to keep."""
    c = Counter(hand)
    keys = sorted(c)
    out = []
    for counts in itertools.product(*[range(c[k] + 1) for k in keys]):
        out.append(tuple(k for k, n in zip(keys, counts) for _ in range(n)))
    return out


def opp_mix_of(opp):
    """An opponent deck (engine side, or a meta list) as a mixture of the
    four decks the model knows: itself, its engine twin, or None (shared
    weights only)."""
    if opp in SIDES:
        return {opp: 1.0}
    try:
        import proxy4
        t = proxy4.twin(opp)
    except Exception:    # noqa: BLE001
        t = None
    return {t: 1.0} if t else {None: 1.0}


# ---------------------------------------------------------------- fitting
# Games with Amber/Ruby before this time were played with Beast - Snowfield Troublemaker as a 3/5
# (the Japanese data's willpower; it is 1, engine4.STAT_FIXES). The opening-hand model learned
# from them that a Beast in hand is worth +15 points and threw back six or seven cards to find
# one, so their records with AR on either side are left out.
AR_CLEAN_FROM = 1797019836          # 2026-12-11 20:10 UTC, the loop's restart with the fix
MIN_RECORDS = 500                   # fewer for a deck: its previous fit stays


def load_records(globs=("selfplay/four/*/*.json",), v3_w=0.5):
    """Mulligan records -> (my deck, opp deck, hand, put back, first, label,
    opening hand or None, validation?). label: the game result, mixed with
    the player's value at the start of its 3rd turn when recorded (v3_w)."""
    recs = []
    for gl in globs:
        for f in sorted(glob.glob(os.path.join(HERE, gl))):
            if f.endswith(".ev.json"):
                continue
            try:
                d = json.load(open(f))
            except Exception:    # noqa: BLE001
                continue
            val = zlib.crc32(os.path.relpath(f, HERE).encode()) % 10 == 0
            old_beast = os.path.getmtime(f) < AR_CLEAN_FROM
            for m in d.get("mulls", []):
                s_me, s_op, hand, put, first, won = m[:6]
                if old_beast and "AR" in (s_me, s_op):
                    continue
                opening = m[7] if len(m) > 7 else None
                v3 = m[8] if len(m) > 8 else None
                if v3 is not None and v3_w > 0:     # less noisy: the player's own value at its 3rd turn
                    won = (1 - v3_w) * float(won) + v3_w * float(v3)
                if s_me in SIDES and s_op in SIDES:
                    recs.append((s_me, s_op, hand, put, bool(first), float(won), opening, val))
    return recs


def fit_side(side, recs, lam_w=5.0, lam_v=50.0, lam_b=1.0, lam_pair=20.0, lam_vpair=500.0, iters=12, rng=None,
             log=print):
    rng = rng or random.Random(0)
    cards = card_list(side)
    rows = [r for r in recs if r[0] == side]
    F, opp, first, y, val = [], [], [], [], []
    for s_me, s_op, hand, put, fst, won, opening, v in rows:
        if opening:
            f = features(side, opening, cards)
        else:
            kept = list(hand)
            for k in put:
                kept.remove(k)
            f = expected_features(side, kept, hand, len(put), rng, cards=cards)
        F.append(f); opp.append(SIDES.index(s_op)); first.append(int(fst)); y.append(won); val.append(v)
    F = np.asarray(F, np.float64); opp = np.asarray(opp); first = np.asarray(first)
    y = np.asarray(y); val = np.asarray(val, bool)
    n, d = F.shape
    # design: [F (shared), F * [opp == o] for each o, one-hot (opp, first)]
    def design(F, opp, first):
        blocks = [F] + [F * (opp == o)[:, None] for o in range(4)]
        B = np.zeros((len(F), 8))
        B[np.arange(len(F)), opp * 2 + first] = 1.0
        return np.hstack(blocks + [B])
    X = design(F, opp, first)
    pair = np.array([nm.startswith("pair:") for nm in feature_names(side)])
    lw = np.where(pair, lam_pair, lam_w)
    lv = np.where(pair, lam_vpair, lam_v)
    lam = np.concatenate([lw] + [lv] * 4 + [np.full(8, lam_b)])
    tr = ~val
    theta = np.zeros(X.shape[1])
    Xt, yt = X[tr], y[tr]
    for _ in range(iters):
        z = Xt @ theta
        p = 1 / (1 + np.exp(-z))
        g = Xt.T @ (p - yt) + lam * theta
        H = (Xt * (p * (1 - p))[:, None]).T @ Xt + np.diag(lam)
        theta -= np.linalg.solve(H, g)

    def ll(Xs, ys, th):
        p = np.clip(1 / (1 + np.exp(-(Xs @ th))), 1e-6, 1 - 1e-6)
        return float(-np.mean(ys * np.log(p) + (1 - ys) * np.log(1 - p)))
    # base rate only (refit the 8 biases alone)
    Xb = X[:, -8:]
    bb = np.zeros(8)
    for _ in range(10):
        p = 1 / (1 + np.exp(-(Xb[tr] @ bb)))
        bb -= np.linalg.solve((Xb[tr] * (p * (1 - p))[:, None]).T @ Xb[tr] + np.eye(8) * lam_b,
                              Xb[tr].T @ (p - y[tr]) + lam_b * bb)
    vstats = {"n_train": int(tr.sum()), "n_val": int(val.sum()),
              "val_logloss": ll(X[val], y[val], theta) if val.any() else None,
              "val_logloss_base": ll(Xb[val], y[val], bb) if val.any() else None,
              "train_logloss": ll(Xt, yt, theta)}
    log(f"{side}: {vstats}")
    w = theta[:d]
    v = {SIDES[o]: theta[d * (1 + o): d * (2 + o)].tolist() for o in range(4)}
    b = {f"{SIDES[o]}|{f}": float(theta[4 * d + d + o * 2 + f]) for o in range(4) for f in (0, 1)}
    b0 = [float(np.mean([b[f"{s}|{f}"] for s in SIDES])) for f in (0, 1)]
    return {"names": feature_names(side), "w": w.tolist(), "v": v, "b": b, "b0": b0, "stats": vstats,
            "lam": [lam_w, lam_v, lam_b, lam_pair, lam_vpair]}


def fit(globs=("selfplay/four/*/*.json",), out=PATH, v3_w=0.5, **kw):
    recs = load_records(globs, v3_w=v3_w)
    print(len(recs), "mulligan records")
    prev = HandModel.load(out).p if os.path.exists(out) else {}
    params = {}
    for s in SIDES:
        n = sum(1 for r in recs if r[0] == s)
        if n < MIN_RECORDS and s in prev:      # too few (AR right after the Beast fix): keep the last fit
            print(f"{s}: {n} mulligan records, keeps the previous fit")
            params[s] = prev[s]
        else:
            params[s] = fit_side(s, recs, **kw)
    HandModel(params).save(out)
    return params


# ---------------------------------------------------------------- report
def report(model=None, out=os.path.join(HERE, "analysis", "mull_hand.md"), n_hands=3000, seed=1):
    """For each matchup: what having a card in the opening hand is worth
    (win rate of hands with it minus hands without, among random hands, by
    the model) and the best and worst of random hands."""
    m = model or HandModel.load()
    rng = random.Random(seed)
    lines = ["# 初手の良さ（マッチアップ別）", "",
             "自己対戦の初手と勝敗から学んだ「この相手にはどういう初手が勝ちやすいか」。",
             "数字はランダムな初手7枚の中で、そのカードが1枚以上ある手とない手の勝率の差（ポイント）。",
             "先攻・後攻の平均。AI同士の対戦から学んだものなので、人の目で見ておかしい所は直す前提。", ""]
    for side in SIDES:
        deck = list(E.DECKS[side])
        hands = [rng.sample(deck, 7) for _ in range(n_hands)]
        lines += [f"## {side}", ""]
        header = "| カード | コスト | " + " | ".join(f"対{o}" for o in SIDES) + " |"
        lines += [header, "|" + "---|" * (2 + len(SIDES))]
        vals = {}
        for o in SIDES:
            v = (m.hand_value(side, {o: 1}, True, hands) + m.hand_value(side, {o: 1}, False, hands)) / 2
            vals[o] = v
        for k in card_list(side):
            has = np.array([k in h for h in hands])
            row = []
            for o in SIDES:
                v = vals[o]
                row.append(f"{100 * (v[has].mean() - v[~has].mean()):+.1f}")
            lines.append(f"| {E.DEFS[k].jp} | {E.DEFS[k].cost} | " + " | ".join(row) + " |")
        lines.append("")
        for o in SIDES:
            v = vals[o]
            order = np.argsort(-v)
            best = "、".join(E.DEFS[k].jp.split("／")[0] for k in sorted(hands[order[0]], key=lambda k: E.DEFS[k].cost))
            worst = "、".join(E.DEFS[k].jp.split("／")[0] for k in sorted(hands[order[-1]], key=lambda k: E.DEFS[k].cost))
            lines.append(f"- 対{o}: 良い初手の例 {100 * v[order[0]]:.0f}%: {best} ／ 悪い初手の例 {100 * v[order[-1]]:.0f}%: {worst}")
        lines.append("")
    open(out, "w").write("\n".join(lines))
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "fit"
    if cmd == "fit":
        fit()
    elif cmd == "report":
        print(report())
