"""Human mulligans from a kamishow export, against the AI's mulligan options.

usage: python3 tools/kamishow_mulligan.py EXPORT.json [out.md]      the comparison report
       python3 tools/kamishow_mulligan.py fit EXPORT.json            per-card put-back counts -> checkpoints/human_mull.json
       python3 tools/kamishow_mulligan.py eval EXPORT.json           held-out check of mull_mode hand_human

For the games played with one of the four decks (same colours, and a decklist
sharing at least MIN_OVERLAP of its cards with the engine's), it compares what the human
put back with what the opening-hand model would put back on the same hand:
unlimited ("hand"), limited by the guidelines ("hand_guide") and also keeping
every inkable card costing 2 or less ("hand_strict"). Only aggregates are
written: the export holds other players' data and stays out of the repo.
"""
import json, os, random, re, sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "duels")); sys.path.insert(0, ROOT)
import convert as C  # noqa: E402
import engine4 as E  # noqa: E402
from mull_guide import guide_ok  # noqa: E402
from mull_hand import HandModel, opp_mix_of  # noqa: E402

COLOURS = {("Emerald", "Steel"): "ES", ("Ruby", "Sapphire"): "RS",
           ("Amber", "Emerald"): "AE", ("Amber", "Ruby"): "AR"}
DB = json.load(open(os.path.join(ROOT, "data", "cards_db.json"), encoding="utf-8"))["cards"]
SN = re.compile(r"/set(\d+)/(\d+)_")
SN2 = re.compile(r"/[^/]*?(\d+)/(\d+)_[^/]*$")
DECKN = {s: Counter(E.DECKS[s]) for s in COLOURS.values()}     # the engine's 60-card lists
MIN_OVERLAP = 0.65    # a game counts as one of the four decks when its list shares this much with the engine's


NAMES = {}
for _i, _d in DB.items():
    NAMES.setdefault(_d["n"], _i)
NAME_RE = None


def by_name(name):
    """A card id from its name; a name the first export damaged (a short player name
    replaced inside it by PLAYER) is matched as a pattern against the site's card list."""
    global NAME_RE
    if not name:
        return None
    if name in NAMES:
        return NAMES[name]
    if "PLAYER" in name:
        pat = re.compile("^" + ".{1,12}?".join(re.escape(p) for p in name.split("PLAYER")) + "$")
        hits = {i for n, i in NAMES.items() if pat.match(n)}
        if len(hits) == 1:
            return hits.pop()
    return None


def cid(c):
    if c.get("card_id") and "PLAYER" not in c["card_id"]:
        return c["card_id"]
    m = SN.search(c.get("image_url") or "") or SN2.search(c.get("image_url") or "")
    if m and f"{m.group(1)}-{m.group(2)}" in DB:
        return f"{m.group(1)}-{m.group(2)}"
    return by_name(c.get("card_name"))


def ekey(i):
    try:
        return C.card_key(i, DB[i]["n"]) if i in DB else None
    except Exception:  # noqa: BLE001
        return None


def cheap_ink(i):
    d = DB.get(i) or {}
    return bool(d.get("i")) and (d.get("c") or 99) <= 2


def overlap(side, x):
    c = Counter()
    for e in x.get("own_deck_cards") or []:
        k = ekey(cid(e))
        if k:
            c[k] += e.get("count", 1)
    return sum(min(n, DECKN[side][k]) for k, n in c.items()) / 60


def _rest_of_deck(side, hand):
    rest = list(E.DECKS[side])
    for k in hand:
        if k in rest:
            rest.remove(k)
    return rest


