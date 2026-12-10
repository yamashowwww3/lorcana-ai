"""How fast this machine plays the loop's games: python3 tools/speed_test.py [workers] [games]

Plays the current best against itself with the loop's search (8,4,3,0) on all 16 deck pairings
and prints games per hour. Run it while nothing else heavy is running, and compare the number
with the cloud session's (analysis/handoff_pc.md).
"""
import os, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); os.chdir(ROOT)
from play4 import match_jobs, run_jobs

if __name__ == "__main__":
    workers = int(sys.argv[1]) if len(sys.argv) > 1 else (os.cpu_count() or 4)
    n = int(sys.argv[2]) if len(sys.argv) > 2 else max(64, 16 * workers)
    spec = {"path": "checkpoints/fourb/best_g03.npz", "width": 8, "topk": 4, "dets": 3, "opp_width": 0,
            "mull_mode": "hand"}
    jobs = match_jobs(spec, spec, n, seed=4242, chunk=2)
    t = time.time()
    res = run_jobs(jobs, workers=workers)
    dt = time.time() - t
    games = sum(r["n"] for r in res)
    print(f"{games} games in {dt:.0f}s with {workers} workers: {games / dt * 3600:.0f} games per hour "
          f"(cores {os.cpu_count()})")
