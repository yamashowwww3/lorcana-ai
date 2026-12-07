#!/bin/bash
# Final evaluation of the second loop's best (best_g04, old mulligan net),
# and two quick tries: mulligan refitted on random mulligans only, and the
# last candidate's ES net with best_g04's RS net. Restartable: duel results
# already in analysis/duels.jsonl are not played again.
cd "$(dirname "$0")"
B=checkpoints/loop2/best_g04.npz
have() { python3 -c "import json,sys; a,b,n=sys.argv[1:4]; sys.exit(0 if any(d['a']==a and d['b']==b and d['n']>=int(n)*0.95 for d in map(json.loads,open('analysis/duels.jsonl'))) else 1)" "$1" "$2" "$3"; }
duel() { have "$1" "$2" "$3" || python3 duel.py "$1" "$2" "$3"; }
duel $B:8,4,3,0 checkpoints/model_s10000.npz:8,4,3,0 1000
duel $B:12,6,6,0 $B:8,4,3,0 400
duel $B:8,4,3,0 checkpoints/model_final.npz:8,4,3,0 400
[ -f checkpoints/model_loop2_mullrnd.npz ] || python3 mull_fit2.py $B checkpoints/model_loop2_mullrnd.npz "selfplay/loop*/g*/*.json" --random-only
duel checkpoints/model_loop2_mullrnd.npz:8,4,3,0 $B:8,4,3,0 600
[ -f checkpoints/model_loop2_hybrid.npz ] || python3 hybrid.py checkpoints/model_loop2_hybrid.npz checkpoints/loop2/cand_g07_t1.npz $B
duel checkpoints/model_loop2_hybrid.npz:8,4,3,0 $B:8,4,3,0 1000
echo "$(date -u '+%m-%d %H:%M:%S') FINAL EVAL DONE" >> selfplay/pipeline.log
