"""Snapshot of the duels.ink ranked meta (Core JA BO1 by default) for
preparing the AI for human opponents.

  python tools/meta_snapshot.py [--queue core-ja-bo1] [--weeks 3]

Reads the public stats behind https://duels.ink/stats/<queue> (the same
JSON the page draws) and the site's card list, and writes
data/meta/<queue>_<date>.json:
  * color_pairs: play rate and win rate, whole season and the last weeks;
  * archetypes (the site's deck clusters, last weeks and whole season):
    share of deck-games, win rate, number of decks, the cluster's median
    list (card, cost, type, copies) and how much of it the engine knows;
  * cards: the most used cards (copies in decks), with inclusion, copies,
    win rate, keywords, a rough role, and whether the engine has the card;
  * coverage: how many cards cover 50/80/90/95% of the copies played.
The site's raw answers and the card texts are cached in selfplay/meta_cache
(not committed).
"""
import argparse
import datetime
import json
import os
import re
import sys
import urllib.request
from collections import Counter

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from engine4 import DEFS, KEYS  # noqa: E402

SITE = "https://duels.ink"
CACHE = os.path.join(HERE, "selfplay", "meta_cache")
UA = {"User-Agent": "lorcana-ai-meta-snapshot"}

ROLES = [
    ("ramp", r"into (your|their player's) inkwell|ink drop|pay \d+ \[INKCOST\] less|costs? \d+ less"),
    ("removal", r"banish chosen|banish all|deal \d+ damage|damage to each opposing|into their player's inkwell|"
                r"return chosen (opposing )?character.*to (their|his|her) player's hand"),
    ("draw", r"draw|look at the top|from your discard to your hand|put it into your hand"),
    ("lore", r"gain \d+ lore|loses? \d+ lore|\+\d+ \[LORE\]"),
    ("disrupt", r"chooses? and discards?|discards? (their|your) hands?|can't (quest|challenge|ready|play)|"
                r"exert chosen opposing|exert all opposing|lose (Rush|Evasive)"),
]


def get(url, name):
    os.makedirs(CACHE, exist_ok=True)
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
            data = r.read()
        with open(path, "wb") as f:
            f.write(data)
    with open(path, "rb") as f:
        return f.read().decode("utf-8")


def card_db(stamp):
    """id -> card (English names, cost, type, colors, keywords, rules text)
    from the site's card bundle."""
    page = get(f"{SITE}/stats", f"page_{stamp}.html")
    asset = re.search(r'/assets/cards-data-[A-Za-z0-9_-]+\.js', page)
    if not asset:
        raise SystemExit("card bundle not found on the stats page")
    s = get(SITE + asset.group(0), os.path.basename(asset.group(0)))
    i = s.index('JSON.parse(`[{"id":"') + len("JSON.parse(`")
    j = i
    while s[j] != "`":
        j += 2 if s[j] == "\\" else 1
    txt = re.sub(r"\\(.)", lambda m: m.group(1) if m.group(1) in "\\`$" else "\\" + m.group(1), s[i:j])
    db = {}
    for c in json.loads(txt):
        db.setdefault(c["id"], c)
    return db


