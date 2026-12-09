"""How much each deck gains when its side reads further ahead.

A deck whose play the value net already understands gains little from a
wider search; a deck it misjudges gains more, because the search corrects
the net's mistakes. The same test on the ES/RS champion gives the level an
ES/RS-only AI reaches, the yardstick for "plays this deck as well as the
champion plays ES and RS".

For each deck X: the best with a wide search on X against the best with the
normal search on each other deck Y, against the normal-vs-normal rate of X
against Y (from deck4_profile's games, or played here with --base).

  python3 headroom4.py --tag h1 --per 200 --workers 4
Writes analysis/headroom4_<tag>.json.
"""
import argparse
import glob
import gzip
import json
import math
import os
import time

from play4 import match_jobs, run_jobs

HERE = os.path.dirname(os.path.abspath(__file__))
DECKS4 = ["ES", "RS", "AE", "AR"]
CHAMP = "checkpoints/league1/best_g02.npz"


def search_spec(path, s, kind=None):
    w, k, d, o = (int(x) for x in s.split(","))
    sp = {"path": path, "width": w, "topk": k, "dets": d, "opp_width": o}
    if kind:
        sp["kind"] = kind
    return sp


def base_rates(tag):
    """Normal-vs-normal win rate of X against Y from deck4_profile's games."""
    w, n = {}, {}
    for fn in glob.glob(os.path.join(HERE, "selfplay", "profile", tag, "*.json.gz")):
        if os.path.basename(fn).startswith("champ"):
            continue
        for gm in json.load(gzip.open(fn, "rt"))["games"]:
            for s in (0, 1):
                key = f"{gm['decks'][s]}-{gm['decks'][1 - s]}"
                n[key] = n.get(key, 0) + 1
                w[key] = w.get(key, 0) + (gm["winner"] == s)
    return {k: (w[k], n[k]) for k in n}


def ci(p, n):
    return 1.96 * math.sqrt(max(p * (1 - p), 1e-9) / n) if n else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="h1")
    ap.add_argument("--model", default=None)
    ap.add_argument("--per", type=int, default=200, help="games per (deck, opponent deck)")
    ap.add_argument("--champ-games", type=int, default=400, help="per side, and for the champion's baseline")
    ap.add_argument("--normal", default="8,4,3,0")
    ap.add_argument("--wide", default="12,6,6,0")
    ap.add_argument("--profile-tag", default="p1")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    best = a.model or json.load(open(os.path.join(HERE, "selfplay", "four", "state.json")))["best"]
    out = os.path.join(HERE, "selfplay", "headroom", a.tag)
    os.makedirs(out, exist_ok=True)
    jobs, k = [], 0
    for x in DECKS4:
        pairs = [(x, y) for y in DECKS4 if y != x]
        js = match_jobs(search_spec(best, a.wide), search_spec(best, a.normal), a.per * len(pairs), seed=8100 + k,
                        out_prefix=os.path.join(out, f"wide_{x}"), pairs=pairs)
        jobs += js
        k += 1
    if a.champ_games:
        for x, y in (("ES", "RS"), ("RS", "ES")):
            js = match_jobs(search_spec(CHAMP, a.wide, "v2"), search_spec(CHAMP, a.normal, "v2"), a.champ_games,
                            seed=8200 + k, out_prefix=os.path.join(out, f"champwide_{x}"), pairs=[(x, y)])
            jobs += js
            k += 1
        js = match_jobs(search_spec(CHAMP, a.normal, "v2"), search_spec(CHAMP, a.normal, "v2"), a.champ_games,
                        seed=8300, out_prefix=os.path.join(out, "champbase"), pairs=[("ES", "RS")])
        jobs += js
    # interleave the groups so partial results cover all of them
    jobs.sort(key=lambda j: j["out"].rsplit("_", 1)[1])
    normal_w = int(a.normal.split(",")[0])

    def group_of(r):
        sa = r["a"]
        if sa.get("kind") == "v2":
            return "champion:base" if sa["width"] == normal_w else f"champion:{r['deck_a']}"
        return f"best:{r['deck_a']}"

    t0 = time.time()
    print(f"{len(jobs)} chunks, best {best}, wide {a.wide} vs normal {a.normal}", flush=True)
    done = {}

    def log(r):
        d = done.setdefault(group_of(r), [0, 0])
        d[0] += r["wins_a"]
        d[1] += r["n"]
        print(f"{time.strftime('%H:%M:%S')} " + ", ".join(f"{k} {v[0]}/{v[1]}" for k, v in sorted(done.items())) +
              f" ({time.time() - t0:.0f}s)", flush=True)

    res = run_jobs(jobs, a.workers, log)
    agg = {}
    for r in res:
        v = agg.setdefault(group_of(r), {}).setdefault(f"{r['deck_a']}-{r['deck_b']}", [0, 0])
        v[0] += r["wins_a"]
        v[1] += r["n"]
    base = base_rates(a.profile_tag)
    report = {"best": best, "wide": a.wide, "normal": a.normal, "decks": {}}
    for x in DECKS4:
        rows, gains = [], []
        for pair, (w, n) in sorted(agg.get(f"best:{x}", {}).items()):
            bw, bn = base.get(pair, (0, 0))
            p, b = w / n, (bw / bn if bn else None)
            rows.append({"pair": pair, "wide": round(p, 3), "n": n, "base": round(b, 3) if b is not None else None,
                         "base_n": bn, "gain": round(p - b, 3) if b is not None else None})
            if b is not None:
                gains.append((p - b, n))
        tot = sum(n for _, n in gains)
        g = sum(d * n for d, n in gains) / tot if tot else None
        report["decks"][x] = {"gain": round(g, 3) if g is not None else None, "ci": round(ci(0.5, tot), 3) if tot else None,
                              "pairs": rows}
    if "champion:base" in agg:
        bw, bn = agg["champion:base"]["ES-RS"]
        b = bw / bn
        ch = {"base_ES": round(b, 3), "base_n": bn}
        for x in ("ES", "RS"):
            pair = "ES-RS" if x == "ES" else "RS-ES"
            w, n = agg[f"champion:{x}"][pair]
            p = w / n
            bx = b if x == "ES" else 1 - b
            ch[x] = {"wide": round(p, 3), "n": n, "gain": round(p - bx, 3), "ci": round(ci(0.5, n), 3)}
        report["champion"] = ch
    json.dump(report, open(os.path.join(HERE, "analysis", f"headroom4_{a.tag}.json"), "w"), indent=1)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
