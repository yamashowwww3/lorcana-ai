"""Play batches of games between two agents, in parallel, restart-safe.

A spec describes one agent:
    {"path": "checkpoints/model_s10000.npz", "width": 8, "topk": 4, "dets": 3,
     "opp_width": 0, "temp": 0.0, "explore_turns": 0, "mull_eps": 0.0, "eps": 0.0}
A job plays `n` games, agent A on `side_a`, first player alternating, and
(optionally) records training data: version-2 features of the position after
each decision, for both sides, with the game result; and the mulligans.
Each job writes its own file, so a crashed run resumes where it stopped.
"""
import blas1  # noqa: F401  (one BLAS thread per process; must come before numpy)
import json
import os
import random
import time
from multiprocessing import Pool

import numpy as np

from agent import FEAT
from features2 import FEAT2
from model import Model
from search2 import OnePlyAgent, SearchAgent2, play_game2

HERE = os.path.dirname(os.path.abspath(__file__))
_CACHE = {}


class _BothFeatures:
    """Records the position with both feature versions, so nets of either
    kind can be trained on the same games."""

    def __init__(self, side):
        self.f2, self.f1 = FEAT2[side], FEAT[side]

    def __call__(self, g, pi):
        return self.f2(g, pi), self.f1(g, pi)


BOTH = {s: _BothFeatures(s) for s in ("ES", "RS")}

DEFAULT = {"width": 8, "topk": 4, "dets": 3, "opp_width": 0, "temp": 0.0,
           "explore_turns": 0, "mull_eps": 0.0, "eps": 0.0, "prior": 0.0, "opp_policy": False,
           "hand": None, "redraw": False, "alt_p": 0.0, "hold_p": 0.0}


def get_model(path):
    p = path if os.path.isabs(path) else os.path.join(HERE, path)
    if p not in _CACHE:
        _CACHE[p] = Model.load(p)
    return _CACHE[p]


def get_hand_model(path):
    from hand import HandModel
    p = path if os.path.isabs(path) else os.path.join(HERE, path)
    if p not in _CACHE:
        _CACHE[p] = HandModel.load(p)
    return _CACHE[p]


def make_agent(spec, rng):
    s = dict(DEFAULT)
    s.update(spec)
    m = get_model(s["path"])
    if s.get("kind") == "heuristic":        # hand-written 1-ply baseline
        from agent import HeuristicAgent
        return HeuristicAgent(rng)
    if s.get("style"):                      # search with a hand-written style of judging (styles.py)
        from styles import StyleModel
        key = ("style", s["style"], s["path"])
        if key not in _CACHE:
            _CACHE[key] = StyleModel(s["style"], m)
        m = _CACHE[key]
    if s.get("kind") == "oneply":           # no search: policy net (or value net) 1-ply
        return OnePlyAgent(m, use_policy=s.get("use_policy", True))
    om = get_model(s["opp_path"]) if s.get("opp_path") else None
    # hand: None (uniform re-deal), "known", "oracle", or a hand model file (hand reading)
    hand, hm = s["hand"], None
    if hand not in (None, "known", "oracle"):
        hm = get_hand_model(hand)
        hand = "known"
    return SearchAgent2(m, s["width"], s["topk"], s["dets"], opp_width=s["opp_width"], eps=s["eps"],
                        rng=rng, explore_turns=s["explore_turns"], temp=s["temp"], mull_eps=s["mull_eps"],
                        opp_model=om, prior=s["prior"], opp_policy=bool(s["opp_policy"]),
                        hand=hand, hand_model=hm, redraw=bool(s["redraw"]),
                        alt_p=s["alt_p"], hold_p=s["hold_p"])


