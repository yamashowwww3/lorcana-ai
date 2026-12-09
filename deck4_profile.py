"""How the four-deck AI plays each deck: strengths, weaknesses, typical turns.

Plays logged games between two copies of the current best agent in the six
non-mirror pairings (and, optionally, the best against the ES/RS champion in
ES vs RS), recording where every point of lore came from. Then profiles each
deck the way the ES/RS report did: where its lore comes from, when it wins,
how safe a lead is, which cards swing the result, its usual first turns,
what it inks, and what it keeps in a mulligan.

  python3 deck4_profile.py play --games 400 --workers 4 --tag p1 [--champ 400]
  python3 deck4_profile.py analyze --tag p1     # analysis/deck4_profile_p1.json and .md

Round R is each player's R-th turn.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import gzip
import json
import math
import os
import random
import sys
import time
from collections import Counter, defaultdict
from multiprocessing import Pool

from engine4 import DECKS, DEFS, Game
from play4 import make_agent

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "selfplay", "profile")
PAIRS = ["ES-RS", "ES-AE", "ES-AR", "RS-AE", "RS-AR", "AE-AR"]
CHAMP = "checkpoints/league1/best_g02.npz"
# lore gained by an effect, credited to the card whose effect it is
SRC_CARD = {"finish_line": "speedway_finish", "carls_house": "carls_house", "taffyta": "taffyta_sour",
            "elinor": "elinor"}


def jp(k):
    return DEFS[k].jp if k in DEFS else k


class LoreGame(Game):
    """Logs every lore gain with the card it came from."""

    def gain_lore(self, pi, n, src=""):
        if n > 0 and self.winner is None and self.log_on:
            fr = sys._getframe(1).f_locals
            obj = fr.get("l") if src == "location" else fr.get("c")
            key = getattr(obj, "key", None) if src in ("quest", "dime", "location", "taffyta") else None
            self.events.append((self.turn, self.active, "lore", pi, src, n, key or src))
        super().gain_lore(pi, n, src)


def play_logged(agents, decks, seed, first, max_steps=4000):
    g = LoreGame(seed=seed, first=first, log=True, decks=decks)
    for _ in range(2):
        pi = g.decider()
        g.do_mulligan(agents[pi].mulligan(g))
    snaps, n = [], 0
    while g.winner is None and n < max_steps:
        pi = g.decider()
        t = g.turn
        g.step(agents[pi].act(g))
        if g.turn != t or g.winner is not None:
            snaps.append([t] + [x for p in g.P for x in (p.lore, len(p.chars), len(p.locs), len(p.items),
                                                       p.ink, len(p.hand))])
        n += 1
    return g, snaps


def run_job(job):
    out = job["out"]
    if os.path.exists(out):
        return job["a"], job["b"], 0
    rng = random.Random(job["seed"])
    games = []
    for i in range(job["n"]):
        a_seat = i % 2
        first = (i // 2) % 2
        sa, sb = job["spec_a"], job["spec_b"]
        specs = (sa, sb) if a_seat == 0 else (sb, sa)
        agents = [make_agent(specs[0], rng), make_agent(specs[1], rng)]
        decks = (job["a"], job["b"]) if a_seat == 0 else (job["b"], job["a"])
        g, snaps = play_logged(agents, decks, rng.random(), first)
        if g.winner is None:
            continue
        games.append({"decks": list(decks), "who": [specs[0].get("who", "best"), specs[1].get("who", "best")],
                      "first": g.first, "winner": g.winner, "reason": g.win_reason, "turn": g.turn,
                      "lore": [p.lore for p in g.P], "events": g.events, "snaps": snaps})
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with gzip.open(out + ".tmp", "wt") as f:
        json.dump({"a": job["a"], "b": job["b"], "games": games}, f)
    os.replace(out + ".tmp", out)
    return job["a"], job["b"], len(games)


def best_model():
    st = json.load(open(os.path.join(HERE, "selfplay", "four", "state.json")))
    return st["best"]


def cmd_play(a):
    best = {"path": a.model or best_model(), "who": "best"}
    jobs = []
    for pair in a.pairs.split(","):
        x, y = pair.split("-")
        for k in range(math.ceil(a.games / a.chunk)):
            jobs.append({"a": x, "b": y, "n": a.chunk, "spec_a": best, "spec_b": best,
                         "seed": 51000 + 1000 * k + sum(map(ord, pair)),
                         "out": os.path.join(OUT, a.tag, f"{x}-{y}_{k:03d}.json.gz")})
    if a.champ:
        champ = {"path": CHAMP, "kind": "v2", "who": "champion"}
        for k in range(math.ceil(a.champ / a.chunk)):
            # the best plays ES in even chunks, RS in odd ones; seats and first player alternate inside a chunk
            x, y = ("ES", "RS")
            sa, sb = (best, champ) if k % 2 == 0 else (champ, best)
            jobs.append({"a": x, "b": y, "n": a.chunk, "spec_a": sa, "spec_b": sb, "seed": 61000 + 1000 * k,
                         "out": os.path.join(OUT, a.tag, f"champ_{k:03d}.json.gz")})
    jobs.sort(key=lambda j: j["out"].rsplit("_", 1)[1])
    t0, done = time.time(), defaultdict(int)
    print(f"{len(jobs)} chunks, model {best['path']}", flush=True)
    with Pool(a.workers) as pool:
        for x, y, n in pool.imap_unordered(run_job, jobs):
            done[f"{x}-{y}"] += n
            print(f"{time.strftime('%H:%M:%S')} {dict(done)} ({time.time() - t0:.0f}s)", flush=True)


# ------------------------------------------------------------------ per-game digest
rnd = lambda t: (t + 1) // 2


def digest(gm):
    """Per-seat facts of one game."""
    seats = []
    for s in (0, 1):
        seats.append({"deck": gm["decks"][s], "opp": gm["decks"][1 - s], "who": gm["who"][s],
                      "first": gm["first"] == s, "win": gm["winner"] == s,
                      "lore_by": Counter(), "src_by": Counter(), "plays": defaultdict(list), "first_play": {},
                      "inked": Counter(), "opening": None, "put_back": None, "kills": 0, "lost": 0,
                      "killed": Counter(), "lost_keys": Counter(), "challenges": 0, "kills_by_r": Counter(),
                      "songs": 0})
    for e in gm["events"]:
        t, act, kind = e[0], e[1], e[2]
        r = rnd(t)
        if kind == "lore":
            pi, src, n, key = e[3], e[4], e[5], e[6]
            key = SRC_CARD.get(key, key)
            seats[pi]["lore_by"][key] += n
            seats[pi]["src_by"][src] += n
        elif kind == "mulligan":            # (pi, put back, the seven cards dealt)
            seats[e[3]]["put_back"] = list(e[4])
            seats[e[3]]["opening"] = list(e[5])
        elif kind == "play" and t > 0:
            k = e[3]
            seats[act]["plays"][r].append(k)
            seats[act]["first_play"].setdefault(k, r)
            if len(e) > 4 and e[4] == "sing":
                seats[act]["songs"] += 1
        elif kind == "ink" and t > 0:
            seats[act]["inked"][e[3]] += 1
        elif kind == "challenge":
            seats[act]["challenges"] += 1
        elif kind == "banish" and t > 0:
            k, owner = e[3], e[4]
            if DEFS[k].type != "char":
                if owner != act:
                    seats[act]["killed"][k] += 1
                    seats[owner]["lost_keys"][k] += 1
                continue
            if owner != act:
                seats[act]["kills"] += 1
                seats[act]["kills_by_r"][r] += 1
                seats[act]["killed"][k] += 1
            seats[owner]["lost"] += 1
            seats[owner]["lost_keys"][k] += 1
    by_t = {s[0]: s for s in gm["snaps"]}
    for s in (0, 1):
        d = seats[s]
        d["rounds"] = rnd(gm["turn"])
        d["lore"] = gm["lore"][s]
        d["opp_lore"] = gm["lore"][1 - s]
        for R in (4, 6, 8):
            sn = by_t.get(2 * R)
            if sn is not None:
                d[f"lead{R}"] = sn[1 + 6 * s] - sn[1 + 6 * (1 - s)]
                d[f"chars{R}"] = sn[2 + 6 * s]
                d[f"opp_chars{R}"] = sn[2 + 6 * (1 - s)]
                d[f"ink{R}"] = sn[5 + 6 * s]
    return seats


# ------------------------------------------------------------------ statistics
def rate(rows):
    return round(sum(r["win"] for r in rows) / len(rows), 3) if rows else None


def bucket_rate(rows, key, edges, labels):
    out = []
    for lo_hi, lab in zip(edges, labels):
        lo, hi = lo_hi
        sel = [r for r in rows if key(r) is not None and lo <= key(r) <= hi]
        out.append({"label": lab, "n": len(sel), "share": round(len(sel) / len(rows), 3) if rows else 0,
                    "rate": rate(sel)})
    return out


def profile(rows, deck):
    n = len(rows)
    prof = {"deck": deck, "games": n, "rate": rate(rows)}
    prof["by_opp"] = {o: {"n": len(rr), "rate": rate(rr),
                          "first": rate([r for r in rr if r["first"]]), "second": rate([r for r in rr if not r["first"]])}
                      for o in sorted({r["opp"] for r in rows}) for rr in [[r for r in rows if r["opp"] == o]]}
    prof["first"] = rate([r for r in rows if r["first"]])
    prof["second"] = rate([r for r in rows if not r["first"]])
    # lore
    tot = Counter()
    src = Counter()
    for r in rows:
        tot.update(r["lore_by"])
        src.update(r["src_by"])
    all_lore = sum(tot.values())
    prof["lore_per_game"] = round(all_lore / n, 2)
    prof["lore_src"] = {k: round(v / all_lore, 3) for k, v in src.most_common()}
    prof["lore_cards"] = [{"key": k, "name": jp(k), "per_game": round(v / n, 2), "share": round(v / all_lore, 3)}
                          for k, v in tot.most_common(10)]
    # lore by opponent (where it shifts)
    prof["lore_cards_by_opp"] = {}
    for o in prof["by_opp"]:
        rr = [r for r in rows if r["opp"] == o]
        c = Counter()
        for r in rr:
            c.update(r["lore_by"])
        s = sum(c.values())
        prof["lore_cards_by_opp"][o] = [{"key": k, "name": jp(k), "per_game": round(v / len(rr), 2),
                                         "share": round(v / s, 3)} for k, v in c.most_common(5)]
    # timing
    wins = [r for r in rows if r["win"]]
    loss = [r for r in rows if not r["win"]]
    prof["win_round"] = round(sum(r["rounds"] for r in wins) / max(1, len(wins)), 1)
    prof["loss_round"] = round(sum(r["rounds"] for r in loss) / max(1, len(loss)), 1)
    prof["by_length"] = bucket_rate(rows, lambda r: r["rounds"], [(0, 9), (10, 12), (13, 99)],
                                    ["9ラウンド以内", "10〜12ラウンド", "13ラウンド以降"])
    prof["by_lead6"] = bucket_rate(rows, lambda r: r.get("lead6"), [(-99, -5), (-4, -1), (0, 0), (1, 4), (5, 8),
                                                                    (9, 99)],
                                   ["5点以上遅れ", "1〜4点遅れ", "同点", "1〜4点リード", "5〜8点リード", "9点以上リード"])
    prof["by_opp_chars7"] = None
    # board
    prof["kills_per_game"] = round(sum(r["kills"] for r in rows) / n, 2)
    prof["lost_per_game"] = round(sum(r["lost"] for r in rows) / n, 2)
    prof["challenges_per_game"] = round(sum(r["challenges"] for r in rows) / n, 2)
    prof["songs_per_game"] = round(sum(r["songs"] for r in rows) / n, 2)
    prof["kills_by5"] = bucket_rate(rows, lambda r: sum(v for k, v in r["kills_by_r"].items() if int(k) <= 5),
                                    [(0, 0), (1, 1), (2, 2), (3, 99)], ["0体", "1体", "2体", "3体以上"])
    prof["opp_chars6"] = bucket_rate(rows, lambda r: r.get("opp_chars6"), [(0, 1), (2, 2), (3, 99)],
                                     ["0〜1体", "2体", "3体以上"])
    prof["own_chars6"] = bucket_rate(rows, lambda r: r.get("chars6"), [(0, 1), (2, 2), (3, 99)],
                                     ["0〜1体", "2体", "3体以上"])
    prof["ink_short4"] = bucket_rate(rows, lambda r: r.get("ink4"), [(0, 3), (4, 99)], ["4ターン目までに3以下", "4以上"])
    killed, lost = Counter(), Counter()
    for r in rows:
        killed.update(r["killed"])
        lost.update(r["lost_keys"])
    prof["kills_most"] = [{"name": jp(k), "per_game": round(v / n, 2)} for k, v in killed.most_common(6)]
    prof["lost_most"] = [{"name": jp(k), "per_game": round(v / n, 2)} for k, v in lost.most_common(6)]
    # card impact: played by round 6 or not
    p0 = prof["rate"]
    imp = []
    for k in sorted(set(DECKS[deck])):
        yes = [r for r in rows if r["first_play"].get(k, 99) <= 6 and r["rounds"] >= 6]
        no = [r for r in rows if r["first_play"].get(k, 99) > 6 and r["rounds"] >= 6]
        if len(yes) < 0.08 * n or len(no) < 0.08 * n:
            continue
        ry, rn = rate(yes), rate(no)
        first_r = [r["first_play"][k] for r in yes]
        imp.append({"key": k, "name": jp(k), "cost": DEFS[k].cost, "played": round(len(yes) / (len(yes) + len(no)), 3),
                    "rate_yes": ry, "rate_no": rn, "diff": round(ry - rn, 3),
                    "avg_round": round(sum(first_r) / len(first_r), 1)})
    prof["card_impact"] = sorted(imp, key=lambda x: -x["diff"])
    # usual turns
    turns = {}
    for R in (1, 2, 3, 4, 5):
        c = defaultdict(list)
        for r in rows:
            if r["rounds"] < R:
                continue
            ks = r["plays"].get(R, r["plays"].get(str(R), []))
            lab = "＋".join(jp(k) for k in sorted(ks, key=lambda k: (-DEFS[k].cost, k))) or "何も出さない"
            c[lab].append(r)
        tot_r = sum(len(v) for v in c.values())
        turns[R] = [{"play": lab, "share": round(len(v) / tot_r, 3), "rate": rate(v), "n": len(v)}
                    for lab, v in sorted(c.items(), key=lambda kv: -len(kv[1]))[:5]]
    prof["turns"] = turns
    inked = Counter()
    for r in rows:
        inked.update(r["inked"])
    tink = sum(inked.values())
    prof["inked"] = [{"name": jp(k), "share": round(v / tink, 3)} for k, v in inked.most_common(6)]
    # mulligan
    seen, kept = Counter(), Counter()
    nback = []
    for r in rows:
        if r["opening"] is None or r["put_back"] is None:
            continue
        back = Counter(r["put_back"])
        nback.append(len(r["put_back"]))
        for k, c in Counter(r["opening"]).items():
            seen[k] += c
            kept[k] += c - min(c, back.get(k, 0))
    prof["mull_back"] = round(sum(nback) / max(1, len(nback)), 2)
    prof["keep"] = sorted([{"name": jp(k), "cost": DEFS[k].cost, "keep": round(kept[k] / seen[k], 2), "seen": seen[k]}
                           for k in seen if seen[k] >= 30], key=lambda x: -x["keep"])
    return prof


def compare_champ(rows_best, rows_champ, deck):
    """Same deck, same opponent deck: the best's habits vs the champion's."""
    def habits(rows):
        n = len(rows)
        h = {"n": n, "rate": rate(rows), "mull_back": round(sum(len(r["put_back"] or []) for r in rows) / n, 2),
             "lore_per_game": round(sum(sum(r["lore_by"].values()) for r in rows) / n, 1),
             "kills": round(sum(r["kills"] for r in rows) / n, 2), "lost": round(sum(r["lost"] for r in rows) / n, 2),
             "challenges": round(sum(r["challenges"] for r in rows) / n, 2),
             "win_round": round(sum(r["rounds"] for r in rows if r["win"]) / max(1, sum(r["win"] for r in rows)), 1)}
        cards = {}
        for k in sorted(set(DECKS[deck])):
            pl = [r["first_play"][k] for r in rows if k in r["first_play"]]
            lore = sum(r["lore_by"].get(k, 0) for r in rows) / n
            if len(pl) >= 0.1 * n or lore >= 0.3:
                cards[jp(k)] = {"played": round(len(pl) / n, 2), "by4": round(sum(x <= 4 for x in pl) / n, 2),
                                "avg_round": round(sum(pl) / len(pl), 1) if pl else None,
                                "lore": round(lore, 2)}
        h["cards"] = cards
        h["turns"] = {}
        for R in (1, 2, 3, 4):
            c = Counter()
            m = 0
            for r in rows:
                if r["rounds"] >= R:
                    m += 1
                    ks = r["plays"].get(R, [])
                    c["＋".join(jp(k) for k in sorted(ks, key=lambda k: (-DEFS[k].cost, k))) or "何も出さない"] += 1
            h["turns"][R] = [{"play": k, "share": round(v / m, 2)} for k, v in c.most_common(4)]
        seen, kept = Counter(), Counter()
        for r in rows:
            if r["opening"] is None:
                continue
            back = Counter(r["put_back"] or [])
            for k, c in Counter(r["opening"]).items():
                seen[k] += c
                kept[k] += c - min(c, back.get(k, 0))
        h["keep"] = {jp(k): round(kept[k] / seen[k], 2) for k in seen if seen[k] >= 20}
        return h
    return {"deck": deck, "best": habits(rows_best), "champion": habits(rows_champ)}


def cmd_analyze(a):
    self_rows, champ_rows = defaultdict(list), []
    for fn in sorted(glob.glob(os.path.join(OUT, a.tag, "*.json.gz"))):
        d = json.load(gzip.open(fn, "rt"))
        for gm in d["games"]:
            seats = digest(gm)
            if "champion" in gm["who"]:
                champ_rows.extend(seats)
            else:
                for s in seats:
                    self_rows[s["deck"]].append(s)
    res = {"profiles": {dk: profile(rows, dk) for dk, rows in sorted(self_rows.items())}}
    if champ_rows:
        res["champion"] = {}
        for dk in ("ES", "RS"):
            rb = [r for r in champ_rows if r["deck"] == dk and r["who"] == "best"]
            rc = [r for r in champ_rows if r["deck"] == dk and r["who"] == "champion"]
            if rb and rc:
                res["champion"][dk] = compare_champ(rb, rc, dk)
        # the same deck in gen-5 self-play against the same opponent deck, for reference
        for dk, od in (("ES", "RS"), ("RS", "ES")):
            rows = [r for r in self_rows.get(dk, []) if r["opp"] == od]
            if rows and dk in res["champion"]:
                res["champion"][dk]["self"] = compare_champ(rows, rows, dk)["best"]
    os.makedirs(os.path.join(HERE, "analysis"), exist_ok=True)
    json.dump(res, open(os.path.join(HERE, "analysis", f"deck4_profile_{a.tag}.json"), "w"), ensure_ascii=False,
              indent=1)
    md = [f"# デッキ別プロファイル（{a.tag}）", ""]
    for dk, p in res["profiles"].items():
        md += [f"## {dk}：{p['games']}戦、勝率 {p['rate']:.1%}（先攻 {p['first']:.1%}、後攻 {p['second']:.1%}）", ""]
        md.append("相手別: " + "、".join(f"{o} {v['rate']:.1%}（{v['n']}）" for o, v in p["by_opp"].items()))
        md.append(f"ロア/試合 {p['lore_per_game']}、出どころ {p['lore_src']}")
        md.append("ロア上位: " + "、".join(f"{c['name']} {c['per_game']}（{c['share']:.0%}）" for c in p["lore_cards"]))
        for o, cs in p["lore_cards_by_opp"].items():
            md.append(f"  対{o}: " + "、".join(f"{c['name']} {c['per_game']}" for c in cs))
        md.append(f"勝ち {p['win_round']}R、負け {p['loss_round']}R; 長さ別 " +
                  "、".join(f"{b['label']} {b['rate']}（{b['share']:.0%}）" for b in p["by_length"]))
        md.append("6R終了時の差: " + "、".join(f"{b['label']} {b['rate']}（{b['share']:.0%}）" for b in p["by_lead6"]))
        md.append(f"退場させた {p['kills_per_game']}、退場した {p['lost_per_game']}、チャレンジ {p['challenges_per_game']}、"
                  f"歌 {p['songs_per_game']}")
        md.append("5Rまでに退場させた数: " + "、".join(f"{b['label']} {b['rate']}（{b['share']:.0%}）" for b in p["kills_by5"]))
        md.append("6R終了時の相手キャラ: " + "、".join(f"{b['label']} {b['rate']}（{b['share']:.0%}）" for b in p["opp_chars6"]))
        md.append("6R終了時の自キャラ: " + "、".join(f"{b['label']} {b['rate']}（{b['share']:.0%}）" for b in p["own_chars6"]))
        md.append("インク4R: " + "、".join(f"{b['label']} {b['rate']}（{b['share']:.0%}）" for b in p["ink_short4"]))
        md.append("よく退場させる: " + "、".join(f"{c['name']} {c['per_game']}" for c in p["kills_most"]))
        md.append("よく退場させられる: " + "、".join(f"{c['name']} {c['per_game']}" for c in p["lost_most"]))
        md += ["", "カード（6Rまでに出したか）:"]
        for c in p["card_impact"]:
            md.append(f"- {c['name']}（{c['cost']}）: 出した {c['played']:.0%}、{c['rate_yes']:.1%} vs {c['rate_no']:.1%}"
                      f"（{c['diff']:+.1%}）、平均{c['avg_round']}R")
        md += ["", "ターン運び:"]
        for R, lst in p["turns"].items():
            md.append(f"- {R}: " + " / ".join(f"{x['play']} {x['share']:.0%}（{x['rate']:.1%}）" for x in lst))
        md.append("インク: " + "、".join(f"{c['name']} {c['share']:.0%}" for c in p["inked"]))
        md.append(f"マリガン平均 {p['mull_back']}枚戻す; 残す率: " +
                  "、".join(f"{c['name']} {c['keep']:.0%}" for c in p["keep"]))
        md.append("")
    if "champion" in res:
        md += ["## ES/RS専用の旧最強AIとの比較", ""]
        for dk, c in res["champion"].items():
            for who in ("best", "champion", "self"):
                if who not in c:
                    continue
                h = c[who]
                md.append(f"### {dk} を {who}（{h['n']}戦、勝率 {h['rate']}）")
                md.append(f"マリガン {h['mull_back']}、ロア {h['lore_per_game']}、退場させた {h['kills']}、退場した {h['lost']}、"
                          f"チャレンジ {h['challenges']}、勝ちR {h['win_round']}")
                md.append("カード: " + "、".join(f"{k} 出{v['played']:.0%}/4R{v['by4']:.0%}/平均{v['avg_round']}R/ロア{v['lore']}"
                                                for k, v in h["cards"].items()))
                for R, lst in h["turns"].items():
                    md.append(f"- {R}: " + " / ".join(f"{x['play']} {x['share']:.0%}" for x in lst))
                md.append("残す率: " + "、".join(f"{k} {v:.0%}" for k, v in sorted(h["keep"].items(), key=lambda kv: -kv[1])))
                md.append("")
    open(os.path.join(HERE, "analysis", f"deck4_profile_{a.tag}.md"), "w").write("\n".join(md))
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("play")
    p.add_argument("--games", type=int, default=400)
    p.add_argument("--pairs", default=",".join(PAIRS))
    p.add_argument("--champ", type=int, default=0, help="games of the best against the ES/RS champion (ES vs RS)")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--chunk", type=int, default=10)
    p.add_argument("--model", default=None)
    p.add_argument("--tag", default="p1")
    q = sub.add_parser("analyze")
    q.add_argument("--tag", default="p1")
    a = ap.parse_args()
    cmd_play(a) if a.cmd == "play" else cmd_analyze(a)


if __name__ == "__main__":
    main()
