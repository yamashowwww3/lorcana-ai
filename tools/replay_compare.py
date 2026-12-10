"""Human play vs the advisor, turn by turn, on duels.ink replays of the four decks.

A replay (GET https://duels.ink/api/replay/<id>, gzip JSON) holds the recording player's
view at the start (baseSnapshot) and one JSON patch per action (frames). Applying the
patches rebuilds the state before every action. At the first action of each of the
recording player's turns, the advisor plans the turn; the plan is compared with what the
player did in that turn: which card went to the inkwell, which cards were played, which
characters quested and which challenged (cards the player held / had on the board at the
start of the turn only: cards drawn during the turn cannot be compared).

The replays and the export are other players' data: they stay outside the repository.
Only aggregate counts are written (analysis/human_vs_ai_play.md and .json).

usage: python3 tools/replay_compare.py REPLAY_DIR EXPORT.json [search 4,2,2,0] [max_games] [workers]
"""
import copy, glob, gzip, json, os, re, sys
from collections import Counter, defaultdict
from multiprocessing import Pool

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "duels")); sys.path.insert(0, ROOT)

MAIN = {"PLAY_CARD", "ADD_TO_INK", "QUEST", "ATTACK", "ACTIVATE_ABILITY", "MOVE_TO_LOCATION"}
LOGS = {"CARD_PLAYED": "play", "CARD_INKED": "ink", "CARD_QUEST": "quest", "CARD_ATTACK": "challenge",
        "ABILITY_ACTIVATED": "act", "CARD_MOVED": "move"}
AI_OP = {"インク": "ink", "プレイ": "play", "歌う": "play", "合唱": "play", "シフト": "play",
         "プレイ（別コスト）": "play", "クエスト": "quest", "チャレンジ": "challenge", "起動": "act", "移動": "move"}
ID = re.compile(r"^\d+-\d+$")
PRINT = re.compile(r"^\d+[A-Z]*-[A-Z]*\d*-\d+$|^\d+-\d+$")
MIN_OVERLAP = 0.65


# ------------------------------------------------------------------ JSON patch
def _tok(path):
    return [t.replace("~1", "/").replace("~0", "~") for t in path.lstrip("/").split("/")] if path else []


def apply_patch(doc, patch):
    for p in patch:
        toks = _tok(p["path"])
        if not toks:
            doc = copy.deepcopy(p.get("value"))
            continue
        par = doc
        for t in toks[:-1]:
            par = par[int(t)] if isinstance(par, list) else par[t]
        last, op = toks[-1], p["op"]
        if op in ("move", "copy"):
            src = doc
            for t in _tok(p["from"])[:-1]:
                src = src[int(t)] if isinstance(src, list) else src[t]
            f = _tok(p["from"])[-1]
            val = src[int(f)] if isinstance(src, list) else src[f]
            if op == "move":
                if isinstance(src, list):
                    src.pop(int(f))
                else:
                    del src[f]
            op, p = "add", {"value": copy.deepcopy(val)}
        if isinstance(par, list):
            if op == "add":
                par.append(p["value"]) if last == "-" else par.insert(int(last), p["value"])
            elif op == "remove":
                par.pop(int(last))
            else:
                par[int(last)] = p["value"]
        else:
            if op == "remove":
                par.pop(last, None)
            else:
                par[last] = p["value"]
    return doc


def live_form(state, opp_inks):
    """The replay's card dicts carry the card id as "id"; the converter reads definitionId."""
    st = json.loads(json.dumps(state))

    def walk(x):
        if isinstance(x, dict):
            # promo and special prints carry ids like "3-D23-3" or "9-P3-5": any id beside a card name counts
            i = x.get("id")
            if isinstance(i, str) and ((ID.match(i) and "instanceId" in x) or (PRINT.match(i) and "fullName" in x)):
                x["definitionId"] = x["id"]
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(st)
    if opp_inks:
        st["mulliganInks"] = {**(st.get("mulliganInks") or {}), "opponentInks": [c.lower() for c in opp_inks]}
    st["pendingPrompts"] = []
    return st


# ------------------------------------------------------------------ one game
def deck_side(decklist):
    from kamishow_mulligan import DECKN, ekey
    c = Counter(k for k in (ekey(i) for i in decklist) if k)
    ov = {s: sum(min(n, DECKN[s][k]) for k, n in c.items()) / 60 for s in ("ES", "RS", "AE", "AR")}
    best = max(ov, key=ov.get)
    return best if ov[best] >= MIN_OVERLAP else None


