"""Self-play loop of the four-deck AI: one model for ES, RS, AE and AR in
any pairing (engine4, features4, Model4).

  python loop4.py --name four --gens 12

Generation 0 starts from nothing: games of the search with a hand-written
judgement (model4.heuristic_value), a net trained on them.
Each next generation:
  1. games: self-play of the best (with exploration) over all 16 pairings,
     and some games against older bests and the heuristic search;
  2. a candidate trained from the best on the newest game files;
  3. gate: candidate vs best over all pairings; accepted at 52% or more
     (as many games again when it is within 2 points of the threshold);
  4. benchmark: the best against the heuristic search (fixed yardstick),
     per deck and per pairing.
Restartable: selfplay/<name>/state.json; game files are kept per job.
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import time

from play4 import match_jobs, pairings, run_jobs, summarize
from model4 import Model4
from train4 import train

HERE = os.path.dirname(os.path.abspath(__file__))
HEUR = {"path": "heuristic"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="four")
    ap.add_argument("--gens", type=int, default=12)
    ap.add_argument("--workers", type=int, default=4, help="game-playing processes (one per CPU core is a good start)")
    ap.add_argument("--boot-games", type=int, default=3200)
    ap.add_argument("--self-games", type=int, default=2400)
    ap.add_argument("--pool-games", type=int, default=800)
    ap.add_argument("--gate-games", type=int, default=800)
    ap.add_argument("--bench-games", type=int, default=320)
    ap.add_argument("--champion", default="checkpoints/league1/best_g02.npz",
                    help="ES/RS model of the earlier loops: the best plays it in ES vs RS (yardstick)")
    ap.add_argument("--champ-games", type=int, default=200)
    ap.add_argument("--gate-thr", type=float, default=0.52)
    ap.add_argument("--gate-margin", type=float, default=0.02)
    ap.add_argument("--max-files", type=int, default=900)
    ap.add_argument("--epochs", type=int, default=3)
    ap.add_argument("--continue-cand", type=float, default=0.0,
                    help="when the last generation's candidate was kept with a gate score of at least this, the next "
                         "candidate goes on training from it instead of from the best (0: always from the best)")
    ap.add_argument("--soup", type=int, default=0,
                    help="once this many candidates have been kept since the last promotion, their weight average "
                         "(all fine-tuned from the same best) also plays the gate after each kept candidate; "
                         "0: never")
    ap.add_argument("--soup-max", type=int, default=8, help="the soup averages at most this many latest kept candidates")
    ap.add_argument("--lr", type=float, default=5e-4)
    ap.add_argument("--l2", type=float, default=1e-4,
                    help="weight penalty of the value fit; 1e-3 with 1 epoch stopped the gen-6 overfit (val 0.403 -> 0.397, human games 0.561 -> 0.554)")
    ap.add_argument("--search", default="8,4,3,0")
    ap.add_argument("--push", type=int, default=1)
    ap.add_argument("--heavy", default="",
                    help="deck pairings A-B played twice as often in self-play (unfavorable matchups, so the "
                         "underdog's rare wins are seen more), e.g. RS-AR,AR-RS,RS-AE,AE-RS")
    ap.add_argument("--heavy-from", type=int, default=0, help="first generation that uses --heavy")
    ap.add_argument("--champ-train", type=int, default=0,
                    help="games per generation of the best against the ES/RS champion (ES vs RS), kept as training "
                         "data: positions where the stronger ES/RS player acts")
    ap.add_argument("--champ-train-from", type=int, default=0, help="first generation that uses --champ-train")
    ap.add_argument("--champ-self", type=int, default=0,
                    help="games per generation of the ES/RS champion against itself (ES vs RS), kept as training "
                         "data: ES/RS positions as the stronger player plays them")
    ap.add_argument("--env-games", type=int, default=0,
                    help="games per generation of the best against itself with one of our four decks against an "
                         "environment deck (envdecks4: Steelsong, Bounce), kept as training data: decks of the "
                         "real-world field, not only the four")
    ap.add_argument("--env-from", type=int, default=0, help="first generation that uses --env-games")
    ap.add_argument("--focus", default="",
                    help="our decks for human play, e.g. AE,AR: from --focus-from on, self-play, the pool games and the "
                         "gate play only these decks against the --field decks (both seats), so the experience goes "
                         "to the matchups that are played against people")
    ap.add_argument("--field", default="RS:4,ES:3,AE:3,SS:2,BM:2,AR:1",
                    help="the opponents of --focus with weights (games in proportion): the share of each deck among "
                         "the opponents of human ranked play (analysis/human_meta.md)")
    ap.add_argument("--focus-from", type=int, default=0, help="first generation that uses --focus")
    ap.add_argument("--feat", default="4", help="4 (features4) or 4b (features4 + the cards by name)")
    ap.add_argument("--init", default="", help="the model the loop starts from (a features4 model is widened "
                                               "to 4b, the new inputs at zero)")
    ap.add_argument("--mull", default="", help="mulligan of the AI in every game: net (default), hand (mull_hand, "
                                               "refit every generation on all recorded mulligans)")
    ap.add_argument("--mull-eps", type=float, default=0.1, help="share of random mulligans in self-play (exploration)")
    ap.add_argument("--teacher", default=None,
                    help="an ES/RS model (features2) whose value of each recorded ES vs RS position is kept "
                         "as a second label (e.g. the ES/RS champion)")
    ap.add_argument("--teacher-w", type=float, default=0.5, help="weight of the teacher's value in those labels")
    ap.add_argument("--distil-epochs", type=int, default=0,
                    help="after training, epochs on the teacher-labelled positions only (label = the teacher's value)")
    ap.add_argument("--train-min-games", type=int, default=0,
                    help="no candidate is trained until the run has this many recorded games (a net with new inputs "
                         "learns the games by heart from a few thousand)")
    args = ap.parse_args()

    run = os.path.join(HERE, "selfplay", args.name)
    ckd = os.path.join(HERE, "checkpoints", args.name)
    os.makedirs(run, exist_ok=True)
    os.makedirs(ckd, exist_ok=True)
    state = os.path.join(run, "state.json")
    logf = os.path.join(run, "log.txt")

    def log(msg):
        line = time.strftime("%H:%M:%S ") + msg
        print(line, flush=True)
        with open(logf, "a") as f:
            f.write(line + "\n")

    w, k, d, o = (int(x) for x in args.search.split(","))

    def spec(path, explore=False):
        s = {"path": path, "width": w, "topk": k, "dets": d, "opp_width": o}
        if args.mull and path != "heuristic":
            s["mull_mode"] = args.mull
        if explore:
            s.update(temp=0.03, explore_turns=3, mull_eps=args.mull_eps, alt_p=0.05, hold_p=0.05)
        return s

    def feat_jobs(jobs):
        for j in jobs:
            j["feat"] = args.feat
            if args.teacher:
                j["teacher"] = args.teacher
        return jobs

    def rel(p):
        return os.path.relpath(p, HERE)

    def kept_since_promotion(st):
        """The candidates kept since the last promotion, oldest first (all trained from the current best)."""
        out = []
        for h in reversed(st["history"]):
            if h.get("accept") is not False:
                break
            c = os.path.join(ckd, f"cand_g{h['gen']:02d}.npz")
            if os.path.exists(c):
                out.append(rel(c))
        return out[::-1]

    def make_soup(paths, out, gen):
        """The weight average of models fine-tuned from one start (value and mulligan nets alike)."""
        import numpy as np
        ms = [Model4.load(p) for p in paths]
        m = ms[0].copy()
        m.net.set({k: np.mean([np.asarray(x.net.get()[k]) for x in ms], axis=0) for k in m.net.get()})
        m.mnet.set({k: np.mean([np.asarray(x.mnet.get()[k]) for x in ms], axis=0) for k in m.mnet.get()})
        m.meta.update(gen=gen, soup=[rel(p) for p in paths], val_loss=None, mull_val_loss=None)
        m.save(out)

    def focus_pairs(gen, four_only=False):
        """Pairings of --focus against --field, each in both seats, repeated by weight; None before --focus-from."""
        if not args.focus or gen < args.focus_from:
            return None
        from engine4 import SIDES as FOUR
        field = [(d, int(w)) for d, w in (x.split(":") for x in args.field.split(","))]
        out = []
        for x in args.focus.split(","):
            for o, w in field:
                if four_only and o not in FOUR:
                    continue
                out += [(x, o), (o, x)] * w
        return out

    def save_state(st):
        json.dump(st, open(state, "w"), indent=1)
        json.dump(st, open(os.path.join(HERE, "analysis", f"{args.name}_state.json"), "w"), indent=1)

    def push(msg, paths):
        if not args.push:
            return
        try:
            subprocess.run(["git", "add", "-f"] + paths, cwd=HERE, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-q", "-m", msg + "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\n"
                            "Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr"],
                           cwd=HERE, check=True, capture_output=True)
            for _ in range(4):
                r = subprocess.run(["git", "-c", "push.negotiate=true", "push", "-q", "origin", "HEAD:main"],
                                   cwd=HERE, capture_output=True)
                if r.returncode == 0:
                    break
                time.sleep(20)
        except subprocess.CalledProcessError as e:
            log(f"git: {e.stderr.decode()[:200] if e.stderr else e}")

    if os.path.exists(state):
        st = json.load(open(state))
        log(f"resume at generation {st['gen']}, best {st['best']}")
    else:
        st = {"gen": 0, "best": None, "pool": [], "history": []}
        if args.init:
            st["best"] = args.init
            st["pool"] = [args.init]
        log("start" + (f" from {args.init}" if args.init else ""))

    while st["gen"] < args.gens:
        gen = st["gen"]
        gdir = os.path.join(run, f"g{gen:02d}")
        t0 = time.time()
        # ------------------------------------------------ 1. games
        if st["best"] is None:
            boot = {"path": "heuristic", "width": 6, "topk": 3, "dets": 1, "opp_width": 0,
                    "temp": 0.05, "explore_turns": 4, "mull_eps": 0.3, "alt_p": 0.1, "hold_p": 0.05}
            jobs = match_jobs(boot, boot, args.boot_games, seed=9100 + gen, out_prefix=os.path.join(gdir, "boot"),
                              record=True)
            desc = f"{args.boot_games} heuristic-search games"
        else:
            heavy = [tuple(p.split("-")) for p in args.heavy.split(",") if p] if gen >= args.heavy_from else []
            fp = focus_pairs(gen)
            if fp:
                heavy = []
            jobs = match_jobs(spec(st["best"], True), spec(st["best"], True), args.self_games, seed=9100 + gen,
                              out_prefix=os.path.join(gdir, "self"), record=True,
                              pairs=fp or (pairings() + heavy if heavy else None))
            opps = [p for p in st["pool"] if p != st["best"]][-3:] + ["heuristic"]
            for j, op in enumerate(opps):
                jobs += match_jobs(spec(st["best"], True), spec(op), args.pool_games // len(opps),
                                   seed=9200 + gen * 10 + j, out_prefix=os.path.join(gdir, f"pool{j}"), record=True,
                                   pairs=focus_pairs(gen, four_only=True))
            desc = (f"{args.self_games} self-play" + (f" ({'/'.join('-'.join(p) for p in heavy)} twice as often)"
                                                       if heavy else "")
                    + (f" ({args.focus} against {args.field})" if fp else "") + f", {args.pool_games} vs " + ", ".join(opps))
            if args.champion and args.champ_train and gen >= args.champ_train_from:
                jobs += match_jobs(spec(st["best"], True), dict(spec(args.champion), kind="v2"), args.champ_train,
                                   seed=9400 + gen, out_prefix=os.path.join(gdir, "champtr"), record=True,
                                   pairs=[("ES", "RS"), ("RS", "ES")])
                desc += f", {args.champ_train} vs the ES/RS champion in ES vs RS"
            if args.env_games and gen >= args.env_from and not fp:
                import envdecks4
                from engine4 import SIDES as FOUR
                envp = [(x, e) for x in FOUR for e in envdecks4.SIDES]
                jobs += match_jobs(spec(st["best"], True), spec(st["best"], True), args.env_games,
                                   seed=9700 + gen, out_prefix=os.path.join(gdir, "env"), record=True, pairs=envp)
                desc += f", {args.env_games} with the environment decks"
            if args.champion and args.champ_self:
                ch = dict(spec(args.champion, True), kind="v2")
                ch.pop("mull_mode", None)
                jobs += match_jobs(ch, ch, args.champ_self, seed=9450 + gen, out_prefix=os.path.join(gdir, "champself"),
                                   record=True, pairs=[("ES", "RS"), ("RS", "ES")])
                desc += f", {args.champ_self} of the ES/RS champion against itself"
        feat_jobs(jobs)
        sp = summarize(run_jobs(jobs, workers=args.workers))
        log(f"gen {gen}: {sp['n']} games ({desc}) ({time.time() - t0:.0f}s)")
        if args.mull == "hand":
            # the opening-hand model learns again from every mulligan recorded so far
            # (this run's random ones included); the next games use it
            import mull_hand
            prm = mull_hand.fit(globs=("selfplay/four/*/*.json", os.path.join(run, "g*", "*.json")),
                                log=lambda x: log("   mulligan " + x))
            shutil.copy(mull_hand.PATH, os.path.join(ckd, f"mull_hand_g{gen:02d}.json"))
            mull_hand.report()
            log(f"gen {gen}: opening-hand model refit, held-out log-loss " +
                ", ".join(f"{sd} {p['stats']['val_logloss']:.4f}/{p['stats']['val_logloss_base']:.4f}"
                          for sd, p in prm.items()))
        # ------------------------------------------------ 2. train a candidate
        if args.train_min_games:
            n_games = 0
            for f in glob.glob(os.path.join(run, "g*", "*.json")):
                try:
                    n_games += json.load(open(f)).get("n", 0)
                except (OSError, ValueError):
                    pass
            if n_games < args.train_min_games:
                log(f"gen {gen}: {n_games} games recorded, training waits for {args.train_min_games}")
                st["history"].append({"gen": gen, "collect": n_games})
                st["gen"] = gen + 1
                save_state(st)
                continue
        t1 = time.time()
        files = sorted(glob.glob(os.path.join(run, "g*", "*.npz")), key=os.path.getmtime)[-args.max_files:]
        cand = os.path.join(ckd, f"cand_g{gen:02d}.npz")
        best = os.path.join(ckd, f"best_g{gen:02d}.npz")
        done = best if os.path.exists(best) else cand if os.path.exists(cand) else None
        if done:                     # a restart after training (or after the gate accepted): keep that net
            meta = Model4.load(done).meta
            vloss, mloss = meta.get("val_loss"), meta.get("mull_val_loss")
            cand = done
            log(f"gen {gen}: already trained, {rel(done)}, val {vloss}, mulligan val {mloss}")
        else:
            if st["best"] is None:
                m = Model4.new(seed=gen)
                ep, lr, keep = 8, 1e-3, False
            else:
                start = os.path.join(HERE, st["best"])
                prev = st["history"][-1] if st["history"] else {}
                prev_cand = os.path.join(ckd, f"cand_g{gen - 1:02d}.npz")
                if (args.continue_cand and prev.get("gen") == gen - 1 and prev.get("accept") is False
                        and prev.get("gate", {}).get("win_a", 0) >= args.continue_cand and os.path.exists(prev_cand)):
                    # a kept candidate about as strong as the best: the learning goes on from it, so that
                    # generations of training add up instead of each starting again from the same best
                    start = prev_cand
                    log(f"gen {gen}: training goes on from {rel(prev_cand)} (gate {prev['gate']['win_a']:.3f})")
                m = Model4.load(start)
                if args.feat == "4b" and m.feat.version != "4b":
                    from features4b import FEAT4B
                    m = m.widen(FEAT4B)
                ep, lr, keep = args.epochs, args.lr, False
            vloss, mloss = train(m, files, epochs=ep, lr=lr, lr_min=lr / 10, l2=args.l2, seed=gen, keep_start=keep,
                                 log=lambda x: log("   " + x), val_only=run + os.sep,
                                 teacher_w=args.teacher_w if args.teacher else 0.0,
                                 distil_epochs=args.distil_epochs if args.teacher else 0)
            m.meta["gen"] = gen
            m.save(cand, val_loss=vloss, mull_val_loss=mloss)
            log(f"gen {gen}: trained on {len(files)} files, val {vloss}, mulligan val {mloss} ({time.time() - t1:.0f}s)")
        # ------------------------------------------------ 3. gate
        t2 = time.time()
        ref = st["best"] or "heuristic"
        gp = focus_pairs(gen) if st["best"] else None
        gj = feat_jobs(match_jobs(spec(rel(cand)), spec(ref), args.gate_games, seed=9300 + gen,
                                  out_prefix=os.path.join(gdir, "gate"), record=True, pairs=gp))
        gs = summarize(run_jobs(gj, workers=args.workers))
        if abs(gs["win_a"] - args.gate_thr) < args.gate_margin:
            log(f"gen {gen}: gate {gs['win_a']:.3f} unclear, {args.gate_games} more games")
            gj += feat_jobs(match_jobs(spec(rel(cand)), spec(ref), args.gate_games, seed=9350 + gen,
                                       out_prefix=os.path.join(gdir, "gate2"), record=True, pairs=gp))
            gs = summarize(run_jobs(gj, workers=args.workers))
        accept = gs["win_a"] >= args.gate_thr
        log(f"gen {gen}: gate {gs['win_a']:.3f} vs {ref} by deck {gs['by_deck']} edge {gs.get('edge')} ({time.time() - t2:.0f}s)")
        if accept:
            if cand != best:
                os.replace(cand, best)
            st["best"] = rel(best)
            st["pool"].append(rel(best))
            log(f"gen {gen}: ACCEPT {st['best']}")
        else:
            log(f"gen {gen}: keep {st['best']}")
        # ------------------------------------------------ 3b. the kept candidates' weight average
        soup_gs = None
        if "kept" not in st:
            st["kept"] = kept_since_promotion(st)
        if not accept and st["best"]:
            st["kept"] = [k for k in st["kept"] if k != rel(cand)] + [rel(cand)]
        if not accept and args.soup and len(st["kept"]) >= args.soup:
            t5 = time.time()
            parts = st["kept"][-args.soup_max:]
            soup = os.path.join(ckd, f"soup_g{gen:02d}.npz")
            make_soup([os.path.join(HERE, p) for p in parts], soup, gen)
            sj = feat_jobs(match_jobs(spec(rel(soup)), spec(ref), args.gate_games, seed=9800 + gen,
                                      out_prefix=os.path.join(gdir, "soupgate"), pairs=gp))
            soup_gs = summarize(run_jobs(sj, workers=args.workers))
            if abs(soup_gs["win_a"] - args.gate_thr) < args.gate_margin:
                log(f"gen {gen}: soup gate {soup_gs['win_a']:.3f} unclear, {args.gate_games} more games")
                sj += feat_jobs(match_jobs(spec(rel(soup)), spec(ref), args.gate_games, seed=9850 + gen,
                                           out_prefix=os.path.join(gdir, "soupgate2"), pairs=gp))
                soup_gs = summarize(run_jobs(sj, workers=args.workers))
            soup_gs["parts"] = parts
            log(f"gen {gen}: soup of {len(parts)} kept candidates ({', '.join(os.path.basename(p) for p in parts)}) "
                f"gate {soup_gs['win_a']:.3f} vs {ref} by deck {soup_gs['by_deck']} edge {soup_gs.get('edge')} "
                f"({time.time() - t5:.0f}s)")
            if soup_gs["win_a"] >= args.gate_thr:
                os.replace(soup, best)
                accept = True
                st["best"] = rel(best)
                st["pool"].append(rel(best))
                log(f"gen {gen}: ACCEPT {st['best']} (the soup)")
        if accept:
            st["kept"] = []
        # ------------------------------------------------ 4. benchmark vs the heuristic search
        bench = None
        if accept and args.bench_games:
            t3 = time.time()
            bj = match_jobs(spec(st["best"]), spec("heuristic"), args.bench_games, seed=9500,
                            out_prefix=os.path.join(gdir, "bench"))
            bench = summarize(run_jobs(bj, workers=args.workers))
            log(f"gen {gen}: benchmark vs heuristic {bench['win_a']:.3f} by deck {bench['by_deck']} edge {bench.get('edge')} "
                f"({time.time() - t3:.0f}s)")
            if args.champion and args.champ_games:
                t4 = time.time()
                cj = match_jobs(spec(st["best"]), dict(spec(args.champion), kind="v2"), args.champ_games,
                                seed=9600, out_prefix=os.path.join(gdir, "champ"), pairs=[("ES", "RS"), ("RS", "ES")])
                ch = summarize(run_jobs(cj, workers=args.workers))
                bench["champion"] = ch
                log(f"gen {gen}: vs the ES/RS champion {args.champion} in ES vs RS: {ch['win_a']:.3f} "
                    f"by deck {ch['by_deck']} ({time.time() - t4:.0f}s)")
        st["history"].append({"gen": gen, "gate": gs, "accept": accept, "best": st["best"], "bench": bench,
                              "val": vloss, "mull_val": mloss, "files": len(files),
                              **({"soup": soup_gs} if soup_gs else {})})
        st["gen"] = gen + 1
        save_state(st)
        # a copy of the log as it stands: the live log keeps changing and stays out of git
        shutil.copyfile(logf, os.path.join(HERE, "analysis", f"{args.name}_log.txt"))
        push(f"four-deck loop generation {gen}: gate {gs['win_a']:.3f}" + (", new best" if accept else ", best kept"),
             [f"analysis/{args.name}_state.json", f"analysis/{args.name}_log.txt"] + ([st["best"]] if accept else []))
    log("done")


if __name__ == "__main__":
    main()
