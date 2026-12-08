#!/bin/bash
# After round 1: the current best against strong players with other personalities.
cd "$(dirname "$0")"
until grep -q "round1: DONE\|round1: EXPLOIT FAILED" selfplay/pipeline.log 2>/dev/null; do sleep 30; done
python3 bench.py checkpoints/loop3/best_g04.npz:8,4,3,0 --tag final_g04_styled --pool styled --n 400 > selfplay/bench/final_g04_styled.out 2>&1
git add -f analysis/duels.jsonl analysis/bench_*.json
git commit -q -m "Benchmark of the current best against strong styled players

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_014zUV1i576qoKxDTsQ2MPbr"
for i in 1 2 3 4; do git -c push.negotiate=true push -u origin main -q && break; sleep $((2**i)); done
echo "$(date -u '+%m-%d %H:%M:%S') round1b: DONE" >> selfplay/pipeline.log
