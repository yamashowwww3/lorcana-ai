"""Pool every final-AI ES-vs-RS game (selfplay/pol, selfplay/hand, analysis/raw_final):
ES win rate, first-player split. Writes analysis/final_pooled.json."""
import json, glob, math, gzip, pickle, os
os.chdir('/home/user/lorcana-ai')
rows = []  # (winner, first, turn)
for d in ['selfplay/pol/g00', 'selfplay/hand/g00']:
    for f in glob.glob(d + '/self_*.json'):
        for w, first, *rest in json.load(open(f))['results']:
            rows.append((w, first, d))
for f in sorted(glob.glob('analysis/raw_final/*.pkl.gz')):
    for g in pickle.load(gzip.open(f)):
        rows.append((g['winner'], g['first'], 'raw_final'))
from collections import Counter
print(Counter(r[2] for r in rows))
n = len(rows); e = sum(r[0] == 'ES' for r in rows); p = e / n
ci = 1.96 * math.sqrt(p * (1 - p) / n)
esf = [r[0] == 'ES' for r in rows if r[1] == 'ES']; rsf = [r[0] == 'ES' for r in rows if r[1] == 'RS']
fp = sum(r[0] == r[1] for r in rows) / n
out = {"n": n, "es_win": p, "ci95": ci, "es_win_es_first": [len(esf), sum(esf) / len(esf)], "es_win_rs_first": [len(rsf), sum(rsf) / len(rsf)], "first_player_win": fp,
       "by_source": {s: [sum(1 for r in rows if r[2] == s), sum(r[0] == 'ES' for r in rows if r[2] == s) / sum(1 for r in rows if r[2] == s)] for s in set(r[2] for r in rows)}}
print(json.dumps(out, indent=1))
json.dump(out, open('analysis/final_pooled.json', 'w'), indent=1)
