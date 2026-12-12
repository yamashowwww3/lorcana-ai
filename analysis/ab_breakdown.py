"""An A/B (ab_play.py) broken down by pairing and by who went first, with 95% intervals,
to see where a change helps or hurts (a change neutral overall may matter in one matchup).

  py analysis/ab_breakdown.py <tag> [<tag> ...]      (reads selfplay/ab/<tag>/*.json)

Each row: games, A's win rate, its 95% interval half-width, and a mark when the interval
leaves 50% (+ / -). Many rows are compared at once, so a single mark is a lead to test
with more games in that pairing, not a result."""
import glob
import json
import math
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def ci(w, n):
    if not n:
        return None, None
    p = w / n
    return p, 1.96 * math.sqrt(max(p * (1 - p), 1e-9) / n)


def row(name, w, n):
    p, h = ci(w, n)
    if p is None:
        return f"{name:<14} {n:>6}"
    mark = "+" if p - h > 0.5 else "-" if p + h < 0.5 else " "
    return f"{name:<14} {n:>6}  {p:6.1%} ±{h:5.1%} {mark}"


def main():
    for tag in sys.argv[1:]:
        by_pair, by_first, total = {}, {}, [0, 0]
        for f in glob.glob(os.path.join(ROOT, "selfplay", "ab", tag, "*.json")):
            try:
                j = json.load(open(f))
            except ValueError:
                continue
            pair = f"{j['deck_a']}-{j['deck_b']}"
            for r in j.get("results", []):
                won, a_first = bool(r[0]), bool(r[1])
                for d, k in ((by_pair, pair), (by_first, "A先攻" if a_first else "A後攻")):
                    x = d.setdefault(k, [0, 0])
                    x[0] += won
                    x[1] += 1
                total[0] += won
                total[1] += 1
        print(f"== {tag}  (A の勝率)")
        print(row("全体", *total))
        for k in sorted(by_first):
            print(row(k, *by_first[k]))
        # one pairing's rate mixes the change with the decks' matchup (A as AE against B as AR);
        # D-E and E-D together cancel the matchup: A's edge in that matchup, both seats
        print("-- 対面（両側を合わせて相性を打ち消した A の勝率）")
        done = set()
        for k in sorted(by_pair):
            d, e = k.split("-")
            m = "-".join(sorted((d, e)))
            if m in done:
                continue
            done.add(m)
            x = by_pair.get(f"{d}-{e}", [0, 0])
            y = by_pair.get(f"{e}-{d}", [0, 0]) if d != e else [0, 0]
            print(row(m, x[0] + y[0], x[1] + y[1]))


if __name__ == "__main__":
    main()
