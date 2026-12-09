"""What the value net thinks each card is worth, deck by deck.

Plays games between two copies of the best agent and, at the start of each
player's turn (rounds 2-10), asks the net for that player's chance to win,
then asks again with one thing changed:

* one of my cards on the board taken away  -> what the card on the board is worth to me
* one of my cards in hand taken away       -> what holding it is worth
* one of the opponent's cards on the board taken away -> how much that card threatens me
* 2 lore more for me / for the opponent    -> how much lore matters at this point

Differences are in points of win chance (0.05 = 5 points).

  python3 probe4.py --games 60 --workers 4 --tag q1     # analysis/probe4_q1.json and .md
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import json
import math
import os
import random
import time
from collections import defaultdict
from multiprocessing import Pool

from engine4 import DEFS, Game
from play4 import make_agent, get_model

HERE = os.path.dirname(os.path.abspath(__file__))
PAIRS = ["ES-RS", "ES-AE", "ES-AR", "RS-AE", "RS-AR", "AE-AR"]


def jp(k):
    return DEFS[k].jp if k in DEFS else k


def without_board(g, pi, uid):
    c = g.clone()
    p = c.P[pi]
    for zone in (p.chars, p.items, p.locs):
        for x in zone:
            if x.uid == uid:
                zone.remove(x)
                p.discard.append(x.key)
                if x.d.type == "loc":
                    for ch in p.chars:
                        if ch.loc == uid:
                            ch.loc = None
                return c
    return c


def without_hand(g, pi, key):
    c = g.clone()
    p = c.P[pi]
    p.hand.remove(key)
    p.discard.append(key)
    return c


def plus_lore(g, pi, n):
    c = g.clone()
    c.P[pi].lore = min(19, c.P[pi].lore + n)
    return c


def probe(model, g, pi):
    """Rows of (kind, key, delta) for player pi in position g."""
    states, tags = [g], [("base", None)]
    me, op = g.P[pi], g.P[1 - pi]
    seen = set()
    for x in me.chars + me.items + me.locs:
        if x.key not in seen:
            seen.add(x.key)
            states.append(without_board(g, pi, x.uid))
            tags.append(("board", x.key))
    for k in sorted(set(me.hand)):
        states.append(without_hand(g, pi, k))
        tags.append(("hand", k))
    seen = set()
    for x in op.chars + op.items + op.locs:
        if x.key not in seen:
            seen.add(x.key)
            states.append(without_board(g, 1 - pi, x.uid))
            tags.append(("threat", x.key))
    if me.lore <= 17:
        states.append(plus_lore(g, pi, 2))
        tags.append(("lore_me", None))
    if op.lore <= 17:
        states.append(plus_lore(g, 1 - pi, 2))
        tags.append(("lore_opp", None))
    v = model.values(None, pi, states)
    v0 = v[0]
    rows = []
    for (kind, key), vi in zip(tags[1:], v[1:]):
        if kind in ("board", "hand"):
            rows.append((kind, key, float(v0 - vi)))       # what I lose without it
        elif kind == "threat":
            rows.append((kind, key, float(vi - v0)))       # what I gain without it
        elif kind == "lore_me":
            rows.append((kind, None, float(vi - v0)))
        else:
            rows.append((kind, None, float(v0 - vi)))
    return float(v0), rows


def run_job(job):
    out = job["out"]
    if os.path.exists(out):
        return json.load(open(out))
    rng = random.Random(job["seed"])
    model = get_model(job["spec"]["path"])
    recs = []
    for i in range(job["n"]):
        decks = (job["a"], job["b"]) if i % 2 == 0 else (job["b"], job["a"])
        agents = [make_agent(job["spec"], rng), make_agent(job["spec"], rng)]
        g = Game(seed=rng.random(), first=(i // 2) % 2, decks=decks)
        for _ in range(2):
            pi = g.decider()
            g.do_mulligan(agents[pi].mulligan(g))
        last_turn, steps, game_recs = None, 0, []
        while g.winner is None and steps < 4000:
            pi = g.decider()
            if g.turn != last_turn and pi == g.active and g.phase == "main":
                last_turn = g.turn
                r = (g.turn + 1) // 2
                if 2 <= r <= 10:
                    v0, rows = probe(model, g, pi)
                    lead = g.P[pi].lore - g.P[1 - pi].lore
                    game_recs.append({"deck": decks[pi], "opp": decks[1 - pi], "pi": pi, "round": r, "v0": v0,
                                      "lead": lead, "rows": rows})
            g.step(agents[pi].act(g))
            steps += 1
        if g.winner is None:
            continue
        for rec in game_recs:
            rec["win"] = g.winner == rec["pi"]
        recs += game_recs
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(recs, open(out + ".tmp", "w"))
    os.replace(out + ".tmp", out)
    return recs


def cmd_play(a):
    path = a.model or json.load(open(os.path.join(HERE, "selfplay", "four", "state.json")))["best"]
    spec = {"path": path}
    jobs = []
    for pair in PAIRS:
        x, y = pair.split("-")
        for k in range(math.ceil(a.games / a.chunk)):
            jobs.append({"a": x, "b": y, "n": a.chunk, "spec": spec, "seed": 33000 + 1000 * k + sum(map(ord, pair)),
                         "out": os.path.join(HERE, "selfplay", "probe", a.tag, f"{x}-{y}_{k:03d}.json")})
    jobs.sort(key=lambda j: j["out"].rsplit("_", 1)[1])
    t0, n = time.time(), 0
    print(f"{len(jobs)} chunks, model {path}", flush=True)
    with Pool(a.workers) as pool:
        for recs in pool.imap_unordered(run_job, jobs):
            n += len(recs)
            print(f"{time.strftime('%H:%M:%S')} {n} positions ({time.time() - t0:.0f}s)", flush=True)
    analyze(a.tag)


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def analyze(tag):
    recs = []
    d = os.path.join(HERE, "selfplay", "probe", tag)
    for fn in sorted(os.listdir(d)):
        if fn.endswith(".json"):
            recs += json.load(open(os.path.join(d, fn)))
    res = {}
    for deck in ("ES", "RS", "AE", "AR"):
        rs = [r for r in recs if r["deck"] == deck]
        if not rs:
            continue
        acc = {k: defaultdict(list) for k in ("board", "hand", "threat")}
        stage = {k: defaultdict(lambda: defaultdict(list)) for k in ("board", "hand")}
        threat_by_opp = defaultdict(lambda: defaultdict(list))
        lore_me, lore_opp = defaultdict(list), defaultdict(list)
        for r in rs:
            st = "序盤" if r["round"] <= 4 else "中盤" if r["round"] <= 7 else "終盤"
            for kind, key, dv in r["rows"]:
                if kind in acc:
                    acc[kind][key].append(dv)
                if kind in stage:
                    stage[kind][key][st].append(dv)
                if kind == "threat":
                    threat_by_opp[r["opp"]][key].append(dv)
                if kind == "lore_me":
                    lore_me[st].append(dv)
                if kind == "lore_opp":
                    lore_opp[st].append(dv)
        out = {"positions": len(rs)}
        for kind in ("board", "hand"):
            rows = []
            for key, xs in acc[kind].items():
                if len(xs) < 25:
                    continue
                rows.append({"key": key, "name": jp(key), "cost": DEFS[key].cost, "type": DEFS[key].type,
                             "n": len(xs), "value": round(mean(xs), 4),
                             "by_stage": {s: round(mean(v), 4) for s, v in stage[kind][key].items() if len(v) >= 10}})
            rows.sort(key=lambda x: -x["value"])
            out[kind] = rows
        hand_avg = mean([x for xs in acc["hand"].values() for x in xs])
        out["hand_avg"] = round(hand_avg, 4) if hand_avg is not None else None
        out["threat"] = {}
        for opp, m in threat_by_opp.items():
            rows = [{"key": k, "name": jp(k), "n": len(xs), "value": round(mean(xs), 4)} for k, xs in m.items()
                    if len(xs) >= 20]
            out["threat"][opp] = sorted(rows, key=lambda x: -x["value"])[:8]
        out["lore_me"] = {s: round(mean(v), 4) for s, v in lore_me.items()}
        out["lore_opp"] = {s: round(mean(v), 4) for s, v in lore_opp.items()}
        res[deck] = out
    json.dump(res, open(os.path.join(HERE, "analysis", f"probe4_{tag}.json"), "w"), ensure_ascii=False, indent=1)
    md = [f"# 評価関数の見立て（{tag}）", "", "数字は勝率の見込みの差（ポイント）。", ""]
    pt = lambda x: f"{100 * x:+.1f}"
    for deck, o in res.items():
        md += [f"## {deck}（{o['positions']}局面）", "", f"2ロア多いと {', '.join(f'{s} {pt(v)}' for s, v in o['lore_me'].items())}"
               f" / 相手が2ロア多いと {', '.join(f'{s} {pt(-v)}' for s, v in o['lore_opp'].items())}", "",
               "場のカードの価値（失うと下がる見込み）:"]
        for r in o["board"][:14]:
            md.append(f"- {r['name']}（{r['cost']}）{pt(r['value'])}（{r['n']}） " +
                      " ".join(f"{s}{pt(v)}" for s, v in r["by_stage"].items()))
        md += ["", f"手札のカードの価値（平均 {pt(o['hand_avg'])}）:"]
        for r in o["hand"]:
            md.append(f"- {r['name']}（{r['cost']}）{pt(r['value'])}（{r['n']}） " +
                      " ".join(f"{s}{pt(v)}" for s, v in r["by_stage"].items()))
        md += ["", "相手のカードの脅威（いなくなると上がる見込み）:"]
        for opp, rows in o["threat"].items():
            md.append(f"- 対{opp}: " + "、".join(f"{r['name']} {pt(r['value'])}" for r in rows))
        md.append("")
    open(os.path.join(HERE, "analysis", f"probe4_{tag}.md"), "w").write("\n".join(md))
    print("\n".join(md))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("play")
    p.add_argument("--games", type=int, default=60)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--chunk", type=int, default=10)
    p.add_argument("--model", default=None)
    p.add_argument("--tag", default="q1")
    q = sub.add_parser("analyze")
    q.add_argument("--tag", default="q1")
    a = ap.parse_args()
    cmd_play(a) if a.cmd == "play" else analyze(a.tag)


if __name__ == "__main__":
    main()
