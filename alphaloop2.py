"""Improvement loop, second version: several trainees, a larger data window.

What changed from alphaloop.py, after its first generations:
 - The games are recorded with both feature versions, so two kinds of net
   keep training side by side: the old feature set (initialised from the
   old best, s10000) and the richer one (version 2). Each generation every
   trainee is trained and gated against the current best; the one that
   scores highest is accepted if it reaches the threshold.
 - More games per generation (3000), and a wider window: the best agent
   rarely changes, so older games still come from (nearly) the same player
   and are worth keeping.
 - The data of the first loop (and of the round robin) is used as a start
   for the version-2 net while the window is still short.

Usage (see pipeline2.py):
  python3 alphaloop2.py --gens 12 --best BEST.npz --trainees A.npz,B.npz
State: selfplay/loop2/state.json; checkpoints in checkpoints/loop2/.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import json
import os
import random
import subprocess
import time

from model import Model
from play_lib import HERE, match_jobs, run_jobs, summarize
from train_v2 import train_model

TRAILER = ("\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
           "Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="loop2")
    ap.add_argument("--gens", type=int, default=12)
    ap.add_argument("--games", type=int, default=3000)
    ap.add_argument("--league-frac", type=float, default=0.25)
    ap.add_argument("--gate-games", type=int, default=600)
    ap.add_argument("--gate-thr", type=float, default=0.53)
    ap.add_argument("--window", type=int, default=6, help="generations of data to train on")
    ap.add_argument("--boot", default="selfplay/rr/*.npz,selfplay/loop/g*/*.npz",
                    help="older data used while the window is short (comma separated globs)")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--l2", type=float, default=1e-3)
    ap.add_argument("--best", default="checkpoints/model_s10000.npz")
    ap.add_argument("--trainees", default="checkpoints/model_s10000.npz,checkpoints/model_v2_boot.npz")
    ap.add_argument("--league", default="checkpoints/model_s10000.npz")
    ap.add_argument("--search", default="8,4,3,0", help="width,topk,dets,opp_width")
    ap.add_argument("--temp", type=float, default=0.03)
    ap.add_argument("--explore-turns", type=int, default=3)
    ap.add_argument("--mull-eps", type=float, default=0.25)
    ap.add_argument("--push", type=int, default=1)
    ap.add_argument("--teacher", default="checkpoints/model_s10000.npz")
    ap.add_argument("--teacher-w", type=float, default=0.3)
    ap.add_argument("--teacher-gens", type=int, default=2)
    ap.add_argument("--val-new", type=int, default=1,
                    help="validate only on this loop's own games (no net has trained on them)")
    ap.add_argument("--keep-start", type=int, default=0,
                    help="1: keep the starting weights when no epoch beats them on validation")
    args = ap.parse_args()

    loop = os.path.join(HERE, "selfplay", args.name)
    ckl = os.path.join(HERE, "checkpoints", args.name)
    state = os.path.join(loop, "state.json")
    os.makedirs(loop, exist_ok=True)
    os.makedirs(ckl, exist_ok=True)
    w, k, d, ow = (int(x) for x in args.search.split(","))

    def log(msg):
        line = time.strftime("%H:%M:%S ") + msg
        print(line, flush=True)
        with open(os.path.join(loop, "loop_log.txt"), "a") as f:
            f.write(line + "\n")

    def git_push(msg, paths):
        try:
            subprocess.run(["git", "add", "-f"] + paths, cwd=HERE, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", msg + TRAILER], cwd=HERE, check=True, capture_output=True)
            for i in range(4):
                r = subprocess.run(["git", "-c", "push.negotiate=true", "push", "-u", "origin", "main"],
                                   cwd=HERE, capture_output=True, text=True)
                if r.returncode == 0:
                    return True
                time.sleep(2 ** (i + 1))
            log("git push failed: " + r.stderr[-300:])
        except subprocess.CalledProcessError as e:
            log("git error: " + str(e.stderr)[-300:])
        return False

    def spec(path, explore=False):
        s = {"path": path, "width": w, "topk": k, "dets": d, "opp_width": ow}
        if explore:
            s.update(temp=args.temp, explore_turns=args.explore_turns, mull_eps=args.mull_eps)
        return s

    def full(p):
        return p if os.path.isabs(p) else os.path.join(HERE, p)

    if os.path.exists(state):
        st = json.load(open(state))
        log(f"resume at generation {st['gen']}, best {st['best']}")
    else:
        st = {"gen": 0, "best": args.best, "trainees": [p for p in args.trainees.split(",") if p],
              "league": [p for p in args.league.split(",") if p], "history": []}
        log(f"start: best {st['best']}, trainees {st['trainees']}")

    while st["gen"] < args.gens:
        gen = st["gen"]
        gdir = os.path.join(loop, f"g{gen:02d}")
        t0 = time.time()
        # ---------------------------------------------------------- 1. self-play
        n_league = int(args.games * args.league_frac) if st["league"] else 0
        n_self = args.games - n_league
        jobs = match_jobs(spec(st["best"], True), spec(st["best"], True), n_self, seed=5000 + gen * 10,
                          out_prefix=os.path.join(gdir, "self"), record=True)
        others = [p for p in st["league"] if p != st["best"]] or st["league"]
        if n_league:
            per = max(50, n_league // max(1, len(others)) // 100 * 100) if len(others) > 1 else n_league
            left, j = n_league, 0
            while left > 0:
                opp = others[j % len(others)]
                m = min(per, left)
                jobs += match_jobs(spec(st["best"], True), spec(opp), m, seed=6000 + gen * 10 + j,
                                   out_prefix=os.path.join(gdir, f"league{j}"), record=True)
                left -= m
                j += 1
        if args.teacher and gen < args.teacher_gens:
            for jb in jobs:
                jb["teacher"] = args.teacher
        sp = summarize(run_jobs(jobs))
        log(f"gen {gen}: self-play {sp['n']} games ({time.time() - t0:.0f}s)")

        # ---------------------------------------------------------- 2. train every trainee
        files = []
        for g in range(max(0, gen - args.window + 1), gen + 1):
            files += glob.glob(os.path.join(loop, f"g{g:02d}", "*.npz"))
        if gen < args.window and args.boot:
            for pat in args.boot.split(","):
                files += glob.glob(os.path.join(HERE, pat))
        tw = args.teacher_w if gen < args.teacher_gens else 0.0
        cands = []
        for i, tp in enumerate(st["trainees"]):
            t1 = time.time()
            m = Model.load(full(tp))
            vloss = train_model(m, files, epochs=args.epochs, lr=args.lr, lr_min=args.lr / 10, seed=gen * 10 + i,
                                log=lambda x: log("   " + x), teacher_w=tw, l2=args.l2,
                                val_frac=0.125 if args.val_new else 0.05,
                                val_only=os.path.join(HERE, "selfplay", args.name) + os.sep if args.val_new else None,
                                keep_start=bool(args.keep_start))
            cand = f"checkpoints/{args.name}/cand_g{gen:02d}_t{i}.npz"
            m.meta["gen"] = gen
            m.save(full(cand), val_loss=vloss)
            cands.append({"path": cand, "fv": m.fv, "val_loss": vloss})
            log(f"gen {gen}: trainee {i} (features v{m.fv}) trained on {len(files)} files, val {vloss} "
                f"({time.time() - t1:.0f}s)")

        # ---------------------------------------------------------- 3. gate every candidate
        for i, c in enumerate(cands):
            t2 = time.time()
            gjobs = match_jobs(spec(c["path"]), spec(st["best"]), args.gate_games, seed=7000 + gen * 10 + i,
                               out_prefix=os.path.join(gdir, f"gate{i}"), record=True)
            c["gate"] = summarize(run_jobs(gjobs))
            log(f"gen {gen}: gate {c['path']} vs {st['best']}: {c['gate']['win_a']:.3f} "
                f"(as ES {c['gate']['by_side']['ES']:.2f}, as RS {c['gate']['by_side']['RS']:.2f}) "
                f"({time.time() - t2:.0f}s)")
        top = max(range(len(cands)), key=lambda i: cands[i]["gate"]["win_a"])
        accept = cands[top]["gate"]["win_a"] >= args.gate_thr
        rec = {"gen": gen, "best_before": st["best"], "cands": cands, "accept": accept,
               "accepted": cands[top]["path"] if accept else None, "selfplay": sp, "sec": round(time.time() - t0)}
        st["history"].append(rec)
        st["trainees"] = [c["path"] for c in cands]
        if accept:
            best = f"checkpoints/{args.name}/best_g{gen:02d}.npz"
            os.replace(full(cands[top]["path"]), full(best))
            st["trainees"][top] = best
            st["best"] = best
            st["league"].append(best)
        log(f"gen {gen}: {'ACCEPT ' + st['best'] if accept else 'keep best ' + st['best']}")
        st["gen"] = gen + 1
        json.dump(st, open(state + ".tmp", "w"), indent=1)
        os.replace(state + ".tmp", state)
        json.dump(st, open(os.path.join(HERE, "analysis", f"{args.name}_state.json"), "w"), indent=1)
        if args.push:
            paths = [f"analysis/{args.name}_state.json"]
            if accept:
                paths.append(st["best"])
            git_push(f"{args.name} generation {gen}: gates "
                     + ", ".join(f"v{c['fv']} {c['gate']['win_a']:.3f}" for c in cands)
                     + (", new best" if accept else ", best kept"), paths)


if __name__ == "__main__":
    main()
