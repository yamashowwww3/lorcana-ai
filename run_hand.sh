#!/bin/bash
# Hand reading: collect data, oracle ceiling, train, duels. Restartable.
cd "$(dirname "$0")"
L=selfplay/hand.out
B=checkpoints/loop3/best_g04.npz
S=8,4,3,0
echo "$(date +%m-%d\ %T) collect" >> $L
python3 collect_hand.py $B 4000 selfplay/hand/g00 >> $L 2>&1 || { echo "COLLECT FAILED" >> $L; exit 1; }
echo "$(date +%m-%d\ %T) oracle and known duels" >> $L
grep -q '"a": "'$B:$S@oracle'"' analysis/duels.jsonl || python3 duel.py $B:$S@oracle $B:$S 1000 --seed 81 >> $L 2>&1
grep -q '"a": "'$B:$S@known'"' analysis/duels.jsonl || python3 duel.py $B:$S@known $B:$S 2000 --seed 82 >> $L 2>&1
echo "$(date +%m-%d\ %T) train" >> $L
[ -f checkpoints/hand_model.npz ] || python3 hand.py checkpoints/hand_model.npz "selfplay/hand/g00/*.npz" >> $L 2>&1 || { echo "TRAIN FAILED" >> $L; exit 1; }
echo "$(date +%m-%d\ %T) hand-model duel" >> $L
grep -q '"a": "'$B:$S@checkpoints/hand_model.npz'"' analysis/duels.jsonl || python3 duel.py $B:$S@checkpoints/hand_model.npz $B:$S 2000 --seed 83 >> $L 2>&1
echo "$(date +%m-%d\ %T) HAND DONE" >> $L
