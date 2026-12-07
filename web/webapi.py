"""Bridge between the play page (browser, Pyodide) and the engine/AI.

All functions return JSON strings. The human never sees hidden
information: the AI's hand and both deck orders stay inside the engine,
and the AI itself only reads what it could see (search2 re-deals the
human's hand when it thinks).
"""
import json
import random

import numpy as np

from agent import MLP, MULL_DIM, SIDES
from engine import DEFS, Game
from model import FEATS, Model
from search2 import SearchAgent2

SHORT = {
    "diablo_spy": "スパイ", "ursula_dec": "アースラ騙し屋", "diablo_servant": "石使いの召使い",
    "toulouse": "トゥルーズ", "ancient_ways": "昔ながら", "touch_sky": "TOUCH THE SKY",
    "ursula_all": "アースラ七つの海", "max_goof": "マックス", "huntsman": "兵士",
    "diablo_herald": "忠実なる使い魔", "pete": "ピート", "malicious": "俺は悪党",
    "raging_fire": "熱い心", "storm": "風よ吹け", "muses": "ミューズ", "elinor": "エリノア",
    "paradise": "パラダイスの滝",
    "orb": "生命の宝球", "pawpsicle": "アイスポー", "liquidator": "リキッデーター",
    "jebidiah": "ジェデダイア", "hide_away": "隠すなら森", "azurite": "アズライト",
    "basil": "バジルの虫眼鏡", "coil": "サファイア・コイル", "inkrunner": "インクランナー", "trap": "隠されたワナ",
    "belle": "ベル", "brawl": "乱闘", "quill": "魚の骨ペン", "maurice": "モーリスの工房",
    "scrooge": "スクルージ", "ariel": "アリエル", "tamatoa_gorgeous": "タマトア／ゴージャス",
    "scar": "スカー", "be_prepared": "BE PREPARED", "dime": "ラッキーダイム", "sisu": "シスー",
    "tamatoa_shiny": "タマトア／シャイニー",
}
PENDING = {
    "muse": "ミューズ：攻撃力2以下のキャラ1体を手札に戻せる",
    "ursula_replay": "アースラ／七つの海の騙し屋：同じ歌をもう一度使える",
    "maxgoof": "マックス・グーフ：1インクで捨て札の歌を使える",
    "coil": "サファイア・コイル：相手キャラを1体選ぶ",
    "maurice": "モーリスの工房：1インクで1枚引ける",
    "tamatoa_play": "タマトア：手札のアイテムを無料で出せる",
    "elinor": "エリノア：相手キャラを1体選ぶ",
    "search": "手札に加えるアイテムを選ぶ",
    "return_item": "捨て札から手札に戻すアイテムを選ぶ",
    "scar_ready": "スカー：レディにできる",
}
LEVELS = {"弱い": (3, 2, 1, 0), "ふつう": (6, 3, 2, 0), "強い": (8, 4, 3, 0)}

S = {}


def load_model(path):
    import base64
    raw = json.load(open(path))
    z = {k: np.frombuffer(base64.b64decode(v["b64"]), np.float32).reshape(v["shape"]).copy()
         for k, v in raw["arrays"].items()}
    fv = int(raw["fv"])
    nets, mnets = {}, {}
    for s in SIDES:
        w = {k: z[f"{s}_{k}"] for k in ("W1", "b1", "W2", "b2", "W3", "b3")}
        m = MLP(FEATS[fv][s].dim, w["W1"].shape[1], w["W2"].shape[1])
        m.set(w)
        nets[s] = m
        mw = {k: z[f"mull_{s}_{k}"] for k in ("W1", "b1", "W2", "b2", "W3", "b3")}
        mm = MLP(MULL_DIM[s], 32, 16)
        mm.set(mw)
        mnets[s] = mm
    return Model(fv, nets, mnets)


def init(model_path):
    S["model"] = load_model(model_path)
    return json.dumps({"ok": True, "fv": S["model"].fv})


def new_game(human_side, first, level="強い", seed=None):
    """first: 'me', 'ai' or 'random'."""
    seed = seed if seed is not None else random.random()
    rng = random.Random(seed)
    hs = human_side
    hpi = 0 if hs == "ES" else 1
    if first == "me":
        f = hpi
    elif first == "ai":
        f = 1 - hpi
    else:
        f = rng.randrange(2)
    g = Game(seed=rng.random(), first=f)
    w, k, d, ow = LEVELS.get(level, LEVELS["強い"])
    S.update(g=g, hpi=hpi, ai=SearchAgent2(S["model"], w, k, d, opp_width=ow, rng=rng),
             helper=SearchAgent2(S["model"], 8, 4, 3, rng=random.Random(seed + 1)),
             log=[], acts=[], level=level)
    return state()


# ------------------------------------------------------------------ views
def _card(g, pi, c):
    d = c.d
    loc = None
    if c.loc is not None:
        _, _, l = g.find(c.loc)
        loc = SHORT.get(l.key, l.key) if l else None
    out = {"uid": c.uid, "key": c.key, "name": SHORT.get(c.key, d.jp), "full": d.jp, "type": d.type,
           "exerted": c.exerted, "damage": c.damage, "text": d.text, "cost": d.cost}
    if d.type == "char":
        out.update(S=g.strength(pi, c), W=d.W, L=g.lore_of(pi, c), dry=c.dry or d.rush or c.rush_t,
                   evasive=d.evasive, ward=d.ward, loc=loc, under=len(c.under))
    elif d.type == "loc":
        out.update(W=d.W, L=g.lore_of(pi, c), move=d.move)
    return out


