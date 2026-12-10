"""Replay every saved duels.ink log through the advisor and list the states it could not answer.

Run it after changing the advisor or checkpoints/current4.txt:  python3 tools/replay_advisor.py [search]
"""
import glob, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "duels")); sys.path.insert(0, ROOT)
import advisor

search = sys.argv[1] if len(sys.argv) > 1 else "4,2,2,0"
bad = n = 0
for f in sorted(glob.glob(os.path.join(ROOT, "duels", "logs", "*.jsonl"))):
    A = advisor.Advisor(search)
    for line in open(f, encoding="utf-8"):
        st = json.loads(line)["state"]
        a = A.advise(st)
        n += 1
        if a["kind"] == "error" or a.get("answer") == "manual" or "対応外" in a.get("say", ""):
            bad += 1
            print("NOT ANSWERED", os.path.basename(f)[:12], st.get("turnNumber"), a.get("kind"), a.get("say", "")[:120])
print("states", n, "not answered", bad)
