"""League loop: get stronger against everyone, not just against yourself.

Earlier loops (alphaloop2.py) played the best AI against itself and a few
ancestors, and accepted a new AI when it beat the previous best. That can
go in circles: the new AI wins by exploiting the old one's habits and can
lose ground against players that play differently. This loop changes
three things:

1. Opponents. Half the games are self-play; the other half are against a
   pool of strong opponents with other habits (ancestors, the learned net
   with a style laid on top - styles.py - and exploiters trained only to
   beat an earlier best, exploit.py). Opponents are picked by how often
   they still beat the current best (prioritised fictitious self-play):
   the harder an opponent, the more games against it.
2. Acceptance. A candidate must beat the best (gate), AND must not do
   worse against the opponents the best finds hardest (guard): for each
   of them its win rate may drop by at most `guard_tol`.
3. Measurement. After every acceptance the new best is measured against
   the whole pool, so the picking stays honest.

Usage: python3 league.py --name NAME --best B.npz [--pool "a;b"] [--gens 8]
State: selfplay/<name>/state.json; checkpoints/<name>/; analysis/<name>_state.json.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import argparse
import glob
import json
import os
import time
import zlib

from duel import parse
from exploit import git_push
from model import Model
from play_lib import HERE, match_jobs, run_jobs, summarize
from train_v2 import train_model


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", required=True)
    ap.add_argument("--best", required=True)
    ap.add_argument("--pool", required=True, help="opponents separated by ; (duel.py syntax)")
    ap.add_argument("--gens", type=int, default=8)
    ap.add_argument("--self-games", type=int, default=2000)
    ap.add_argument("--league-games", type=int, default=2000)
    ap.add_argument("--measure-games", type=int, default=400)
    ap.add_argument("--gate-games", type=int, default=1000)
    ap.add_argument("--gate-thr", type=float, default=0.52)
    ap.add_argument("--gate-margin", type=float, default=0.02,
                    help="after the first gate games: clear pass above thr+margin, clear fail below thr-margin, "
                         "otherwise as many games again and the total decides")
    ap.add_argument("--guard-k", type=int, default=3)
    ap.add_argument("--guard-games", type=int, default=600)
    ap.add_argument("--guard-tol", type=float, default=0.03)
    ap.add_argument("--search", default="8,4,3,0", help="width,topk,dets,opp_width[+key=value...] of the AI")
    ap.add_argument("--margin-w", type=float, default=0.2)
    ap.add_argument("--boot", default="selfplay/loop2/g*/*.npz;selfplay/loop3/g*/*.npz;selfplay/hand/g*/*.npz;"
                                      "selfplay/pol/g*/*.npz")
    ap.add_argument("--max-files", type=int, default=1300,
                    help="train on the newest N game files only (all of them ran out of memory at ~1900)")
    ap.add_argument("--epochs", type=int, default=2)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--l2", type=float, default=1e-3)
    ap.add_argument("--temp", type=float, default=0.03)
    ap.add_argument("--explore-turns", type=int, default=3)
    ap.add_argument("--mull-eps", type=float, default=0.1)
    ap.add_argument("--alt-p", type=float, default=0.05, help="exploration: take the 2nd/3rd best plan")
    ap.add_argument("--hold-p", type=float, default=0.05, help="exploration: hold one playable card for a turn")
    ap.add_argument("--push", type=int, default=1)
    args = ap.parse_args()

    run = os.path.join(HERE, "selfplay", args.name)
    ckd = os.path.join(HERE, "checkpoints", args.name)
    os.makedirs(run, exist_ok=True)
    os.makedirs(ckd, exist_ok=True)
    state = os.path.join(run, "state.json")
    full = lambda p: p if os.path.isabs(p) else os.path.join(HERE, p)

    def log(msg):
        line = time.strftime("%H:%M:%S ") + msg
        print(line, flush=True)
        with open(os.path.join(run, "log.txt"), "a") as f:
            f.write(line + "\n")

    def me(path):
        return path + ":" + args.search

    def spec(agent, explore=False):
        s = parse(agent)
        if explore:
            s.update(temp=args.temp, explore_turns=args.explore_turns, mull_eps=args.mull_eps,
                     alt_p=args.alt_p, hold_p=args.hold_p)
        return s

    def save():
        json.dump(st, open(state + ".tmp", "w"), indent=1)
        os.replace(state + ".tmp", state)
        json.dump(st, open(os.path.join(HERE, "analysis", f"{args.name}_state.json"), "w"), indent=1)

    def measure(path, opps, n, seed, tag):
        """Win rate of `path` against each opponent (games recorded: league data)."""
        out = {}
        for j, o in enumerate(opps):
            jobs = match_jobs(spec(me(path)), spec(o), n, seed=seed + j, record=True,
                              out_prefix=os.path.join(run, tag, f"o{zlib.crc32(o.encode()):08x}"))
            out[o] = summarize(run_jobs(jobs))["win_a"]
        return out

    if os.path.exists(state):
        st = json.load(open(state))
        log(f"resume at generation {st['gen']}, best {st['best']}")
    else:
        st = {"gen": 0, "best": args.best, "pool": [p for p in args.pool.split(";") if p], "rates": {},
              "history": []}
        log(f"start: best {st['best']}, pool {len(st['pool'])}")
    if len(st["rates"]) < len(st["pool"]):
        todo = [o for o in st["pool"] if o not in st["rates"]]
        t = time.time()
        st["rates"].update(measure(st["best"], todo, args.measure_games, 8000 + 97 * st["gen"],
                                   f"m{st['gen']:02d}"))
        log("measured: " + ", ".join(f"{st['rates'][o]:.3f} {o}" for o in todo) + f" ({time.time() - t:.0f}s)")
        save()

    while st["gen"] < args.gens:
        gen = st["gen"]
        gdir = os.path.join(run, f"g{gen:02d}")
        t0 = time.time()
        # ------------------------------------------------ 1. games: self-play + prioritised league
        jobs = match_jobs(spec(me(st["best"]), True), spec(me(st["best"]), True), args.self_games,
                          seed=8100 + gen * 10, out_prefix=os.path.join(gdir, "self"), record=True)
        w = {o: max(0.05, 1 - st["rates"][o]) ** 2 for o in st["pool"]}
        tot = sum(w.values())
        alloc = {}
        for j, o in enumerate(sorted(st["pool"], key=lambda o: -w[o])):
            n = int(round(args.league_games * w[o] / tot / 2)) * 2
            if n >= 20:
                alloc[o] = n
                jobs += match_jobs(spec(me(st["best"]), True), spec(o), n, seed=8200 + gen * 50 + j,
                                   out_prefix=os.path.join(gdir, f"lg{j:02d}"), record=True)
        sp = summarize(run_jobs(jobs))
        log(f"gen {gen}: {sp['n']} games ({args.self_games} self-play; league "
            + ", ".join(f"{n} vs {o}" for o, n in alloc.items()) + f") ({time.time() - t0:.0f}s)")
        # ------------------------------------------------ 2. train a candidate from the best
        files = sorted(glob.glob(os.path.join(run, "*", "*.npz")))
        for pat in args.boot.split(";"):
            if pat:
                files += glob.glob(os.path.join(HERE, pat))
        if args.max_files and len(files) > args.max_files:
            files = sorted(files, key=os.path.getmtime)[-args.max_files:]
        t1 = time.time()
        m = Model.load(full(st["best"]))
        vloss = train_model(m, files, epochs=args.epochs, lr=args.lr, lr_min=args.lr / 10, seed=gen, l2=args.l2,
                            log=lambda x: log("   " + x), val_frac=0.125, keep_start=False,
                            margin_w=args.margin_w, val_only=run + os.sep)
        cand = f"checkpoints/{args.name}/cand_g{gen:02d}.npz"
        m.meta["gen"] = gen
        m.save(full(cand), val_loss=vloss, margin_w=args.margin_w)
        log(f"gen {gen}: trained on {len(files)} files, val {vloss} ({time.time() - t1:.0f}s)")
        # ------------------------------------------------ 3. gate against the best
        t2 = time.time()
        gj = match_jobs(spec(me(cand)), spec(me(st["best"])), args.gate_games, seed=8300 + gen,
                        out_prefix=os.path.join(gdir, "gate"), record=True)
        gs = summarize(run_jobs(gj))
        if abs(gs["win_a"] - args.gate_thr) < args.gate_margin:     # unclear: play as many again
            log(f"gen {gen}: gate {gs['win_a']:.3f} unclear, {args.gate_games} more games")
            gj += match_jobs(spec(me(cand)), spec(me(st["best"])), args.gate_games, seed=8350 + gen,
                             out_prefix=os.path.join(gdir, "gate2"), record=True)
            gs = summarize(run_jobs(gj))
        rec = {"gen": gen, "best_before": st["best"], "cand": cand, "alloc": alloc, "gate": gs,
               "val_loss": vloss}
        log(f"gen {gen}: gate {gs['win_a']:.3f} (ES {gs['by_side']['ES']:.2f}, RS {gs['by_side']['RS']:.2f}) "
            f"({time.time() - t2:.0f}s)")
        accept = gs["win_a"] >= args.gate_thr
        # ------------------------------------------------ 4. guard: the hardest opponents must not get worse
        if accept and args.guard_k > 0:
            hard = sorted(st["pool"], key=lambda o: st["rates"][o])[: args.guard_k]
            gr = measure(cand, hard, args.guard_games, 8400 + gen * 10, f"g{gen:02d}/guard")
            rec["guard"] = {o: {"cand": gr[o], "best": st["rates"][o]} for o in hard}
            bad = [o for o in hard if gr[o] < st["rates"][o] - args.guard_tol]
            log(f"gen {gen}: guard " + ", ".join(f"{gr[o]:.3f} (best {st['rates'][o]:.3f}) {o}" for o in hard)
                + (" -> FAIL" if bad else " -> ok"))
            accept = not bad
        rec["accept"] = accept
        if accept:
            best = f"checkpoints/{args.name}/best_g{gen:02d}.npz"
            os.replace(full(cand), full(best))
            st["pool"].append(me(st["best"]))
            st["best"] = best
            t3 = time.time()
            st["rates"] = measure(best, st["pool"], args.measure_games, 8500 + gen * 50, f"m{gen + 1:02d}")
            rec["rates_after"] = dict(st["rates"])
            log(f"gen {gen}: ACCEPT {best}; pool rates " + ", ".join(f"{v:.3f}" for v in st["rates"].values())
                + f" ({time.time() - t3:.0f}s)")
        else:
            log(f"gen {gen}: keep {st['best']}")
        st["history"].append(rec)
        st["gen"] = gen + 1
        save()
        if args.push:
            git_push(f"{args.name} generation {gen}: gate {gs['win_a']:.3f}"
                     + (", new best" if accept else ", best kept"),
                     [f"analysis/{args.name}_state.json"] + ([st["best"]] if accept else []), log)


if __name__ == "__main__":
    main()