def main(path, out=None):
    import mull_hand
    mull_hand.rest_of_deck = _rest_of_deck
    d = json.load(open(path, encoding="utf-8"))
    hm = HandModel.load(os.path.join(ROOT, "checkpoints", "fourb", "mull_hand_g05.json"))
    rng = random.Random(0)
    S = defaultdict(lambda: defaultdict(float))       # side -> stat -> value
    card_seen, card_back = defaultdict(Counter), defaultdict(Counter)
    ai_back = {m: defaultdict(Counter) for m in ("hand", "hand_guide", "hand_strict")}
    by_n = defaultdict(lambda: [0, 0])                 # (side, n back) -> [wins, games]
    for v in d["details"].values():
        x = v["data"]
        side = COLOURS.get(tuple(sorted(x.get("own_deck_colors") or [])))
        mull = x.get("mulligan") or {}
        init = [cid(c) for c in mull.get("initial_hand") or []]
        back = [cid(c) for c in mull.get("returned") or []]
        if not side or len(init) != 7 or None in init or None in back or overlap(side, x) < MIN_OVERLAP:
            continue
        s = S[side]
        win = x.get("result") == "win"
        first = x.get("turn") == "first"
        s["games"] += 1
        s["wins"] += win
        s["back"] += len(back)
        s["all7"] += len(back) == 7
        s["keep7"] += len(back) == 0
        s["cheap_back"] += any(cheap_ink(i) for i in back)
        by_n[(side, len(back))][0] += win
        by_n[(side, len(back))][1] += 1
        for i in init:
            card_seen[side][i] += 1
        for i in back:
            card_back[side][i] += 1
        # the AI on the same hand, when every card is one of the engine deck's
        keys = [ekey(i) for i in init]
        if None in keys or any(k not in DECKN[side] for k in keys):
            continue
        kback = [ekey(i) for i in back]
        oside = COLOURS.get(tuple(sorted(x.get("opponent_deck_colors") or [])))
        res = hm.mulligan(side, keys, opp_mix_of(oside) if oside else {None: 1.0}, first, samples=128, rng=rng)
        val = {tuple(sorted(p)): q for q, p in res}
        s["cmp"] += 1
        s["human_regret"] += res[0][0] - val.get(tuple(sorted(kback)), res[0][0])
        s["human_ok"] += guide_ok(side, keys, kback)
        s["human_ok_strict"] += guide_ok(side, keys, kback, True)
        for mode in ai_back:
            put = next((p for _, p in res
                        if mode == "hand" or guide_ok(side, keys, p, mode == "hand_strict")), res[0][1])
            s[f"{mode}_same"] += sorted(put) == sorted(kback)
            s[f"{mode}_back"] += len(put)
            s[f"{mode}_cheap"] += any(E.DEFS[k].inkable and E.DEFS[k].cost <= 2 for k in put)
            for k in put:
                ai_back[mode][side][k] += 1
        for k in keys:
            card_seen[side]["k:" + k] += 1
        for k in kback:
            card_back[side]["k:" + k] += 1

    L = ["# 人間のマリガン（kamishow の13人）と AI のマリガンの比較", "",
         f"元データ: kamishow の書き出し（{d.get('exported_at', '')[:10]}、シーズン {len(d.get('season_ids') or [])} つ）。"
         f"4デッキと同じ色で、デッキリストがエンジンの4デッキと {MIN_OVERLAP:.0%} 以上同じ試合だけ。個人の情報は含まない集計のみ。", "",
         "| デッキ | 試合 | 勝率 | 戻した枚数（平均） | 7枚全部戻す | キープ | 2コスト以下のインク可を戻した |",
         "|---|---|---|---|---|---|---|"]
    for side in ("ES", "RS", "AE", "AR"):
        s = S[side]
        g = s["games"] or 1
        L.append(f"| {side} | {int(s['games'])} | {s['wins'] / g:.1%} | {s['back'] / g:.2f} | {s['all7'] / g:.1%} | "
                 f"{s['keep7'] / g:.1%} | {s['cheap_back'] / g:.1%} |")
    L += ["", "## 同じ手札で AI が選ぶもの（手札が全部エンジンのデッキの札のとき）", "",
          "| デッキ | 比べた手札 | 人間が指針どおり | 指針（厳しい版）どおり | AIと同じ（制限なし） | 同じ（指針内） | 同じ（厳しい版） | "
          "戻す枚数 人間 / 制限なし / 指針内 / 厳しい版 | 人間の選択の、AI評価での損 |",
          "|---|---|---|---|---|---|---|---|---|"]
    for side in ("ES", "RS", "AE", "AR"):
        s = S[side]
        n = s["cmp"] or 1
        hb = sum(card_back[side][k] for k in card_back[side] if k.startswith("k:")) / n
        L.append(f"| {side} | {int(s['cmp'])} | {s['human_ok'] / n:.0%} | {s['human_ok_strict'] / n:.0%} | "
                 f"{s['hand_same'] / n:.0%} | {s['hand_guide_same'] / n:.0%} | {s['hand_strict_same'] / n:.0%} | "
                 f"{hb:.2f} / {s['hand_back'] / n:.2f} / {s['hand_guide_back'] / n:.2f} / {s['hand_strict_back'] / n:.2f} | "
                 f"{s['human_regret'] / n:.3f} |")
    L += ["", "## 戻した枚数ごとの人間の勝率", "", "| デッキ | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |", "|---|---|---|---|---|---|---|---|---|"]
    for side in ("ES", "RS", "AE", "AR"):
        cells = []
        for n in range(8):
            w, g = by_n[(side, n)]
            cells.append(f"{w / g:.0%} ({g})" if g else "-")
        L.append(f"| {side} | " + " | ".join(cells) + " |")
    L += ["", "## 札ごとの戻す率（人間 と AI 制限なし / 指針内 / 厳しい版。手札に来た回数 10 回以上）", ""]
    for side in ("ES", "RS", "AE", "AR"):
        L += [f"### {side}", "", "| 札 | コスト | インク | 来た回数 | 人間 | 制限なし | 指針内 | 厳しい版 |", "|---|---|---|---|---|---|---|---|"]
        rows = []
        for k, n in card_seen[side].items():
            if not k.startswith("k:") or n < 10:
                continue
            k = k[2:]
            h = card_back[side]["k:" + k] / n
            a = [ai_back[m][side][k] / n for m in ai_back]
            rows.append((abs(h - a[0]), k, n, h, a))
        for _, k, n, h, a in sorted(rows, key=lambda r: -r[0]):
            dd = E.DEFS[k]
            L.append(f"| {C.jp(k)} | {dd.cost} | {'○' if dd.inkable else '×'} | {n} | {h:.0%} | "
                     + " | ".join(f"{x:.0%}" for x in a) + " |")
        L.append("")
    text = "\n".join(L) + "\n"
    if out:
        open(out, "w", encoding="utf-8").write(text)
    print(text)


