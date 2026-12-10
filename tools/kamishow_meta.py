"""Who the kamishow players actually meet, and how the four decks fare against them.

usage: python3 tools/kamishow_meta.py EXPORT.json [out.md] [prior.json]

Each opponent is put in one of the site's archetypes (data/meta/*.json, same
colours) by the cards it showed during the game. Writes only aggregates:
the archetype mix per colour pair (what an opponent showing those colours
most likely is), and the four decks' win rates by archetype and by first or
second player. prior.json: P(archetype | colours) for the advisor.
"""
import glob, json, os, sys
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools")); sys.path.insert(0, ROOT)
from kamishow_mulligan import COLOURS, MIN_OVERLAP, cid, overlap  # noqa: E402


def archetypes():
    f = sorted(glob.glob(os.path.join(ROOT, "data", "meta", "*.json")))[-1]
    m = json.load(open(f, encoding="utf-8"))
    out = []
    for a in m["archetypes"]["season"]["archetypes"]:
        col = tuple(sorted(c.lower() for c in a["colors"]))
        sig = (a.get("signature") or ["?"])[0].split(" - ")[0]
        name = a.get("site_name") or f"{'/'.join(c[:3].title() for c in col)} {sig}"
        out.append({"name": name, "colors": col,
                    "cards": {c["id"]: c.get("n", 1) for c in a["list"]}, "share": a.get("share"),
                    "site_wr": a.get("win_rate")})
    return out, os.path.basename(f)


def classify(arch, colours, shown):
    cands = [a for a in arch if a["colors"] == colours]
    if not cands:
        return None
    if not shown:
        return "?"
    score = [(sum(1 for i in shown if i in a["cards"]), a["share"] or 0, a["name"]) for a in cands]
    best = max(score)
    return best[2] if best[0] > 0 else "?"


def main(path, out=None, prior_out=None):
    d = json.load(open(path, encoding="utf-8"))
    arch, src = archetypes()
    by_col = defaultdict(Counter)                   # colours -> archetype -> games
    res = defaultdict(lambda: [0, 0])               # (side, archetype, first) -> [wins, games]
    for v in d["details"].values():
        x = v["data"]
        oc = tuple(sorted(c.lower() for c in x.get("opponent_deck_colors") or []))
        shown = {cid(c) for c in x.get("opponent_revealed_cards") or []} - {None}
        a = classify(arch, oc, shown) or "（サイトの分類にない色）"
        by_col[oc][a] += 1
        side = COLOURS.get(tuple(sorted(x.get("own_deck_colors") or [])))
        if side and overlap(side, x) >= MIN_OVERLAP:
            first = x.get("turn") == "first"
            for key in ((side, a, first), (side, a, None), (side, "*", first), (side, "*", None)):
                res[key][0] += x.get("result") == "win"
                res[key][1] += 1
    total = sum(sum(c.values()) for c in by_col.values())
    L = ["# kamishow の13人が当たった相手（相手デッキの割合と、4デッキの相性）", "",
         f"元データ: kamishow の書き出し（{len(d['details'])}戦、13人のランク戦）。相手のデッキは、"
         f"対戦中に見えた札で duels.ink の分類（{src}）に当てはめた。見えた札がない／どれとも重ならないものは「?」。"
         "集計のみで、個人の情報は含まない。", "",
         "## 色ごとの相手デッキ", "", "| 相手の色 | 試合 | 割合 | 中身（試合数） |", "|---|---|---|---|"]
    prior = {}
    for oc, c in sorted(by_col.items(), key=lambda kv: -sum(kv[1].values())):
        n = sum(c.values())
        L.append(f"| {'/'.join(oc)} | {n} | {n / total:.1%} | " + "、".join(f"{a} {k}" for a, k in c.most_common(6)) + " |")
        known = {a: k for a, k in c.items() if a not in ("?", "（サイトの分類にない色）")}
        if known:
            s = sum(known.values())
            prior["/".join(oc)] = {a: round(k / s, 3) for a, k in sorted(known.items(), key=lambda kv: -kv[1])}
    L += ["", "## 4デッキの勝率（デッキリストがエンジンと近い試合。相手デッキ別、先攻／後攻）", ""]
    for side in ("ES", "RS", "AE", "AR"):
        w, n = res[(side, "*", None)]
        if not n:
            continue
        wf, nf = res[(side, "*", True)]
        ws, ns = res[(side, "*", False)]
        L += [f"### {side}（{n}戦、勝率 {w / n:.1%}、先攻 {wf / max(nf, 1):.1%}／後攻 {ws / max(ns, 1):.1%}）", "",
              "| 相手 | 試合 | 勝率 | 先攻 | 後攻 |", "|---|---|---|---|---|"]
        rows = [(k[1], v) for k, v in res.items() if k[0] == side and k[2] is None and k[1] != "*"]
        for a, (w, n) in sorted(rows, key=lambda r: -r[1][1]):
            if n < 5:
                continue
            wf, nf = res[(side, a, True)]
            ws, ns = res[(side, a, False)]
            L.append(f"| {a} | {n} | {w / n:.0%} | {wf}/{nf} | {ws}/{ns} |")
        L.append("")
    text = "\n".join(L) + "\n"
    if out:
        open(out, "w", encoding="utf-8").write(text)
    if prior_out:
        json.dump(prior, open(prior_out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(text)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None, sys.argv[3] if len(sys.argv) > 3 else None)