def write_cards_db(db, stamp, path=None):
    """data/cards_db.json: every card of the site's list, compact (name,
    type, cost, inkable, S/W/L, move cost, keyword abilities, subtypes,
    formats, English rules text). proxy4.py builds stand-in cards from it."""
    out = {}
    for cid, d in sorted(db.items()):
        kws = [[a.get("ability"), a.get("value")] + ([a["shiftCostType"]] if a.get("shiftCostType") else [])
               for a in d.get("abilities") or [] if a.get("ability")]
        out[cid] = {"n": d.get("fullName"), "t": d.get("type"), "c": d.get("cost"), "i": bool(d.get("inkable")),
                    "s": d.get("strength"), "w": d.get("willpower"), "l": d.get("lore"), "m": d.get("moveCost"),
                    "k": kws, "st": d.get("subtypes") or [], "lg": d.get("legality") or [],
                    "x": d.get("rulesText") or ""}
    path = path or os.path.join(HERE, "data", "cards_db.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"source": SITE, "fetched": stamp, "cards": out}, f, ensure_ascii=False, separators=(",", ":"))
    return path


def engine_ids():
    """Engine card key -> duels.ink card id (the card's file name starts
    with the collector number and the set: 196_DLCS12_... -> 12-196)."""
    out = {}
    for name, k in KEYS.items():
        m = re.match(r"(\d+)_DLCS(\d+)_", name)
        out[k] = f"{int(m.group(2))}-{int(m.group(1))}"
    return out


def roles(d):
    sp = " ".join(a.get("effect", "") for a in (d.get("specialAbilities") or []))
    r = [n for n, rx in ROLES if re.search(rx, sp, re.I)]
    kws = [a.get("ability") for a in (d.get("abilities") or [])]
    song = "Song" in (d.get("subtypes") or [])
    if song:
        r.append("song")
    if any(k in ("Singer", "Sing Together") for k in kws) and not song:
        r.append("singer")
    if any(k in ("Ward", "Bodyguard", "Resist") for k in kws):
        r.append("protect")
    if "Shift" in kws:
        r.append("shift")
    if not d.get("specialAbilities") and d["type"] in ("character", "location") and not song:
        r.append("keywords_only")
    return r or ["other"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--queue", default="core-ja-bo1")
    ap.add_argument("--weeks", type=int, default=3)
    ap.add_argument("--top-cards", type=int, default=400)
    args = ap.parse_args()
    stamp = datetime.date.today().isoformat()
    q = args.queue
    season = json.loads(get(f"{SITE}/api/stats/meta?queue={q}&period=all_time&era=current", f"meta_{q}_{stamp}.json"))
    wk = [w["startDate"] for w in season["meta"]["availableWeeks"]][-args.weeks:]
    recent = json.loads(get(f"{SITE}/api/stats/meta?queue={q}&period=weeks:{','.join(wk)}&era=current",
                            f"meta_{q}_{stamp}_last{args.weeks}w.json"))
    cstats = json.loads(get(f"{SITE}/api/stats/cards?queue={q}&era=current", f"cards_{q}_{stamp}.json"))
    db = card_db(stamp)
    write_cards_db(db, stamp)
    eng = engine_ids()
    ours = {db[i]["fullName"]: k for k, i in eng.items() if i in db}

    def card(cid):
        d = db.get(cid, {})
        k = ours.get(d.get("fullName"))
        out = {"id": cid, "name": d.get("fullName", cid), "type": d.get("type"), "cost": d.get("cost"),
               "colors": d.get("colors"), "engine": k is not None}
        if k:
            out["engine_key"], out["jp"] = k, DEFS[k].jp
        return out

    def archetypes(meta):
        ps = meta["profiles"]
        tot = sum(p["gamesPlayed"] for p in ps)
        out = []
        for p in sorted(ps, key=lambda p: -p["gamesPlayed"]):
            lst = []
            for cid, n in p["centroidCounts"].items():
                lst.append(dict(card(cid), n=n))
            lst.sort(key=lambda c: (c["cost"] if c["cost"] is not None else 99, -c["n"]))
            n_all = sum(c["n"] for c in lst)
            out.append({"id": p["id"], "colors": p["colors"], "site_name": p.get("archetypeName"),
                        "decks": p["sampleCount"], "games": p["gamesPlayed"], "share": round(p["gamesPlayed"] / tot, 4),
                        "win_rate": p["winRate"], "engine_cover": round(sum(c["n"] for c in lst if c["engine"]) / n_all, 3),
                        "signature": [card(c)["name"] for c in p.get("signatureCards") or []], "list": lst})
        return {"deck_games_in_clusters": tot, "deck_games_total": 2 * meta["activity"]["totalGames"], "archetypes": out}

    def pairs(meta):
        return {"/".join(p["colors"]): {"play_rate": p["playRate"], "win_rate": p["winRate"], "games": p["games"],
                                        "first_player_win_rate": p.get("firstPlayerWinRate")}
                for p in meta["colorPairs"] if len(p["colors"]) == 2}

    cs = cstats["cards"]
    for c in cs:
        c["copies"] = c["decks"] * c["avgCopies"]
    cs.sort(key=lambda c: -c["copies"])
    W = sum(c["copies"] for c in cs)
    cover, cum = {}, 0.0
    for i, c in enumerate(cs):
        cum += c["copies"]
        for t in (0.5, 0.8, 0.9, 0.95):
            if cum / W >= t and str(t) not in cover:
                cover[str(t)] = i + 1
    top = []
    for c in cs[:args.top_cards]:
        d = db.get(c["cardId"], {})
        top.append(dict(card(c["cardId"]), inclusion_pct=c["inclusionPct"], avg_copies=c["avgCopies"],
                        copies_share=round(c["copies"] / W, 5), win_rate=c["winRate"], lift=c["lift"],
                        keywords=[a.get("ability") for a in (d.get("abilities") or [])],
                        roles=roles(d) if d else []))
    engine_share = sum(c["copies"] for c in cs if db.get(c["cardId"], {}).get("fullName") in ours) / W
    snap = {
        "source": f"{SITE}/stats/{q}", "fetched": stamp, "era": cstats["meta"].get("era"),
        "season": {"games": season["activity"]["totalGames"], "first_player_win_rate": season["activity"]["playDrawStats"]},
        "recent": {"weeks": wk, "games": recent["activity"]["totalGames"],
                   "first_player_win_rate": recent["activity"]["playDrawStats"]},
        "color_pairs": {"season": pairs(season), "recent": pairs(recent)},
        "archetypes": {"recent": archetypes(recent), "season": archetypes(season)},
        "coverage": {"cards_to_cover_copies": cover, "engine_cards_share_of_copies": round(engine_share, 4),
                     "cards_listed": len(cs), "cards_below_site_threshold": cstats["meta"].get("suppressedCards")},
        "cards": top,
        "engine_ids": eng,
    }
    out = os.path.join(HERE, "data", "meta", f"{q}_{stamp}.json")
    with open(out, "w") as f:
        json.dump(snap, f, ensure_ascii=False, indent=1)
    rc = Counter()
    for c in top:
        if not c["engine"]:
            for r in c["roles"]:
                rc[r] += c["copies_share"]
    print(f"wrote {out}: {len(snap['archetypes']['recent']['archetypes'])} recent archetypes, "
          f"engine cards = {engine_share:.1%} of copies, cover {cover}")
    print("roles of the missing cards in the top list (share of all copies):",
          {k: round(v, 3) for k, v in rc.most_common()})


if __name__ == "__main__":
    main()
