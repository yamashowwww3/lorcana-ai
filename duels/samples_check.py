"""Check recorded duels.ink states against the engine.

  python duels/samples_check.py duels/samples/game1.jsonl [more files]

Input lines: WebSocket messages (one JSON per line; `game_update` ones
are used), raw `game` objects, or MCP log lines (duels/logs/*.jsonl).
For each state where it is my main phase, the engine's legal moves are
compared with duels.ink's availableActions (convert.check). Also lists
the fields seen on cards and players, to fix the field names marked
"unverified" in convert.py.
"""
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import convert as C  # noqa: E402


def states(path):
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if isinstance(m, dict) and m.get("type") == "game_update" and isinstance(m.get("game"), dict):
            yield m["game"]
        elif isinstance(m, dict) and isinstance(m.get("data"), dict) and m["data"].get("type") == "game_update":
            yield m["data"]["game"]
        elif isinstance(m, dict) and "state" in m and "advice" in m:
            yield m["state"]
        elif isinstance(m, dict) and ("myPlayer" in m or m.get("v") == 1):
            yield m


def main():
    card_keys, player_keys, game_keys = Counter(), Counter(), Counter()
    n = n_main = n_bad = 0
    problems = Counter()
    for path in sys.argv[1:]:
        for g in states(path):
            n += 1
            if "myPlayer" in g:
                game_keys.update(g.keys())
                for who in ("myPlayer", "opponent"):
                    p = g.get(who) or {}
                    player_keys.update(p.keys())
                    for z in ("field", "items", "hand", "discard"):
                        for c in p.get(z) or []:
                            if isinstance(c, dict):
                                card_keys.update(c.keys())
            try:
                msgs = C.check(g)
            except C.UnsupportedCard as e:
                problems[f"unsupported card: {e}"] += 1
                continue
            except Exception as e:   # noqa: BLE001
                problems[f"{type(e).__name__}: {e}"] += 1
                continue
            st = C.compact(g)
            if st.get("status") == "playing" and st.get("currentPlayer") == st.get("viewingAs") and not st.get("prompts"):
                n_main += 1
            if msgs:
                n_bad += 1
                for m in msgs:
                    problems[m] += 1
    if os.environ.get("LORCANA_SAVE_IDS"):
        C.save_learned()
    print(f"{n} states, {n_main} in my main phase, {n_bad} with differences")
    for m, k in problems.most_common(40):
        print(f"  {k:4d}  {m}")
    print("game fields:", sorted(game_keys))
    print("player fields:", sorted(player_keys))
    print("card fields:", sorted(card_keys))


if __name__ == "__main__":
    main()
