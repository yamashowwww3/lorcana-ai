"""AlphaZero-style improvement loop, with gating and a league.

Each generation:
 1. Self-play: the current BEST agent (search + value net) plays itself,
    with some exploration (plans sampled in the first turns, random
    mulligans now and then). A share of the games is played against
    LEAGUE members (earlier bests, the old model), so the new nets do not
    only learn to beat their own current style.
 2. Train: the TRAINEE net keeps training on a window of the most recent
    games (positions labelled with the game result).
 3. Gate: trainee vs best, balanced (each side half, first/second half).
    If the trainee wins >= threshold, it becomes the new best and joins
    the league. Gate games are recorded and used as training data too.
Everything is written under selfplay/loop/ and checkpoints/loop/; the run
resumes from state.json after a crash. Accepted models are committed and
pushed to GitHub.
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

LOOP = os.path.join(HERE, "selfplay", "loop")
CKL = os.path.join(HERE, "checkpoints", "loop")
STATE = os.path.join(LOOP, "state.json")
TRAILER = ("\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
           "Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr")


def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(os.path.join(LOOP, "loop_log.txt"), "a") as f:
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gens", type=int, default=8)
    ap.add_argument("--games", type=int, default=1600)
    ap.add_argument("--league-frac", type=float, default=0.25)
    ap.add_argument("--gate-games", type=int, default=600)
    ap.add_argument("--gate-thr", type=float, default=0.53)
    ap.add_argument("--window", type=int, default=4, help="generations of data to train on")
    ap.add_argument("--boot", default="selfplay/rr/*.npz", help="older data used while the window is short")
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--l2", type=float, default=1e-3)
    ap.add_argument("--best", default="checkpoints/model_s10000.npz")
    ap.add_argument("--trainee", default="checkpoints/model_v2_boot.npz")
    ap.add_argument("--league", default="checkpoints/model_s10000.npz")
    ap.add_argument("--search", default="8,4,3,0", help="width,topk,dets,opp_width")
    ap.add_argument("--temp", type=float, default=0.03)
    ap.add_argument("--explore-turns", type=int, default=3)
    ap.add_argument("--mull-eps", type=float, default=0.25)
    ap.add_argument("--push", type=int, default=1)
    ap.add_argument("--teacher", default="checkpoints/model_s10000.npz",
                    help="older model whose value is mixed into the labels in the first generations")
    ap.add_argument("--teacher-w", type=float, default=0.3)
    ap.add_argument("--teacher-gens", type=int, default=3)
    args = ap.parse_args()
    os.makedirs(LOOP, exist_ok=True)
    os.makedirs(CKL, exist_ok=True)
    w, k, d, ow = (int(x) for x in args.search.split(","))

    def spec(path, explore=False):
        s = {"path": path, "width": w, "topk": k, "dets": d, "opp_width": ow}
        if explore:
            s.update(temp=args.temp, explore_turns=args.explore_turns, mull_eps=args.mull_eps)
        return s

    if os.path.exists(STATE):
        st = json.load(open(STATE))
        log(f"resume at generation {st['gen']}, best {st['best']}")
    else:
        st = {"gen": 0, "best": args.best, "trainee": args.trainee,
              "league": [p for p in args.league.split(",") if p], "history": []}
    rng = random.Random(12345 + st["gen"])

    while st["gen"] < args.gens:
        gen = st["gen"]
        gdir = os.path.join(LOOP, f"g{gen:02d}")
        t0 = time.time()
        # ---------------------------------------------------------- 1. self-play
        n_league = int(args.games * args.league_frac) if st["league"] else 0
        n_self = args.games - n_league
        jobs = match_jobs(spec(st["best"], True), spec(st["best"], True), n_self, seed=1000 + gen * 10,
                          out_prefix=os.path.join(gdir, "self"), record=True)
        others = [p for p in st["league"] if p != st["best"]] or st["league"]
        if n_league:
            per = max(50, n_league // max(1, len(others)) // 100 * 100) if len(others) > 1 else n_league
            left, j = n_league, 0
            while left > 0:
                opp = others[j % len(others)]
                m = min(per, left)
                jobs += match_jobs(spec(st["best"], True), spec(opp), m, seed=2000 + gen * 10 + j,
                                   out_prefix=os.path.join(gdir, f"league{j}"), record=True)
                left -= m
                j += 1
        if args.teacher and gen < args.teacher_gens:
            for jb in jobs:
                jb["teacher"] = args.teacher
        res = run_jobs(jobs)
        sp = summarize(res)
        log(f"gen {gen}: self-play {sp['n']} games ({time.time() - t0:.0f}s)")

        # ---------------------------------------------------------- 2. train
        t1 = time.time()
        files = []
        for g in range(max(0, gen - args.window + 1), gen + 1):
            files += glob.glob(os.path.join(LOOP, f"g{g:02d}", "*.npz"))
        if gen < args.window and args.boot:
            files += glob.glob(os.path.join(HERE, args.boot))
        trainee = Model.load(os.path.join(HERE, st["trainee"]) if not os.path.isabs(st["trainee"]) else st["trainee"])
        tw = args.teacher_w if gen < args.teacher_gens else 0.0
        vloss = train_model(trainee, files, epochs=args.epochs, lr=args.lr, lr_min=args.lr / 10, seed=gen,
                            log=lambda m: log("   " + m), teacher_w=tw, l2=args.l2)
        cand = f"checkpoints/loop/cand_g{gen:02d}.npz"
        trainee.meta["gen"] = gen
        trainee.save(os.path.join(HERE, cand), val_loss=vloss)
        log(f"gen {gen}: trained on {len(files)} files, val {vloss} ({time.time() - t1:.0f}s)")

        # ---------------------------------------------------------- 3. gate
        t2 = time.time()
        gjobs = match_jobs(spec(cand), spec(st["best"]), args.gate_games, seed=3000 + gen * 10,
                           out_prefix=os.path.join(gdir, "gate"), record=True)
        gr = summarize(run_jobs(gjobs))
        accept = gr["win_a"] >= args.gate_thr
        log(f"gen {gen}: gate {cand} vs {st['best']}: {gr['win_a']:.3f} "
            f"(as ES {gr['by_side']['ES']:.2f}, as RS {gr['by_side']['RS']:.2f}) -> "
            f"{'ACCEPT' if accept else 'keep best'} ({time.time() - t2:.0f}s)")
        rec = {"gen": gen, "cand": cand, "best_before": st["best"], "gate": gr, "accept": accept,
               "val_loss": vloss, "selfplay": sp, "sec": round(time.time() - t0)}
        st["history"].append(rec)
        st["trainee"] = cand
        if accept:
            best = f"checkpoints/loop/best_g{gen:02d}.npz"
            os.replace(os.path.join(HERE, cand), os.path.join(HERE, best))
            st["trainee"] = best
            st["best"] = best
            st["league"].append(best)
        st["gen"] = gen + 1
        json.dump(st, open(STATE + ".tmp", "w"), indent=1)
        os.replace(STATE + ".tmp", STATE)
        json.dump(st, open(os.path.join(HERE, "analysis", "loop_state.json"), "w"), indent=1)
        if args.push:
            paths = ["analysis/loop_state.json"]
            if accept:
                paths.append(st["best"])
            git_push(f"Loop generation {gen}: gate {gr['win_a']:.3f}, "
                     f"{'new best' if accept else 'best kept'}", paths)


if __name__ == "__main__":
    main()
