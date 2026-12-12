"""Where the engine and duels.ink disagree, found from the game logs.

For every logged turn advice, the state it was given is turned into an engine
game, the advice's steps are played on it one by one, and the boards after
each step are compared with the next logged state of the same turn (what
duels.ink showed after those steps were played on screen). The closest one is
kept; anything left over is a disagreement: a card the engine banishes and the
game keeps, damage, exerted, lore, a location...

Only public things are compared (the board and lore), not hands or decks,
which change by draws.

  py analysis/mismatch_scan.py [duels/logs/<game>.jsonl ...]   (default: every log)
"""
import ast
import glob
import json
import os
import sys
from collections import Counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "duels"))

import convert as C  # noqa: E402


def sig(g, pm):
    out = {}
    for side, pi in (("me", pm), ("opp", 1 - pm)):
        p = g.P[pi]
        locs = {c.uid: c.key for c in p.locs}
        out[side + ".lore"] = p.lore
        out[side + ".ink"] = (p.ink, p.ink_ready)     # inkwell size, ready ink (Fishbone Quill's ink...)
        out[side + ".chars"] = Counter(
            (c.key, c.damage, c.exerted, locs.get(c.loc) if getattr(c, "loc", None) is not None else None)
            for c in p.chars)
        out[side + ".locs"] = Counter((c.key, c.damage) for c in p.locs)
        out[side + ".items"] = Counter(c.key for c in p.items)
    return out


def diff(a, b):
    d = []
    for k in a:
        if a[k] == b[k]:
            continue
        if isinstance(a[k], Counter):
            extra, miss = a[k] - b[k], b[k] - a[k]
            if extra:
                d.append(f"{k}: engine only {dict(extra)}")
            if miss:
                d.append(f"{k}: game only {dict(miss)}")
        else:
            d.append(f"{k}: engine {a[k]} / game {b[k]}")
    return d


def size(d):
    return len(d)


def scan(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except ValueError:
                pass
    found = []
    for k in range(len(rows) - 1):
        a, s0, s1 = rows[k]["advice"], rows[k]["state"], rows[k + 1]["state"]
        if a.get("kind") != "turn" or not a.get("steps"):
            continue
        if s1.get("turnNumber") != s0.get("turnNumber") or s1.get("id") != s0.get("id"):
            continue
        if s1.get("prompts"):      # mid-choice: the board may not be settled yet
            continue
        # still my turn on both (the turn number stays when the opponent's turn starts: their
        # characters ready, end-of-turn effects add lore, and that is not the advice's doing)
        if s0.get("currentPlayer") != s0.get("viewingAs") or s1.get("currentPlayer") != s1.get("viewingAs"):
            continue
        try:
            c0 = C.to_engine(s0, seed=0)
            c1 = C.to_engine(s1, seed=0)
        except Exception as e:   # noqa: BLE001
            found.append({"row": k, "error": f"convert: {e}"})
            continue
        g, pm = c0.g, c0.me
        target = sig(c1.g, c1.me)
        best = (diff(sig(g, pm), target), 0)
        played = []
        for n, stp in enumerate(a["steps"][: a.get("do_now") or len(a["steps"])], 1):
            eng = stp.get("engine")
            if not eng or stp.get("op") in ("ターン終了",):
                break
            try:
                g.step(ast.literal_eval(eng))
            except Exception as e:   # noqa: BLE001
                played.append(f"{stp.get('text')} -> engine refused: {e}")
                break
            played.append(stp.get("text"))
            d = diff(sig(g, pm), target)
            if size(d) <= size(best[0]):
                best = (d, n)
        if best[0]:
            found.append({"row": k, "turn": s0.get("turnNumber"), "steps": played[: best[1]],
                          "win": a.get("win_estimate"), "diff": best[0]})
    return found


def main():
    paths = sys.argv[1:] or sorted(glob.glob(os.path.join(ROOT, "duels", "logs", "*.jsonl")))
    paths = [p for p in paths if not os.path.basename(p).startswith("fake")]
    total = 0
    for p in paths:
        f = scan(p)
        if not f:
            continue
        total += len(f)
        print("==", os.path.basename(p))
        for x in f:
            print(json.dumps(x, ensure_ascii=False))
    print("disagreements:", total, "in", len(paths), "logs")


if __name__ == "__main__":
    main()