def run_job(job):
    out = job.get("out")
    if out and os.path.exists(out + ".json"):
        return json.load(open(out + ".json"))
    rng = random.Random(job["seed"])
    side_a = job["side_a"]
    side_b = "RS" if side_a == "ES" else "ES"
    record = job.get("record", False)
    teacher = get_model(job["teacher"]) if job.get("teacher") else None
    data = {s: {"X": [], "X1": [], "win": [], "margin": [], "turn": [], "tv": [], "P": [], "H": []}
            for s in ("ES", "RS")}
    pol = bool(job.get("policy"))
    rec_hand = None
    if job.get("hand"):
        from hand import record as rec_hand
    mulls, results = [], []
    wins_a = 0
    t0 = time.time()
    for i in range(job["n"]):
        ag = {side_a: make_agent(job["a"], rng), side_b: make_agent(job["b"], rng)}
        g, samples, mu = play_game2(ag, seed=rng.random(), first=i % 2,
                                    record_feat=BOTH if record else None,
                                    teacher=teacher, record_policy=FEAT2 if pol else None,
                                    record_hand=rec_hand)
        if g.winner is None:
            continue
        wside = g.P[g.winner].side
        wins_a += wside == side_a
        results.append((wside, g.P[g.first].side, g.turn, g.win_reason, g.P[0].lore, g.P[1].lore))
        for pi, p in enumerate(g.P):
            win = 1.0 if g.winner == pi else 0.0
            margin = p.lore - g.P[1 - pi].lore
            d = data[p.side]
            for x in samples[p.side]:
                d["X"].append(x[0]); d["X1"].append(x[1]); d["win"].append(win); d["margin"].append(margin); d["turn"].append(g.turn)
            if teacher is not None:
                d["tv"].extend(samples["tv_" + p.side])
            d["P"].extend(samples["P_" + p.side])
            d["H"].extend(samples["H_" + p.side])
        for (side, hand, put, first, rnd) in mu:
            mulls.append((side, hand, put, first, 1.0 if wside == side else 0.0, rnd))
    res = {"a": job["a"], "b": job["b"], "side_a": side_a, "n": len(results), "wins_a": wins_a,
           "sec": round(time.time() - t0, 1)}
    if out:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        if record:
            arrs = {}
            for s in ("ES", "RS"):
                d = data[s]
                arrs["X_" + s] = np.asarray(d["X"], np.float16).reshape(-1, FEAT2[s].dim)
                arrs["X1_" + s] = np.asarray(d["X1"], np.float16).reshape(-1, FEAT[s].dim)
                arrs["win_" + s] = np.asarray(d["win"], np.float32)
                arrs["margin_" + s] = np.asarray(d["margin"], np.float32)
                arrs["turn_" + s] = np.asarray(d["turn"], np.int16)
                if teacher is not None:
                    arrs["tv_" + s] = np.asarray(d["tv"], np.float32)
                if pol:
                    P = d["P"]
                    arrs["P_X_" + s] = (np.concatenate([r for r, _ in P]) if P
                                        else np.zeros((0, FEAT2[s].dim), np.float16))
                    arrs["P_off_" + s] = np.concatenate([[0], np.cumsum([len(r) for r, _ in P])]).astype(np.int32)
                    arrs["P_y_" + s] = np.asarray([y for _, y in P], np.int16)
                if rec_hand is not None:
                    from hand import HFEAT
                    H = d["H"]
                    n = HFEAT[s].n
                    arrs["H_X_" + s] = np.asarray([x for x, _, _ in H], np.float16).reshape(-1, HFEAT[s].dim)
                    arrs["H_u_" + s] = np.asarray([u for _, u, _ in H], np.int8).reshape(-1, n)
                    arrs["H_y_" + s] = np.asarray([y for _, _, y in H], np.int8).reshape(-1, n)
            np.savez_compressed(out + ".tmp.npz", **arrs)
            os.replace(out + ".tmp.npz", out + ".npz")
        json.dump({**res, "results": results, "mulls": mulls}, open(out + ".tmp", "w"))
        os.replace(out + ".tmp", out + ".json")
    return res


def run_jobs(jobs, workers=4, log=None):
    """Runs jobs in parallel; returns their summaries in job order."""
    with Pool(workers) as pool:
        res = []
        for r in pool.imap(run_job, jobs):
            res.append(r)
            if log:
                log(r)
    return res


def match_jobs(spec_a, spec_b, n, seed, out_prefix=None, record=False, chunk=50):
    """Balanced match: A plays each side n/2 times, first/second alternating."""
    jobs = []
    k = 0
    for side_a in ("ES", "RS"):
        left = n // 2
        while left > 0:
            m = min(chunk, left)
            jobs.append({"a": spec_a, "b": spec_b, "side_a": side_a, "n": m, "seed": seed * 1000 + k,
                         "record": record, "out": f"{out_prefix}_{k:03d}" if out_prefix else None})
            left -= m
            k += 1
    return jobs


def summarize(results):
    """Win rate of A overall and per side."""
    n = sum(r["n"] for r in results)
    w = sum(r["wins_a"] for r in results)
    per = {}
    for s in ("ES", "RS"):
        ns = sum(r["n"] for r in results if r["side_a"] == s)
        ws = sum(r["wins_a"] for r in results if r["side_a"] == s)
        per[s] = ws / ns if ns else None
    return {"n": n, "win_a": w / n if n else None, "by_side": per}
