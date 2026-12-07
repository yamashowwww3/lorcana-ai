#!/bin/bash
# Third loop: the second loop's best (best_g04) keeps improving, now with a
# fixed train/validation split (see train_v2.train_model) so that every
# generation really trains. Version-2 net only, all games so far as data.
# Restartable: alphaloop2 resumes from selfplay/loop3/state.json and the
# duels already in analysis/duels.jsonl are not played again.
cd "$(dirname "$0")"
python3 alphaloop2.py --name loop3 --gens 7 --games 2000 --gate-thr 0.52 --window 99 --epochs 2 --teacher "" \
  --boot "selfplay/rr/*.npz,selfplay/loop/g*/*.npz,selfplay/loop2/g*/*.npz" \
  --best checkpoints/loop2/best_g04.npz --trainees checkpoints/loop2/best_g04.npz \
  --league "checkpoints/model_s10000.npz,checkpoints/loop/best_g01.npz,checkpoints/loop2/best_g00.npz,checkpoints/loop2/best_g04.npz" \
  >> selfplay/loop3.out 2>&1 || { echo "$(date -u '+%m-%d %H:%M:%S') LOOP3 FAILED" >> selfplay/pipeline.log; exit 1; }
B=$(python3 -c "import json; print(json.load(open('selfplay/loop3/state.json'))['best'])")
echo "$(date -u '+%m-%d %H:%M:%S') loop3 best $B" >> selfplay/pipeline.log
have() { python3 -c "import json,sys; a,b,n=sys.argv[1:4]; sys.exit(0 if any(d['a']==a and d['b']==b and d['n']>=int(n)*0.95 for d in map(json.loads,open('analysis/duels.jsonl'))) else 1)" "$1" "$2" "$3"; }
duel() { have "$1" "$2" "$3" || python3 duel.py "$1" "$2" "$3" >> selfplay/loop3.out 2>&1; }
if [ "$B" != "checkpoints/loop2/best_g04.npz" ]; then
  duel $B:8,4,3,0 checkpoints/loop2/best_g04.npz:8,4,3,0 1000
  duel $B:8,4,3,0 checkpoints/model_s10000.npz:8,4,3,0 1000
fi
git add -f analysis/duels.jsonl analysis/loop3_state.json
git commit -q -m "Third loop finished: final duels

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr"
for i in 1 2 3 4; do git -c push.negotiate=true push -u origin main && break; sleep $((2**i)); done
echo "$(date -u '+%m-%d %H:%M:%S') LOOP3 DONE" >> selfplay/pipeline.log
