#!/bin/bash
# How far does more search at play time go? (the third loop is paused for it)
cd "$(dirname "$0")"
B=checkpoints/loop2/best_g04.npz
python3 duel.py $B:12,6,6,0 $B:8,4,3,0 400 --seed 78
python3 duel.py $B:16,8,8,0 $B:12,6,6,0 400
python3 duel.py $B:12,6,6,0 checkpoints/model_s10000.npz:8,4,3,0 400
echo "$(date -u '+%m-%d %H:%M:%S') SEARCH EVAL DONE" >> selfplay/pipeline.log
nohup ./run_loop3.sh > /dev/null 2>&1 &
