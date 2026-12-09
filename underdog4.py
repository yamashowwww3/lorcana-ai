"""What the underdog does when it wins an unfavorable four-deck matchup.

Plays logged games between two copies of the current best agent in the
matchups one deck usually loses, then looks for what the underdog's wins
had in common: its own moves, the favorite's moves, and the two together
(pairs, and a shallow decision tree over both).

  python3 underdog4.py play --games 500 --pairs RS-AR,RS-AE,ES-AR,ES-AE --workers 3
  python3 underdog4.py analyze            # analysis/underdog4.json and .md

A pairing U-F means U is the underdog. Rounds: round R is each player's
R-th turn; "by round R" means within the first R turns of that player.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import gzip
import json
import math
import os
import random
import time
from collections import defaultdict
from multiprocessing import Pool

from engine4 import DECKS, DEFS, Game
from play4 import make_agent

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "selfplay", "underdog")
NAME = {"ES": "ES", "RS": "RS", "AE": "AE", "AR": "AR"}


def jp(k):
    return DEFS[k].jp if k in DEFS else k


# ------------------------------------------------------------------ playing
def play_logged(agents, decks, seed, first, max_steps=4000):
    g = Game(seed=seed, first=first, log=True, decks=decks)
    for p in g.P:
        p.stats = {}
    for _ in range(2):
        pi = g.decider()
        g.do_mulligan(agents[pi].mulligan(g))
    snaps, n = [], 0
    while g.winner is None and n < max_steps:
        pi = g.decider()
        t = g.turn
        g.step(agents[pi].act(g))
        if g.turn != t or g.winner is not None:
            # after turn t: lore (incl. the next player's start-of-turn location lore),
            # characters, locations, items, ink, hand sizes
            snaps.append([t] + [x for p in g.P for x in (p.lore, len(p.chars), len(p.locs), len(p.items),
                                                       p.ink, len(p.hand))])
        n += 1
    return g, snaps


def run_job(job):
    out = job["out"]
    if os.path.exists(out):
        return job["u"], job["f"], 0
    rng = random.Random(job["seed"])
    games = []
    for i in range(job["n"]):
        u_seat = i % 2
        first = (i // 2) % 2
        agents = [make_agent(job["spec"], rng), make_agent(job["spec"], rng)]
        decks = (job["u"], job["f"]) if u_seat == 0 else (job["f"], job["u"])
        g, snaps = play_logged(agents, decks, rng.random(), first)
        if g.winner is None:
            continue
        games.append({"u_seat": u_seat, "first": g.first, "winner": g.winner, "reason": g.win_reason,
                      "turn": g.turn, "lore": [p.lore for p in g.P], "events": g.events, "snaps": snaps})
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with gzip.open(out + ".tmp", "wt") as f:
        json.dump({"u": job["u"], "f": job["f"], "spec": job["spec"], "games": games}, f)
    os.replace(out + ".tmp", out)
    return job["u"], job["f"], len(games)


def best_model():
    st = json.load(open(os.path.join(HERE, "selfplay", "four", "state.json")))
    return st["best"]


def cmd_play(a):
    spec = {"path": a.model or best_model()}
    jobs = []
    for pair in a.pairs.split(","):
        u, f = pair.split("-")
        for k in range(math.ceil(a.games / a.chunk)):
            jobs.append({"u": u, "f": f, "n": a.chunk, "spec": spec, "seed": 77000 + 1000 * k + sum(map(ord, pair)),
                         "out": os.path.join(OUT, a.tag, f"{u}-{f}_{k:03d}.json.gz")})
    # interleave the pairings so partial results cover all of them
    jobs.sort(key=lambda j: j["out"].rsplit("_", 1)[1])
    t0, done = time.time(), defaultdict(int)
    print(f"{len(jobs)} chunks, model {spec['path']}", flush=True)
    with Pool(a.workers) as pool:
        for u, f, n in pool.imap_unordered(run_job, jobs):
            done[f"{u}-{f}"] += n
            print(f"{time.strftime('%H:%M:%S')} {dict(done)} ({time.time() - t0:.0f}s)", flush=True)


# ------------------------------------------------------------------ features
def game_features(gm, u, f):
    """Binary features of one game, seen from the underdog u against f."""
    us = gm["u_seat"]
    fs = 1 - us
    role = {us: u, fs: f}
    feats = set()
    rnd = lambda t: (t + 1) // 2
    if gm["first"] == us:
        feats.add(f"{u}が先攻")
    else:
        feats.add(f"{f}が先攻")
    first_play = {us: {}, fs: {}}
    kills = {us: defaultdict(int), fs: defaultdict(int)}     # rival characters banished on my turn, by round
    killed_keys = {us: {}, fs: {}}                           # rival card -> first round I banished it
    challenges = {us: defaultdict(int), fs: defaultdict(int)}
    songs = {us: defaultdict(int), fs: defaultdict(int)}
    moves = {us: defaultdict(int), fs: defaultdict(int)}
    for e in gm["events"]:
        t, act, kind = e[0], e[1], e[2]
        r = rnd(t)
        if kind == "mulligan":
            pi, put = e[3], e[4]
            n = len(put)
            feats.add(f"{role[pi]}がマリガンで{'0枚' if n == 0 else '1〜2枚' if n <= 2 else '3枚以上'}戻す")
        elif kind == "play" and t > 0:
            k = e[3]
            first_play[act].setdefault(k, r)
            if len(e) > 4 and e[4] == "sing":
                songs[act][r] += 1
        elif kind == "banish" and t > 0:
            k, owner = e[3], e[4]
            if owner != act and DEFS[k].type == "char":
                kills[act][r] += 1
                killed_keys[act].setdefault(k, r)
        elif kind == "challenge":
            challenges[act][r] += 1
        elif kind == "move":
            moves[act][r] += 1
    upto = lambda d, R: sum(v for r, v in d.items() if r <= R)
    for s in (us, fs):
        me, op = role[s], role[1 - s]
        for k, r in first_play[s].items():
            for R in (3, 5):
                if r <= R:
                    feats.add(f"{me}が{R}ターン目までに「{jp(k)}」を出す")
        for R in (3, 5):
            n = upto(kills[s], R)
            for th in (1, 2, 3):
                if n >= th:
                    feats.add(f"{me}が{R}ターン目までに{op}のキャラを{th}体以上退場させる")
            if n == 0:
                feats.add(f"{me}が{R}ターン目まで{op}のキャラを退場させない")
            c = upto(challenges[s], R)
            if c >= 2:
                feats.add(f"{me}が{R}ターン目までに2回以上チャレンジ")
            if upto(songs[s], R) >= 1:
                feats.add(f"{me}が{R}ターン目までに歌う")
            if upto(moves[s], R) >= 2:
                feats.add(f"{me}が{R}ターン目までに2回以上ロケーションへ移動")
        for k, r in killed_keys[s].items():
            if r <= 6:
                feats.add(f"{me}が6ターン目までに{op}の「{jp(k)}」を退場させる")
    # snapshots after turn t: [t, lore0, chars0, locs0, items0, ink0, hand0, lore1, chars1, ...]
    by_t = {s[0]: s for s in gm["snaps"]}
    for R in (3, 5, 7):
        s = by_t.get(2 * R)
        if s is None:
            continue
        lu, lf = s[1 + 6 * us], s[1 + 6 * fs]
        d = lu - lf
        if d >= 0:
            feats.add(f"互いに{R}ターン終えて{u}がロアで並ぶか先行")
        elif d <= -5:
            feats.add(f"互いに{R}ターン終えて{u}がロアで5点以上遅れ")
        else:
            feats.add(f"互いに{R}ターン終えて{u}がロアで1〜4点遅れ")
        if R in (3, 5):
            cu, cf = s[2 + 6 * us], s[2 + 6 * fs]
            feats.add(f"互いに{R}ターン終えて場のキャラ数が{u}{'の方が多い' if cu > cf else 'と同数' if cu == cf else 'の方が少ない'}")
            if s[3 + 6 * fs] >= 1:
                feats.add(f"互いに{R}ターン終えて{f}の場にロケーションがある")
            if s[5 + 6 * us] < R:
                feats.add(f"{u}がインクを{R}ターン目までに置き損ねる")
            if s[5 + 6 * fs] < R:
                feats.add(f"{f}がインクを{R}ターン目までに置き損ねる")
            hu = s[6 + 6 * us]
            if hu <= 1:
                feats.add(f"互いに{R}ターン終えて{u}の手札が1枚以下")
    return feats, gm["winner"] == us


# ------------------------------------------------------------------ statistics
def wilson(w, n, z=1.64):
    if n == 0:
        return 0.0, 1.0
    p = w / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def entropy(w, n):
    if n == 0 or w in (0, n):
        return 0.0
    p = w / n
    return -(p * math.log2(p) + (1 - p) * math.log2(1 - p))


def tree(rows, feats, depth, min_leaf, path=()):
    n = len(rows)
    w = sum(win for _, win in rows)
    node = {"path": list(path), "n": n, "wins": w, "rate": round(w / n, 3) if n else None}
    if depth == 0 or n < 2 * min_leaf:
        return [node]
    best, base = None, entropy(w, n)
    for ft in feats:
        yes = [r for r in rows if ft in r[0]]
        ny = len(yes)
        if ny < min_leaf or n - ny < min_leaf:
            continue
        wy = sum(win for _, win in yes)
        gain = base - (ny * entropy(wy, ny) + (n - ny) * entropy(w - wy, n - ny)) / n
        if best is None or gain > best[0]:
            best = (gain, ft)
    if best is None or best[0] < 0.005:
        return [node]
    ft = best[1]
    yes = [r for r in rows if ft in r[0]]
    no = [r for r in rows if ft not in r[0]]
    return (tree(yes, feats, depth - 1, min_leaf, path + (ft,)) +
            tree(no, feats, depth - 1, min_leaf, path + ("NOT " + ft,)))


def analyze_pair(rows, u, f, min_n):
    n = len(rows)
    w = sum(win for _, win in rows)
    p0 = w / n
    cnt = defaultdict(lambda: [0, 0])
    for fs, win in rows:
        for ft in fs:
            cnt[ft][0] += win
            cnt[ft][1] += 1
    singles = []
    for ft, (fw, fn) in cnt.items():
        if fn < min_n or n - fn < min_n:
            continue
        lo, hi = wilson(fw, fn)
        rest = (w - fw) / (n - fn)
        singles.append({"feature": ft, "n": fn, "wins": fw, "rate": round(fw / fn, 3), "lo": round(lo, 3),
                        "hi": round(hi, 3), "rate_without": round(rest, 3)})
    up = sorted([s for s in singles if s["lo"] > p0], key=lambda s: -s["lo"])
    down = sorted([s for s in singles if s["hi"] < p0], key=lambda s: s["hi"])
    # pairs: one feature about the underdog's play (or the state) with one about the favorite's
    cand = sorted(singles, key=lambda s: -abs(s["rate"] - p0))[:60]
    rate1 = {s["feature"]: s["rate"] for s in singles}
    pairs = []
    for i, a in enumerate(cand):
        for b in cand[i + 1:]:
            fa, fb = a["feature"], b["feature"]
            if fa.split("が")[0] == fb.split("が")[0] and not fa.startswith("互いに"):
                continue                       # want the two sides (or state) together
            pw = pn = 0
            for fs, win in rows:
                if fa in fs and fb in fs:
                    pn += 1
                    pw += win
            if pn < min_n:
                continue
            lo, hi = wilson(pw, pn)
            r = pw / pn
            if r > max(rate1[fa], rate1[fb]) + 0.05 and lo > p0:
                pairs.append({"features": [fa, fb], "n": pn, "wins": pw, "rate": round(r, 3), "lo": round(lo, 3),
                              "rate_each": [rate1[fa], rate1[fb]]})
    pairs.sort(key=lambda p: -p["lo"])
    early = [ft for ft in cnt if not ft.startswith("互いに7")]
    leaves = tree(rows, early, 3, max(min_n, n // 20))
    return {"underdog": u, "favorite": f, "games": n, "wins": w, "rate": round(p0, 3),
            "up": up[:15], "down": down[:10], "pairs": pairs[:12], "tree": leaves}


def cmd_analyze(a):
    data = defaultdict(list)
    for fn in sorted(glob.glob(os.path.join(OUT, a.tag, "*.json.gz"))):
        d = json.load(gzip.open(fn, "rt"))
        for gm in d["games"]:
            data[(d["u"], d["f"])].append(game_features(gm, d["u"], d["f"]))
    res = [analyze_pair(rows, u, f, a.min_n) for (u, f), rows in sorted(data.items())]
    os.makedirs(os.path.join(HERE, "analysis"), exist_ok=True)
    json.dump(res, open(os.path.join(HERE, "analysis", f"underdog4_{a.tag}.json"), "w"), ensure_ascii=False,
              indent=1)
    md = [f"# 不利な組み合わせで勝つ展開（{a.tag}）", ""]
    for r in res:
        u, f = r["underdog"], r["favorite"]
        md += [f"## {u} 対 {f}：{u} の勝率 {r['rate']:.0%}（{r['wins']}/{r['games']}）", "",
               f"### {u} の勝率が上がる展開", ""]
        for s in r["up"]:
            md.append(f"- {s['feature']}：{s['rate']:.0%}（{s['wins']}/{s['n']}、そうでない試合 {s['rate_without']:.0%}）")
        md += ["", "### 組み合わさると勝率が上がる展開", ""]
        for p in r["pairs"]:
            md.append(f"- {p['features'][0]} × {p['features'][1]}：{p['rate']:.0%}（{p['wins']}/{p['n']}、"
                      f"片方だけなら {p['rate_each'][0]:.0%} と {p['rate_each'][1]:.0%}）")
        md += ["", "### 展開の分かれ道（決定木、深さ3）", ""]
        for lf in sorted(r["tree"], key=lambda x: -(x["rate"] or 0)):
            md.append(f"- {' → '.join(lf['path']) or '全体'}：{lf['rate']:.0%}（{lf['wins']}/{lf['n']}）")
        md += ["", f"### {u} がほぼ勝てない展開", ""]
        for s in r["down"]:
            md.append(f"- {s['feature']}：{s['rate']:.0%}（{s['wins']}/{s['n']}）")
        md.append("")
    open(os.path.join(HERE, "analysis", f"underdog4_{a.tag}.md"), "w").write("\n".join(md))
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("play")
    p.add_argument("--games", type=int, default=500)
    p.add_argument("--pairs", default="RS-AR,RS-AE,ES-AR,ES-AE")
    p.add_argument("--workers", type=int, default=3)
    p.add_argument("--chunk", type=int, default=10)
    p.add_argument("--model", default=None)
    p.add_argument("--tag", default="u1")
    q = sub.add_parser("analyze")
    q.add_argument("--tag", default="u1")
    q.add_argument("--min-n", type=int, default=25)
    a = ap.parse_args()
    cmd_play(a) if a.cmd == "play" else cmd_analyze(a)


if __name__ == "__main__":
    main()
