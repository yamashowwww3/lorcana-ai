"""Batches of four-deck games between two agents, in parallel, restart-safe
(play_lib for engine4).

A spec describes one agent: {"path": "checkpoints/four/best_g00.npz" or
"heuristic", "width": 8, "topk": 4, "dets": 3, "opp_width": 0, "temp": 0,
"explore_turns": 0, "mull_eps": 0, "eps": 0, "alt_p": 0, "hold_p": 0}.
A job plays n games of one pairing: A with deck_a against B with deck_b,
first player alternating. Recorded: features4 of the position after each
decision (float16) with the game result, and the mulligans.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import gzip
import json
import os
import random
import time
from multiprocessing import Pool

import numpy as np

from engine4 import SIDES
from features4 import FEAT4
from model4 import HeuristicModel4, Model4
from search4 import SearchAgent4, play_game4

HERE = os.path.dirname(os.path.abspath(__file__))
SIDE_ID = {s: i for i, s in enumerate(SIDES)}
ENV_ID = {"SS": 4, "BM": 5}          # environment decks (envdecks4), recorded with these ids
_CACHE = {}

DEFAULT = {"width": 8, "topk": 4, "dets": 3, "opp_width": 0, "temp": 0.0, "explore_turns": 0,
           "mull_eps": 0.0, "eps": 0.0, "alt_p": 0.0, "hold_p": 0.0}


def get_model(path):
    if path == "heuristic":
        return HeuristicModel4()
    p = path if os.path.isabs(path) else os.path.join(HERE, path)
    if p not in _CACHE:
        _CACHE[p] = Model4.load(p)
    return _CACHE[p]


def make_agent(spec, rng):
    s = dict(DEFAULT)
    s.update(spec)
    if s.get("kind") == "v2":
        # an ES/RS model of the earlier loops (features2), for ES vs RS games only
        from model import Model
        from search2 import SearchAgent2
        p = s["path"] if os.path.isabs(s["path"]) else os.path.join(HERE, s["path"])
        if ("v2", p) not in _CACHE:
            _CACHE[("v2", p)] = Model.load(p)
        ag = SearchAgent2(_CACHE[("v2", p)], s["width"], s["topk"], s["dets"], opp_width=s["opp_width"],
                          eps=s["eps"], rng=rng, explore_turns=s["explore_turns"], temp=s["temp"],
                          mull_eps=s["mull_eps"], alt_p=s["alt_p"], hold_p=s["hold_p"])
        for k in ("draw_first", "use_prune"):
            if k in s:
                setattr(ag, k, s[k])
        return ag
    if s.get("kind") == "v2s4":
        # an ES/RS model of the earlier loops (features2) as the value of the four-deck
        # search agent (SearchAgent4): ES vs RS only (a check of the search apart from the net)
        from model import Model
        p = s["path"] if os.path.isabs(s["path"]) else os.path.join(HERE, s["path"])
        if ("v2", p) not in _CACHE:
            _CACHE[("v2", p)] = Model.load(p)
        m = _CACHE[("v2", p)]
    else:
        m = get_model(s["path"])
    ag = SearchAgent4(m, s["width"], s["topk"], s["dets"], opp_width=s["opp_width"], eps=s["eps"], rng=rng,
                      explore_turns=s["explore_turns"], temp=s["temp"], mull_eps=s["mull_eps"],
                      alt_p=s["alt_p"], hold_p=s["hold_p"])
    for k in ("mull_mode", "mull_k", "mull_top", "draw_first", "use_prune", "self_target", "human_lam"):
        if k in s:
            setattr(ag, k, s[k])
    if s.get("ink_keep"):
        ag.ink_keep = frozenset(s["ink_keep"])
    if s.get("muse_song_bonus"):
        ag.muse_song_bonus = float(s["muse_song_bonus"])
    return ag


def run_job(job):
    out = job.get("out")
    if out and os.path.exists(out + ".json"):
        return json.load(open(out + ".json"))
    rng = random.Random(job["seed"])
    da, db = job["deck_a"], job["deck_b"]
    if da not in SIDE_ID or db not in SIDE_ID:
        import envdecks4                     # practice opponents (Steelsong, Bounce)
        envdecks4.ensure(da, db)
    record = job.get("record", False)
    feat = FEAT4
    if job.get("feat") == "4b":              # features4 + the cards by name (features4b)
        from features4b import FEAT4B
        feat = FEAT4B
    keep_events = bool(out) and job.get("events", record)   # the move log of training games, for analysis
    teacher = None
    if record and job.get("teacher") and sorted([da, db]) == ["ES", "RS"]:
        # an ES/RS model of the earlier loops judges each recorded ES vs RS position:
        # a second label, steadier than the game's result (train4 --teacher-w)
        from model import Model
        tp = job["teacher"] if os.path.isabs(job["teacher"]) else os.path.join(HERE, job["teacher"])
        if ("v2", tp) not in _CACHE:
            _CACHE[("v2", tp)] = Model.load(tp)
        tm = _CACHE[("v2", tp)]

        def teacher(g, pi):
            return float(tm.values(g.P[pi].side, pi, [g])[0])
    games = []
    X, win, margin, turn, side, opp, first, T = [], [], [], [], [], [], [], []
    mulls, results = [], []
    wins_a = 0
    t0 = time.time()
    for i in range(job["n"]):
        a_seat = i % 2                       # A is player 0 in even games
        agents = [None, None]
        agents[a_seat] = make_agent(job["a"], rng)
        agents[1 - a_seat] = make_agent(job["b"], rng)
        decks = (da, db) if a_seat == 0 else (db, da)
        g, samples, mu = play_game4(agents, decks, seed=rng.random(), first=(i // 2) % 2,
                                    record=feat if record else None, events=keep_events, teacher=teacher)
        if g.winner is None:
            continue
        if keep_events:
            games.append({"decks": list(decks), "a_seat": a_seat, "first": g.first, "winner": g.winner,
                          "reason": g.win_reason, "turn": g.turn, "lore": [p.lore for p in g.P],
                          "events": g.events, "snaps": g.snaps})
        wins_a += g.winner == a_seat
        results.append((g.winner == a_seat, g.first == a_seat, g.turn, g.win_reason,
                        g.P[a_seat].lore, g.P[1 - a_seat].lore))
        for pi, p in enumerate(g.P):
            w = 1.0 if g.winner == pi else 0.0
            mg = p.lore - g.P[1 - pi].lore
            tv = g.teacher_vals[pi] if teacher is not None else [float("nan")] * len(samples[pi])
            T.extend(tv)
            for x in samples[pi]:
                X.append(x); win.append(w); margin.append(mg); turn.append(g.turn)
                side.append(SIDE_ID.get(p.side, ENV_ID.get(p.side, -1)))
                opp.append(SIDE_ID.get(g.P[1 - pi].side, ENV_ID.get(g.P[1 - pi].side, -1)))
                first.append(g.first == pi)
        for pi, lm, opening, v3 in mu:
            if len(lm) == 5:                 # an earlier ES/RS agent: (side, hand, put, first, rnd)
                lm = (lm[0], g.P[1 - pi].side) + tuple(lm[1:])
            s_me, s_op, hand, put, fst, rnd = lm
            mulls.append((s_me, s_op, hand, put, fst, 1.0 if g.winner == pi else 0.0, rnd, opening, v3))
    res = {"a": job["a"], "b": job["b"], "deck_a": da, "deck_b": db, "n": len(results), "wins_a": wins_a,
           "sec": round(time.time() - t0, 1)}
    if out:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if record:
            np.savez_compressed(out + ".tmp.npz",
                                X=np.asarray(X, np.float16).reshape(-1, feat.dim),
                                win=np.asarray(win, np.float32), margin=np.asarray(margin, np.float32),
                                turn=np.asarray(turn, np.int16), side=np.asarray(side, np.int8),
                                opp=np.asarray(opp, np.int8), first=np.asarray(first, np.int8),
                                **({"T": np.asarray(T, np.float32)} if teacher is not None else {}))
            os.replace(out + ".tmp.npz", out + ".npz")
        if keep_events:
            with gzip.open(out + ".ev.tmp", "wt") as f:
                json.dump({"a": job["a"], "b": job["b"], "games": games}, f)
            os.replace(out + ".ev.tmp", out + ".ev.json.gz")
        json.dump({**res, "results": results, "mulls": mulls}, open(out + ".tmp", "w"))
        os.replace(out + ".tmp", out + ".json")
    return res


def run_jobs(jobs, workers=4, log=None):
    with Pool(workers) as pool:
        res = []
        for r in pool.imap_unordered(run_job, jobs):
            res.append(r)
            if log:
                log(r)
    return res


def pairings(decks=SIDES):
    return [(a, b) for a in decks for b in decks]


def match_jobs(spec_a, spec_b, n, seed, out_prefix=None, record=False, chunk=10, pairs=None):
    """A against B over all pairings (16 with the four decks, mirrors
    included): n games in all, as even as possible, seats and first player
    alternating."""
    pairs = pairs or pairings()
    per = max(2, n // len(pairs))
    per += per % 2
    jobs, k = [], 0
    for da, db in pairs:
        left = per
        while left > 0:
            m = min(chunk, left)
            jobs.append({"a": spec_a, "b": spec_b, "deck_a": da, "deck_b": db, "n": m,
                         "seed": seed * 1000 + k, "record": record,
                         "out": f"{out_prefix}_{k:03d}" if out_prefix else None})
            left -= m
            k += 1
    return jobs


def summarize(results):
    """Win rate of A overall, per deck of A, and per pairing."""
    n = sum(r["n"] for r in results)
    w = sum(r["wins_a"] for r in results)
    by_deck, by_pair = {}, {}
    for r in results:
        d = by_deck.setdefault(r["deck_a"], [0, 0])
        d[0] += r["wins_a"]; d[1] += r["n"]
        p = by_pair.setdefault(f"{r['deck_a']}-{r['deck_b']}", [0, 0])
        p[0] += r["wins_a"]; p[1] += r["n"]
    rate = {k: v[0] / v[1] for k, v in by_pair.items() if v[1]}
    # by_deck mixes model strength with how good the deck is in its matchups. edge
    # cancels the matchup: for each deck D, the mean over opponents E of the two
    # seatings A-as-D vs B-as-E and A-as-E vs B-as-D (the mirror counts once).
    edge = {}
    for d in by_deck:
        vals = [(rate[f"{d}-{e}"] + rate[f"{e}-{d}"]) / 2 for e in by_deck
                if f"{d}-{e}" in rate and f"{e}-{d}" in rate]
        if vals:
            edge[d] = round(sum(vals) / len(vals), 3)
    return {"n": n, "win_a": w / n if n else None,
            "by_deck": {k: round(v[0] / v[1], 3) for k, v in by_deck.items() if v[1]},
            "edge": edge,
            "by_pair": {k: round(v, 3) for k, v in rate.items()}}