def turns_of(d):
    """[(turn, seat, state before its first action, [(kind, keys)], hand keys, board keys)]."""
    import convert as C
    me = d["perspective"]
    st = copy.deepcopy(d["baseSnapshot"])
    out, cur, prev, bad = [], None, 0, False
    for fr in d["frames"]:
        at = fr["actionType"].split(":")[0]
        logs = d["logs"][prev:fr.get("logCountAfter", prev)]
        prev = fr.get("logCountAfter", prev)
        if fr.get("player") == me and at in MAIN:
            key = fr.get("turnNumber")
            if cur is None or cur["turn"] != key:
                if cur is not None:
                    out.append(cur)
                cur = {"turn": key, "state": copy.deepcopy(st), "acts": [], "undo": False}
        if cur is not None and at in ("FREE_UNDO", "UNDO_CHOICE") and fr.get("turnNumber") == cur["turn"]:
            cur["undo"] = True
        try:
            st = apply_patch(st, fr["patch"])
        except (KeyError, IndexError, TypeError, ValueError):
            bad = True
            break
        if cur is not None and fr.get("player") == me and at in MAIN and fr.get("turnNumber") == cur["turn"]:
            for l in logs:
                kind = LOGS.get(l.get("type"))
                if kind and l.get("player") in (me, None):
                    refs = [C.card_key(c["id"], c.get("name")) for c in l.get("cardRefs") or []]
                    if kind == "challenge" and "|" in l.get("message", ""):
                        continue            # the damage line repeats the challenge
                    cur["acts"].append((kind, tuple(refs[:2] if kind in ("challenge", "move") else refs[:1])))
    if cur is not None:
        out.append(cur)
    return [t for t in out if not t["undo"]], bad


def ai_plan(A, state, side):
    a = A.advise(state)
    if a.get("kind") != "turn":
        return None, a.get("kind")
    if a.get("my_side") != side:        # a variant list read as another deck: not comparable
        return None, "variant"
    acts = []
    for s in a["steps"]:
        kind = AI_OP.get(s.get("op"))
        if not kind:
            continue
        if kind == "challenge":
            acts.append((kind, (s.get("cardKey"), s.get("targetKey"))))
        elif kind == "move":
            acts.append((kind, (s.get("cardKey"), s.get("locationKey"))))
        else:
            acts.append((kind, (s.get("cardKey"),)))
    return acts, a.get("win_estimate")


def game_rows(args):
    path, opp_inks, search = args
    import advisor
    d = json.loads(gzip.decompress(open(path, "rb").read()))
    side = deck_side(d.get("decklist") or [])
    if side is None:
        return None
    A = advisor.Advisor(search, seed=0)
    ts, bad = turns_of(d)
    rows = []
    for t in ts:
        st = live_form(t["state"], opp_inks)
        mp = st.get("myPlayer") or {}
        try:
            import convert as C
            hand = Counter(C.card_key(c.get("id"), c.get("fullName")) for c in mp.get("hand") or [])
            board = Counter(C.card_key(c.get("id"), c.get("fullName")) for c in mp.get("field") or [])
            plan, win = ai_plan(A, st, side)
        except Exception as e:                          # a state the converter cannot read
            rows.append({"side": side, "turn": t["turn"], "error": type(e).__name__, "msg": str(e)[:80],
                         "where": __import__("traceback").format_exc().strip().splitlines()[-3][:160]})
            continue
        if plan is None:
            rows.append({"side": side, "turn": t["turn"], "skip": win})
            continue
        rows.append({"side": side, "turn": t["turn"], "first": st.get("firstPlayer") == d["perspective"],
                     "won": d.get("winner") == d["perspective"], "win_est": win,
                     "hand": dict(hand), "board": dict(board), "human": t["acts"], "ai": plan})
    return {"side": side, "bad": bad, "rows": rows}


