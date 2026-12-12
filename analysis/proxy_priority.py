"""Which stand-in cards (outside the four decks) matter most: weighted by the
meta decks' share (data/meta, proxy4.meta_decks) and by how often they showed
up on the opponent's side in the duels.ink logs (Bot games included).

  py analysis/proxy_priority.py [--top 40]

Prints: weight (share x copies), meta decks with it, duels games it was seen
in, key, English name, its pseudo text (what the value net reads)."""
import argparse
import collections
import glob
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "duels"))
import proxy4 as P  # noqa: E402

try:
    import envdecks4
    ENV_IDS = dict(envdecks4.ID_OF)          # engine key -> duels.ink id (cards played with their effects)
except ImportError:
    ENV_IDS = {}


def seen_in_logs():
    seen = collections.Counter()
    for f in glob.glob(os.path.join(ROOT, "duels", "logs", "*.jsonl")):
        if os.path.basename(f) == "fake.jsonl":
            continue
        ids = set()
        for line in open(f, encoding="utf-8"):
            s = json.loads(line).get("state") or {}
            for zone in ("field", "discard"):
                for c in (s.get("opp") or {}).get(zone, []):
                    d = c.get("d") if isinstance(c, dict) else c
                    if d:
                        ids.add(d)
        for d in ids:
            k = P.key_of(d)
            if k and P.outside(k):
                seen[k] += 1
    return seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top", type=int, default=40)
    args = ap.parse_args()
    w, decks = collections.Counter(), collections.Counter()
    for x in P.meta_decks():
        sh = x.get("share") or 0
        for k, n in P.deck_counts(x["side"]).items():
            if P.outside(k):
                w[k] += sh * n
                decks[k] += 1
    seen = seen_in_logs()
    # the environment decks' cards (envdecks4) already have their effects: only stand-ins are left
    keys = sorted((k for k in set(w) | set(seen) if k.startswith("px:")), key=lambda k: (-(w[k] + 0.02 * seen[k])))
    db = P.db()
    for k in keys[: args.top]:
        cid = k.split(":", 1)[1] if k.startswith("px:") else ENV_IDS.get(k)
        d = db.get(cid, {}) if cid else {}
        print(f"{w[k]:6.2f} decks{decks[k]:3d} seen{seen[k]:2d} {k:16s} {d.get('n', '')} "
              f"[{d.get('t', '')} {d.get('c', '')}] {(d.get('x') or '').replace(chr(10), ' ')[:300]}")


if __name__ == "__main__":
    main()
