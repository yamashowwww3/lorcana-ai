#!/bin/bash
# Round 1 of the "real strength" work (after the benchmark of the current best):
#  1. pure-win labels vs the usual labels (same start, data and epochs)
#  2. draw-robust plan evaluation (redraw) vs the usual search
#  3. an exploiter trained only against the current best
# Restartable: finished duels (in analysis/duels.jsonl) are not played again.
cd "$(dirname "$0")"
L=selfplay/pipeline.log
log() { echo "$(date -u '+%m-%d %H:%M:%S') $*" >> $L; }
have() { python3 -c "import json,sys; a,b,n=sys.argv[1:4]; sys.exit(0 if any(d['a']==a and d['b']==b and d['n']>=int(n)*0.95 for d in map(json.loads,open('analysis/duels.jsonl'))) else 1)" "$1" "$2" "$3"; }
duel() { have "$1" "$2" "$3" || python3 duel.py "$1" "$2" "$3" >> selfplay/round1.out 2>&1; }
push() {
  git add -f analysis/duels.jsonl analysis/bench_*.json "$@" 2>/dev/null
  git commit -q -m "$MSG

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr"
  for i in 1 2 3 4; do git -c push.negotiate=true push -u origin main -q && break; sleep $((2**i)); done
}
B=checkpoints/loop3/best_g04.npz
while pgrep -f "bench.py $B" > /dev/null; do sleep 20; done
while pgrep -f "retrain.py" > /dev/null; do sleep 20; done
log "round1: start"
duel checkpoints/exp/ctrl_m02.npz:8,4,3,0 $B:8,4,3,0 1000
duel checkpoints/exp/pure_m00.npz:8,4,3,0 $B:8,4,3,0 1000
duel checkpoints/exp/pure_m00.npz:8,4,3,0 checkpoints/exp/ctrl_m02.npz:8,4,3,0 1000
duel "$B:8,4,3,0+redraw=1" $B:8,4,3,0 1000
log "round1: duels done"
MSG="Round 1 duels: pure-win labels, draw-robust search" push checkpoints/exp/ctrl_m02.npz checkpoints/exp/pure_m00.npz
python3 exploit.py --target $B --name exploit1 --gens 5 --games 3000 --gate-games 1000 >> selfplay/exploit1.out 2>&1 \
  || { log "round1: EXPLOIT FAILED"; exit 1; }
log "round1: DONE"