# ------------------------------------------------------------------ comparison
def compare(rows):
    import convert as C
    agg = {s: defaultdict(Counter) for s in ("ES", "RS", "AE", "AR")}
    for r in rows:
        if "error" in r:
            agg[r["side"]]["n"]["error"] += 1
            continue
        if "skip" in r:
            agg[r["side"]]["n"]["skip_" + str(r["skip"])] += 1
            continue
        a = agg[r["side"]]
        a["n"]["turns"] += 1
        hand, board = Counter(r["hand"]), Counter(r["board"])
        H = defaultdict(list); M = defaultdict(list)
        for k, x in r["human"]:
            H[k].append(tuple(x))
        for k, x in r["ai"]:
            M[k].append(tuple(x))
        # ink: what went to the inkwell (only cards in hand at the start of the turn)
        hi = [x[0] for x in H["ink"] if hand[x[0]]][:1]
        mi = [x[0] for x in M["ink"] if hand[x[0]]][:1]
        if hi or mi:
            a["n"]["ink_turns"] += 1
            if hi == mi:
                a["n"]["ink_same"] += 1
            elif hi and mi:
                a["ink_pair"][(hi[0], mi[0])] += 1
                a["ink_human"][hi[0]] += 1; a["ink_ai"][mi[0]] += 1
            elif hi:
                a["n"]["ink_only_human"] += 1
            else:
                a["n"]["ink_only_ai"] += 1
        # plays from the starting hand (multisets)
        hp = Counter(x[0] for x in H["play"] if hand[x[0]])
        mp = Counter(x[0] for x in M["play"] if hand[x[0]])
        hp = Counter({k: min(n, hand[k]) for k, n in hp.items()}); mp = Counter({k: min(n, hand[k]) for k, n in mp.items()})
        if hp or mp:
            a["n"]["play_turns"] += 1
            a["n"]["play_same"] += hp == mp
            for k, n in (hp - mp).items():
                a["play_only_human"][k] += n
            for k, n in (mp - hp).items():
                a["play_only_ai"][k] += n
            for k, n in (hp & mp).items():
                a["play_both"][k] += n
        # characters on the board at the start: quest, challenge or neither
        for k, n in board.items():
            hq = sum(1 for x in H["quest"] if x[0] == k); mq = sum(1 for x in M["quest"] if x[0] == k)
            hc = sum(1 for x in H["challenge"] if x[0] == k); mc = sum(1 for x in M["challenge"] if x[0] == k)
            for i in range(n):
                hu = "quest" if i < hq else "challenge" if i < hq + hc else "rest"
                ai = "quest" if i < mq else "challenge" if i < mq + mc else "rest"
                a["use"][(hu, ai)] += 1
                if hu != ai:
                    a["use_card"][(k, hu, ai)] += 1
        for x in H["challenge"]:
            if board[x[0]]:
                a["chal_target_human"][x[1]] += 1
        for x in M["challenge"]:
            if board[x[0]]:
                a["chal_target_ai"][x[1]] += 1
        same = (hi == mi) and hp == mp and sorted(x for x in H["quest"] if board[x[0]]) == \
            sorted(x for x in M["quest"] if board[x[0]]) and sorted(x for x in H["challenge"] if board[x[0]]) == \
            sorted(x for x in M["challenge"] if board[x[0]])
        a["n"]["turn_same"] += same
        a["n"]["won_turns" if r["won"] else "lost_turns"] += 1
        a["n"]["turn_same_won" if r["won"] else "turn_same_lost"] += same
    return agg


