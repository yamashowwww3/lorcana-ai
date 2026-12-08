"""Balanced match between two agents (each side half the games, first/second
alternating). An agent is  path[:width,topk,dets,opp_width].

Usage: python3 duel.py A B N [--record PREFIX]
Prints one JSON line and appends it to analysis/duels.jsonl.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import json
import os
import time
import zlib

from play_lib import HERE, match_jobs, run_jobs, summarize


def parse(s):
    """path[:width,topk,dets,opp_width[,prior[,opp_policy]]][+key=value...][~style][@hand] or
    path:policy / path:greedy (no search: 1-ply with the policy net / the
    value net). hand: known, oracle or a hand model file (hand reading).
    style: race, control, hoard or balanced (search with a hand-written
    judgement, styles.py; the path then only gives the mulligan nets) or
    heuristic (agent.HeuristicAgent, no search)."""
    s, _, hand = s.partition("@")
    s, _, style = s.partition("~")
    s, *opts = s.split("+")
    path, _, p = s.partition(":")
    spec = {"path": path}
    for o in opts:              # +key=value options, e.g. +redraw=1
        k, _, v = o.partition("=")
        spec[k] = float(v) if "." in v else int(v)
    if style == "heuristic":
        spec["kind"] = "heuristic"
    elif style:
        spec["style"] = style
    if hand:
        spec["hand"] = hand
    if p in ("policy", "greedy"):
        spec.update(kind="oneply", use_policy=p == "policy")
    elif p:
        xs = p.split(",")
        w, k, d, ow = (int(x) for x in xs[:4])
        spec.update(width=w, topk=k, dets=d, opp_width=ow)
        if len(xs) > 4:
            spec["prior"] = float(xs[4])
        if len(xs) > 5:
            spec["opp_policy"] = bool(int(xs[5]))
    return spec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("a")
    ap.add_argument("b")
    ap.add_argument("n", type=int)
    ap.add_argument("--record", default="")
    ap.add_argument("--seed", type=int, default=77)
    args = ap.parse_args()
    t = time.time()
    # results of finished chunks are kept, so a duel interrupted by a restart resumes
    key = zlib.crc32(f"{args.a}|{args.b}|{args.n}|{args.seed}".encode())
    prefix = (os.path.join(HERE, args.record) if args.record
              else os.path.join(HERE, "selfplay", "duels", f"d{key:08x}"))
    jobs = match_jobs(parse(args.a), parse(args.b), args.n, seed=args.seed, out_prefix=prefix,
                      record=bool(args.record))
    s = summarize(run_jobs(jobs))
    rec = {"a": args.a, "b": args.b, **s, "sec": round(time.time() - t)}
    print(json.dumps(rec, ensure_ascii=False), flush=True)
    with open(os.path.join(HERE, "analysis", "duels.jsonl"), "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
