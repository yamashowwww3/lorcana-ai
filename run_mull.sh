#!/bin/bash
# #15 Mulligan by paired experiment, after league 1, with league 1's best AI.
# collect (2000 hands x 6 choices x 8 rollouts) -> fit new mulligan nets ->
# duel: best with the new mulligan nets vs best (2000 games, 2000 more if unclear).
# Restartable.
cd "$(dirname "$0")"
L=selfplay/pipeline.log
log() { echo "$(date -u '+%m-%d %H:%M:%S') $*" >> $L; }
until grep -q "league1: DONE" $L 2>/dev/null; do sleep 30; done
B=$(python3 -c "import json; print(json.load(open('selfplay/league1/state.json'))['best'])")
grep -q "mull: start" $L || log "mull: start with $B"
python3 mull_pair.py collect $B selfplay/mullpair --samples 2000 >> selfplay/mull.out 2>&1 || { log "mull: COLLECT FAILED"; exit 1; }
[ -f checkpoints/exp/mull_pair.npz ] || python3 mull_pair.py fit $B selfplay/mullpair checkpoints/exp/mull_pair.npz >> selfplay/mull.out 2>&1 || { log "mull: FIT FAILED"; exit 1; }
log "mull: fitted"
python3 duel.py checkpoints/exp/mull_pair.npz:8,4,3,0 $B:8,4,3,0 2000 >> selfplay/mull.out 2>&1
W=$(tail -1 selfplay/mull.out | python3 -c "import json,sys; print(json.loads(sys.stdin.read())['win_a'])")
if python3 -c "import sys; w=float(sys.argv[1]); sys.exit(0 if 0.50<=w<0.52 else 1)" "$W"; then
  python3 duel.py checkpoints/exp/mull_pair.npz:8,4,3,0 $B:8,4,3,0 2000 --seed 78 >> selfplay/mull.out 2>&1
fi
git add -f analysis/duels.jsonl analysis/mull_pair_fit.json checkpoints/exp/mull_pair.npz
git commit -q -m "Mulligan by paired experiment: fit and duel

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr"
for i in 1 2 3 4; do git -c push.negotiate=true push -u origin main -q && break; sleep $((2**i)); done
log "mull: DONE"