def report(agg, games, out_md, out_json):
    import convert as C
    def jp(k):
        if not k:
            return "なし"
        try:
            return C.jp(k)
        except KeyError:            # a proxy card (a card outside the four decks)
            import proxy4
            cid = k[3:] if k.startswith("px:") else k
            return (proxy4.db().get(cid) or {}).get("n", k) + "（代理）"
    L = ["# 人間のプレイとAIの推奨（ターン単位の比較）", "",
         f"kamishow エクスポートの13人のランク戦のうち、4デッキ（デッキリストの重なり{int(MIN_OVERLAP * 100)}%以上）の"
         "リプレイを1手ずつ復元し、各ターンの最初の行動の直前でアドバイザーにそのターンを計画させ、実際の行動と比べた。"
         "比べるのはターン開始時に手札にあった札・場にいたキャラだけ（ターン中に引いた札は比べられない）。", "",
         "| デッキ | 試合 | ターン | ターン全体が一致 | インク一致 | プレイ一致 | 読めなかった局面 |", "|---|---|---|---|---|---|---|"]
    J = {}
    for s in ("ES", "RS", "AE", "AR"):
        n = agg[s]["n"]
        if not n["turns"]:
            continue
        pct = lambda a, b: f"{100 * a / b:.0f}%" if b else "-"
        L.append(f"| {s} | {games.get(s, 0)} | {n['turns']} | {pct(n['turn_same'], n['turns'])} | "
                 f"{pct(n['ink_same'], n['ink_turns'])} | {pct(n['play_same'], n['play_turns'])} | {n['error']} |")
        J[s] = {k: (dict(v) if not isinstance(next(iter(v), None), tuple) else {"|".join(map(str, kk)): c for kk, c in v.items()})
                for k, v in agg[s].items()}
    for s in ("ES", "RS", "AE", "AR"):
        a = agg[s]
        if not a["n"]["turns"]:
            continue
        L += ["", f"## {s}", "", "### インクに置いた札（人間 → AIならこれ）", ""]
        L += [f"- {jp(h)} → {jp(m)}: {c}" for (h, m), c in a["ink_pair"].most_common(10)]
        L += ["", "### 人間だけがプレイした札 / AIだけがプレイを勧めた札（開始時の手札から）", "",
              "| 札 | 人間だけ | AIだけ | 両方 |", "|---|---|---|---|"]
        ks = set(a["play_only_human"]) | set(a["play_only_ai"])
        for k in sorted(ks, key=lambda k: -(a["play_only_human"][k] + a["play_only_ai"][k]))[:15]:
            L.append(f"| {jp(k)} | {a['play_only_human'][k]} | {a['play_only_ai'][k]} | {a['play_both'][k]} |")
        u = a["use"]
        L += ["", "### 場のキャラの使い方（人間 × AI）", "", "| 人間＼AI | クエスト | チャレンジ | 何もしない |", "|---|---|---|---|"]
        name = {"quest": "クエスト", "challenge": "チャレンジ", "rest": "何もしない"}
        for h in ("quest", "challenge", "rest"):
            L.append(f"| {name[h]} | " + " | ".join(str(u[(h, m)]) for m in ("quest", "challenge", "rest")) + " |")
        L += ["", "使い方が分かれたキャラ（多い順）:", ""]
        L += [f"- {jp(k)}: 人間 {name[h]} / AI {name[m]}: {c}" for (k, h, m), c in a["use_card"].most_common(10)]
    open(out_md, "w", encoding="utf-8").write("\n".join(L) + "\n")
    json.dump(J, open(out_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1, default=str)


def _job(args):
    try:
        return args[0], game_rows(args)
    except Exception:           # noqa: BLE001  a replay the rebuild cannot read
        return args[0], None


def main():
    rdir, export = sys.argv[1], sys.argv[2]
    search = sys.argv[3] if len(sys.argv) > 3 else "4,2,2,0"
    limit = int(sys.argv[4]) if len(sys.argv) > 4 else 10 ** 9
    workers = int(sys.argv[5]) if len(sys.argv) > 5 else 1
    ex = json.load(open(export, encoding="utf-8"))
    inks = {}
    for v in ex["details"].values():
        x = v["data"]
        rid = x["replay"]["url"].rsplit("/", 1)[-1]
        inks[rid] = x.get("opponent_deck_colors") or x.get("opp_deck_colors")
    files = sorted(glob.glob(os.path.join(rdir, "*.json.gz")))[:limit]
    # finished games go to a cache (one JSON line each, outside the repository): a restart skips them
    cache = sys.argv[6] if len(sys.argv) > 6 else os.path.join(rdir, "..", "replay_compare_cache.jsonl")
    done = {}
    if os.path.exists(cache):
        for line in open(cache, encoding="utf-8"):
            try:
                x = json.loads(line)
                done[x["file"]] = x["res"]
            except ValueError:
                pass
    rows, games = [], Counter()

    def add(res):
        if res:
            games[res["side"]] += 1
            rows.extend(res["rows"])
    for f in files:
        if os.path.basename(f) in done:
            add(done[os.path.basename(f)])
    jobs = [(f, inks.get(os.path.basename(f)[:-8]), search) for f in files if os.path.basename(f) not in done]
    print("cached", len(done), "to do", len(jobs), flush=True)
    out_md = os.path.join(ROOT, "analysis", "human_vs_ai_play.md")
    out_json = os.path.join(ROOT, "analysis", "human_vs_ai_play.json")
    with Pool(workers) as pool, open(cache, "a", encoding="utf-8") as cf:
        for i, (f, res) in enumerate(pool.imap_unordered(_job, jobs)):
            cf.write(json.dumps({"file": os.path.basename(f), "res": res}, ensure_ascii=False) + "\n"); cf.flush()
            add(res)
            if i % 20 == 0:             # interim reports beside the cache (outside the repository)
                print(i, "/", len(jobs), dict(games), flush=True)
                report(compare(rows), games, cache + ".md", cache + ".json")
    report(compare(rows), games, out_md, out_json)
    print("done", dict(games), len(rows))


if __name__ == "__main__":
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    main()
