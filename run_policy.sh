#!/bin/bash
# Policy net: collect the search's choices, train, then test it in the search.
# Restartable (finished jobs and duels are skipped).
cd "$(dirname "$0")"
B=checkpoints/loop3/best_g04.npz
P=checkpoints/model_policy.npz
log() { echo "$(date -u '+%m-%d %H:%M:%S') $*" >> selfplay/pipeline.log; }
python3 collect_policy.py $B 3000 selfplay/pol/g00 >> selfplay/policy.out 2>&1 || { log "POLICY FAILED (collect)"; exit 1; }
log "policy: 3000 games collected"
[ -f $P ] || python3 policy.py $B $P "selfplay/pol/g00/*.npz" --epochs 4 >> selfplay/policy.out 2>&1 || { log "POLICY FAILED (train)"; exit 1; }
log "policy: trained"
have() { python3 -c "import json,sys; a,b,n=sys.argv[1:4]; sys.exit(0 if any(d['a']==a and d['b']==b and d['n']>=int(n)*0.95 for d in map(json.loads,open('analysis/duels.jsonl'))) else 1)" "$1" "$2" "$3"; }
duel() { have "$1" "$2" "$3" || python3 duel.py "$1" "$2" "$3" >> selfplay/policy.out 2>&1; }
duel $P:8,4,3,0,0,1 $B:8,4,3,0 600
duel $P:8,4,3,0,0.01,0 $B:8,4,3,0 600
duel $P:8,4,3,0,0.03,0 $B:8,4,3,0 600
duel $P:policy $P:greedy 400
git add -f analysis/duels.jsonl analysis/policy_train.json $P
git commit -q -m "Policy net: trained on the search's choices and tested in the search

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr"
for i in 1 2 3 4; do git -c push.negotiate=true push -u origin main && break; sleep $((2**i)); done
log "POLICY DONE"