def games(path):
    """The four-colour games with a whole mulligan record, cards as engine keys where possible."""
    d = json.load(open(path, encoding="utf-8"))
    out = []
    for gid in sorted(d["details"]):
        x = d["details"][gid]["data"]
        side = COLOURS.get(tuple(sorted(x.get("own_deck_colors") or [])))
        mull = x.get("mulligan") or {}
        init = [cid(c) for c in mull.get("initial_hand") or []]
        back = [cid(c) for c in mull.get("returned") or []]
        if not side or len(init) != 7 or None in init or None in back or overlap(side, x) < MIN_OVERLAP:
            continue
        out.append({"side": side, "oside": COLOURS.get(tuple(sorted(x.get("opponent_deck_colors") or []))),
                    "first": x.get("turn") == "first", "win": x.get("result") == "win",
                    "keys": [ekey(i) for i in init], "kback": [ekey(i) for i in back]})
    return out


def fit_counts(gs):
    p = {}
    for g in gs:
        q = p.setdefault(g["side"], {"all": {}, "first": {}, "second": {}, "games": 0, "nback": [0] * 8})
        q["games"] += 1
        q["nback"][len(g["kback"])] += 1
        back = list(g["kback"])
        for k in g["keys"]:
            if k is None or k not in DECKN[g["side"]]:
                continue
            b = k in back
            if b:
                back.remove(k)
            for part in ("all", "first" if g["first"] else "second"):
                v = q[part].setdefault(k, [0, 0])
                v[0] += 1
                v[1] += b
    return p


def fit(path, out=None):
    import human_mull
    p = fit_counts(games(path))
    json.dump(p, open(out or human_mull.PATH, "w"), indent=0, sort_keys=True)
    print({s: q["games"] for s, q in p.items()}, "->", out or human_mull.PATH)


def evaluate(path, lams=(0, 0.02, 0.05, 0.1, 0.2, 0.5)):
    """Held-out check: rates fitted on half the games, choices compared on the other half."""
    import mull_hand
    from human_mull import HumanPrior
    mull_hand.rest_of_deck = _rest_of_deck
    gs = games(path)
    prior = HumanPrior(fit_counts(gs[0::2]))
    hm = HandModel.load(os.path.join(ROOT, "checkpoints", "fourb", "mull_hand_g05.json"))
    rng = random.Random(0)
    T = defaultdict(lambda: defaultdict(float))
    for g in gs[1::2]:
        side, keys = g["side"], g["keys"]
        if None in keys or any(k not in DECKN[side] for k in keys) or None in g["kback"]:
            continue
        res = hm.mulligan(side, keys, opp_mix_of(g["oside"]) if g["oside"] else {None: 1.0}, g["first"],
                          samples=128, rng=rng)
        best = res[0][0]
        human = sorted(g["kback"])
        t = T[side]
        t["n"] += 1
        choices = {"hand": res[0][1],
                   "hand_guide": next((p for _, p in res if guide_ok(side, keys, p)), res[0][1])}
        for lam in lams:
            sc = [(q + lam * prior.loglik(side, keys, p, g["first"]) / len(keys), q, p) for q, p in res]
            choices[f"human{lam}"] = max(sc, key=lambda r: r[0])[2]
        val = {tuple(sorted(p)): q for q, p in res}
        t["human:regret"] += best - val.get(tuple(human), best)
        t["human:back"] += len(human)
        for name, p in choices.items():
            t[name + ":same"] += sorted(p) == human
            t[name + ":regret"] += best - val[tuple(sorted(p))]
            t[name + ":back"] += len(p)
            # per-card agreement: cards whose keep/put-back decision matches the human's
            hb = list(human)
            pb = list(p)
            agree = 0
            for k in keys:
                a, b = k in hb, k in pb
                if a:
                    hb.remove(k)
                if b:
                    pb.remove(k)
                agree += a == b
            t[name + ":cards"] += agree / len(keys)
    names = ["hand", "hand_guide"] + [f"human{lam}" for lam in lams]
    for side in ("ES", "RS", "AE", "AR"):
        t = T[side]
        n = t["n"]
        if not n:
            continue
        print(f"{side}: {int(n)} held-out hands; human puts back {t['human:back'] / n:.2f}, AI-value loss {t['human:regret'] / n:.3f}")
        for name in names:
            print(f"   {name:12s} same choice {t[name + ':same'] / n:5.1%}  same per card {t[name + ':cards'] / n:5.1%}"
                  f"  puts back {t[name + ':back'] / n:.2f}  AI-value loss {t[name + ':regret'] / n:.3f}")


if __name__ == "__main__":
    if sys.argv[1] == "fit":
        fit(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else None)
    elif sys.argv[1] == "eval":
        evaluate(sys.argv[2])
    else:
        main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)