def _hand_card(k):
    d = DEFS[k]
    return {"key": k, "name": SHORT.get(k, d.jp), "full": d.jp, "cost": d.cost, "inkable": d.inkable,
            "type": d.type, "text": d.text, "song": d.song,
            "S": d.S if d.type == "char" else None, "W": d.W if d.type in ("char", "loc") else None,
            "L": d.L if d.type in ("char", "loc") else None}


def _player(g, pi, show_hand):
    p = g.P[pi]
    return {
        "side": p.side, "lore": p.lore, "ink": p.ink, "ink_ready": p.ink_ready,
        "hand_n": len(p.hand), "deck_n": len(p.deck),
        "hand": [_hand_card(k) for k in p.hand] if show_hand else [],
        "chars": [_card(g, pi, c) for c in p.chars],
        "items": [_card(g, pi, c) for c in p.items],
        "locs": [_card(g, pi, c) for c in p.locs],
        "discard": [SHORT.get(k, k) for k in p.discard],
        "lock_actions": p.lock_actions, "lock_items": p.lock_items,
    }


def _label(g, a):
    t = a[0]
    if t == "choose":
        v = a[1]
        if v is None:
            return "しない"
        if v == "draw":
            return "1枚引く"
        if v == "ready":
            return "レディにする"
        if isinstance(v, tuple) and v and v[0] == "replay":
            return "もう一度使う" + ("" if v[1] is None else f"（対象：{_nm(g, v[1])}）")
        return _nm(g, v)
    return g.describe(a).replace("プレイ: ", "").replace("インク: ", "")


def _nm(g, u):
    if u is None:
        return "なし"
    if isinstance(u, str):
        return SHORT.get(u, DEFS[u].jp if u in DEFS else u)
    if isinstance(u, tuple):
        return "→".join(_nm(g, x) for x in u)
    _, _, c = g.find(u)
    return SHORT.get(c.key, c.d.jp) if c else str(u)


def _group(a):
    return {"ink": "インク", "play": "プレイ", "quest": "クエスト", "challenge": "チャレンジ",
            "move": "移動", "act": "起動", "end": "ターン終了", "choose": "選択"}.get(a[0], a[0])


def _src(a):
    """uid / key of the card an action starts from (for tapping a card)."""
    t = a[0]
    if t in ("ink", "play"):
        return a[1]
    if t in ("quest", "challenge", "move", "act"):
        return a[1]
    return None


def state(extra=None):
    g, hpi = S["g"], S["hpi"]
    out = {
        "turn": g.turn, "own_turn": (g.turn + 1) // 2, "phase": g.phase,
        "winner": None if g.winner is None else ("me" if g.winner == hpi else "ai"),
        "win_reason": g.win_reason, "first": "me" if g.first == hpi else "ai",
        "me": _player(g, hpi, True), "ai": _player(g, 1 - hpi, False),
        "decider": None, "actions": [], "pending": None, "log": S["log"][-40:],
    }
    if g.winner is None:
        dpi = g.decider()
        out["decider"] = "me" if dpi == hpi else "ai"
        if out["decider"] == "me":
            if g.phase == "mulligan":
                out["mulligan"] = True
            else:
                acts = g.legal_actions()
                S["acts"] = acts
                out["actions"] = [{"i": i, "label": _label(g, a), "group": _group(a), "src": _src(a)}
                                  for i, a in enumerate(acts)]
                if g.pending:
                    out["pending"] = PENDING.get(g.pending[0]["kind"], "選択")
    if extra:
        out.update(extra)
    return json.dumps(out, ensure_ascii=False)


# ---------------------------------------------------------------- moves
def human_mulligan(keys_json):
    g = S["g"]
    put = json.loads(keys_json)
    g.do_mulligan(put)
    S["log"].append({"who": "me", "text": f"マリガン：{len(put)}枚戻した" if put else "マリガン：全部キープ"})
    return state()


def human_act(i):
    g = S["g"]
    a = S["acts"][int(i)]
    S["log"].append({"who": "me", "text": g.describe(a), "turn": (g.turn + 1) // 2})
    g.step(a)
    return state()


def ai_step():
    """One AI decision (mulligan or action). The page calls this repeatedly."""
    g, ai = S["g"], S["ai"]
    if g.winner is not None or g.decider() == S["hpi"]:
        return state()
    if g.phase == "mulligan":
        put = ai.mulligan(g)
        g.do_mulligan(put)
        S["log"].append({"who": "ai", "text": f"マリガン：{len(put)}枚戻した" if put else "マリガン：全部キープ"})
        return state()
    a = ai.act(g)
    S["log"].append({"who": "ai", "text": g.describe(a), "turn": (g.turn + 1) // 2})
    g.step(a)
    return state()


def evaluation():
    """The AI's estimate of the human's chance to win, from the human's view."""
    g, hpi = S["g"], S["hpi"]
    if g.winner is not None or g.phase == "mulligan":
        return json.dumps({"p": None})
    m = S["model"]
    v = float(m.values(g.P[hpi].side, hpi, [g])[0])
    return json.dumps({"p": v})


def hint():
    """What the AI would do in the human's place (its plan for the rest of the turn)."""
    g, hpi = S["g"], S["hpi"]
    if g.winner is not None or g.decider() != hpi or g.phase == "mulligan":
        return json.dumps({"plan": []})
    h = S["helper"]
    res = h.evaluate_plans(g, hpi)
    best = res[0]
    plan = [g.describe(a) for _, a in best[2] if a[0] != "end"][:12]
    return json.dumps({"plan": plan, "value": best[0]}, ensure_ascii=False)


def mull_hint():
    g, hpi = S["g"], S["hpi"]
    if g.phase != "mulligan" or g.decider() != hpi:
        return json.dumps({"put": []})
    put = S["helper"].mulligan(g)
    return json.dumps({"put": put})
