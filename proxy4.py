"""Stand-in ("proxy") cards and real-world deck lists for the four-deck engine.

The engine knows the 70 cards of its four decks. Against people, any card of
the game can show up; the duels.ink converter used to stop there. A stand-in
lets the engine and the AI go on:

* it has the card's numbers (type, cost, inkable, strength, willpower, lore,
  move cost), its keywords (Evasive, Ward, Rush, Reckless, Bodyguard,
  Challenger, Resist, Alert, Singer, Sing Together, Shift for ink) and its
  classifications (song, villain, princess / queen);
* the rest of its rules text is NOT played: the engine plays it as a vanilla
  card. The value net still reads what the card does: the English text is
  turned into the effect tags features4 reads from the Japanese cards (draws,
  banishes, damage, lore, ...).

A stand-in's key is "px:<duels.ink id>" (e.g. "px:9-35"); its name is the
English one, marked （代理）. A reprint of one of the 70 cards is the engine
card itself.

Deck lists: the median lists of the site's deck clusters (data/meta/, from
tools/meta_snapshot.py) can be registered as engine decks ("M-xxxxxx"), so
an opponent outside the four decks has its hidden cards dealt from a real
list.

Card data: data/cards_db.json (tools/meta_snapshot.py writes it).
"""
import glob
import json
import math
import os
import re
import sys
from collections import Counter

import engine4 as E

DB_FILE = os.path.join(E.DATA, "cards_db.json")
META_DIR = os.path.join(E.DATA, "meta")

_DB = None
_BY_NAME = None


def db():
    """duels.ink id -> compact card (see tools/meta_snapshot.write_cards_db)."""
    global _DB, _BY_NAME
    if _DB is None:
        _DB = json.load(open(DB_FILE, encoding="utf-8"))["cards"] if os.path.exists(DB_FILE) else {}
        _BY_NAME = {}
        for cid, d in _DB.items():
            _BY_NAME.setdefault(_norm(d["n"]), cid)
    return _DB


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", str(s or "").lower())


# engine key <-> duels.ink id (the card file starts with number and set: 196_DLCS12_... -> 12-196)
ENGINE_ID = {}
for _f, _k in E.KEYS.items():
    _m = re.match(r"(\d+)_DLCS(\d+)_", _f)
    ENGINE_ID[_k] = f"{int(_m.group(2))}-{int(_m.group(1))}"
ID_ENGINE = {v: k for k, v in ENGINE_ID.items()}


def _engine_by_name():
    """English full name -> engine key (reprints keep the name)."""
    d = db()
    return {_norm(d[i]["n"]): k for k, i in ENGINE_ID.items() if i in d}


_ENGINE_NAMES = None


def key_of(cid=None, name=None):
    """Engine key of a duels.ink card: one of the 70 cards (also a reprint of
    one), else a stand-in made on first use. None if the card is unknown."""
    global _ENGINE_NAMES
    if cid in ID_ENGINE:
        return ID_ENGINE[cid]
    d = db()
    if cid not in d and name:
        cid = _BY_NAME.get(_norm(name), cid)
    if cid not in d:
        return None
    if _ENGINE_NAMES is None:
        _ENGINE_NAMES = _engine_by_name()
    k = _ENGINE_NAMES.get(_norm(d[cid]["n"]))
    if k:
        return k
    import envdecks4               # a card of the environment decks: played with its effect
    if cid in envdecks4.ENV_ID:
        k = envdecks4.ENV_ID[cid]
        if k not in E.DEFS:
            envdecks4.card(k)
            _changed()
        return k
    return proxy(cid)


def is_proxy(k):
    return str(k).startswith("px:")


_FOUR = None


def outside(k):
    """A card none of the four decks has (a stand-in, or a card of the
    environment decks)."""
    global _FOUR
    if _FOUR is None:
        _FOUR = {x for s in E.SIDES for x in E.DECKS[s]}
    return is_proxy(k) or k not in _FOUR


# ------------------------------------------------------------------ stand-in cards
TYPE_JP = {"character": "キャラクター", "action": "アクション", "item": "アイテム", "location": "ロケーション"}
CLASS_JP = {"Song": "歌", "Villain": "ヴィランズ", "Princess": "プリンセス", "Queen": "女王"}
KW_JP = {"Evasive": "<回避>", "Ward": "<魔除>", "Reckless": "<暴勇>", "Rush": "<突進>",
         "Bodyguard": "<ボディガード>", "Support": "<サポート>", "Alert": "<警戒>", "Vanish": "<消散>"}
KW_N = {"Challenger": "<挑戦者>+{}", "Resist": "<耐久>+{}", "Singer": "<歌声>{}", "Sing Together": "<合唱>{}",
        "Boost": "<ブースト>{}"}
NUM = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5}

# English rules text -> the Japanese words features4.TAGS look for
_TAGS = [
    (r"\bdraws? (\d+|a|an|one|two|three|four) cards?", "{}枚引く"),
    (r"\bdraws? cards?\b", "引く"),
    (r"\breturn\b.{0,80}?\bto (?:their|your|its|his|her|that)(?: player's| owner's)? hand", "手札に戻す"),
    (r"\bbanish", "退場させる"),
    (r"\bdeals? (\d+) damage", "{}ダメージ"),
    (r"\bput (\d+) damage", "{}ダメージ"),
    (r"\bgains? (\d+) lore", "ロアを{}つ得る"),
    (r"\bloses? (\d+) lore", "ロアを{}つ失う"),
    (r"\[INKCOST\] less|costs? (?:\d+ )?less", "コストの支払いは減る"),
    (r"\btop (?:\w+ )?cards? of (?:your|their|its owner's) deck|\bsearch (?:your|their) deck|\blook at",
     "デッキの上から"),
    (r"\bfrom (?:your|their) discard", "捨て札から"),
    (r"\+(\d+) \[STRENGTH\]", "+{}{{S}}"),
    (r"-(\d+) \[STRENGTH\]", "-{}{{S}}"),
    (r"\bcan't\b|\bcannot\b", "できない"),
    (r"\binkwell", "インクウェル"),
    (r"\bmoves?\b", "移動"),
    (r"\blocations?\b", "ロケーション"),
    (r"\bwhen you play this", "プレイしたとき"),
    (r"\bwhenever this character quests", "クエストするたび"),
    (r"\bat the end of (?:your|each|the|their) turn", "ターン終了時"),
    (r"\bat the start of", "ターン開始時"),
    (r"\[EXERT\][^.—]{0,40}—|\[INKCOST\]\s*—", "{E}："),
    (r"\bwhile\b", "間、"),
    (r"\bdiscard", "捨てる"),
    (r"\bbottom of", "一番下"),
    (r"\bremove (?:up to )?\d+ damage", "取り除く"),
    (r"\bitems?\b", "アイテム"),
    (r"\bopponents?\b|\bopposing\b", "対戦相手"),
]


def pseudo_text(d):
    """Japanese-style text of a card for engine4.CardDef and features4:
    keyword marks, then the effect words found in the English text."""
    out = []
    shift = None
    for kw in d.get("k") or []:
        name, val = kw[0], kw[1] if len(kw) > 1 else None
        if name in KW_JP:
            out.append(KW_JP[name])
        elif name in KW_N and val is not None:
            out.append(KW_N[name].format(val))
        elif name == "Shift":
            if val is not None and (len(kw) < 3 or kw[2] == "ink"):
                shift = val
                out.append(f"<変身>{val}")
            else:
                out.append("<変身：特殊>")      # another kind of cost: not played
    body = re.sub(r"\([^)]*\)", "", d.get("x") or "")
    low = body.lower()
    for pat, word in _TAGS:
        m = re.search(pat, body if "[" in pat else low)
        if not m:
            continue
        g = m.group(1) if m.groups() else None
        n = NUM.get(g, g) if g else None
        out.append(word.format(n) if "{}" in word else word.replace("{{S}}", "{S}"))
    return "%".join(out), shift


_EN_BASE = None


def _base_name(en_full):
    """Name for Shift: the Japanese name of an engine character of the same
    English name (a stand-in can shift onto it), else the English name."""
    global _EN_BASE
    if _EN_BASE is None:
        d = db()
        _EN_BASE = {}
        for k, i in ENGINE_ID.items():
            if i in d:
                _EN_BASE.setdefault(_norm(d[i]["n"].split(" - ")[0]), E.DEFS[k].base_name)
    base = en_full.split(" - ")[0]
    return _EN_BASE.get(_norm(base), base)


def proxy(cid):
    """Key of the stand-in for duels.ink card `cid` (made and registered in
    engine4.DEFS and features4 on first use)."""
    key = "px:" + cid
    if key in E.DEFS:
        return key
    d = db()[cid]
    text, _ = pseudo_text(d)
    cls = [CLASS_JP.get(s, s) for s in d.get("st") or []]
    raw = {"key": key, "proxy": True, "en": d["n"], "card_name": d["n"], "version": "",
           "card_type": TYPE_JP.get(d.get("t"), "キャラクター"), "ink_cost": d.get("c") or 0,
           "inkwell": "Y" if d.get("i") else "N", "strength": d.get("s") or 0, "willpower": d.get("w") or 0,
           "lore_value": d.get("l") or 0, "move_cost": d.get("m") or 0, "classifications": cls,
           "rules_text": text}
    cd = E.CardDef(raw)
    cd.jp = d["n"] + "（代理）"
    cd.base_name = _base_name(d["n"])
    E.DEFS[key] = cd
    _changed()
    return key


# ------------------------------------------------------------------ decks
def register_deck(side, keys):
    """Makes `keys` (a 60-card list) the engine deck `side`."""
    keys = list(keys)
    if E.DECKS.get(side) == keys:
        return side
    E.DECKS[side] = keys
    E.DECK_KEYS[side] = sorted(set(keys), key=lambda k: (E.DEFS[k].cost, k))
    _changed()
    return side


def _changed():
    f4 = sys.modules.get("features4")
    if f4 is not None:
        f4.extend()


COLOR_JP = {"amber": "アンバー", "amethyst": "アメジスト", "emerald": "エメラルド", "ruby": "ルビー",
            "sapphire": "サファイア", "steel": "スティール"}

_META = None


def meta_file():
    fs = sorted(glob.glob(os.path.join(META_DIR, "*.json")))
    return fs[-1] if fs else None


def meta_decks(path=None):
    """The deck clusters of the latest meta snapshot (last weeks), largest
    first: [{side, name, colors, share, win_rate, cards: [(duels id, copies)]}].
    Lists are not registered as engine decks until deck() is called."""
    global _META
    if _META is not None and path is None:
        return _META
    path = path or meta_file()
    out = []
    if path:
        m = json.load(open(path, encoding="utf-8"))
        for a in m["archetypes"]["recent"]["archetypes"]:
            cols = "/".join(COLOR_JP.get(c, c) for c in a.get("colors") or [])
            out.append({"side": "M-" + a["id"][-6:], "name": f"{a.get('site_name') or 'その他'}（{cols}）",
                        "colors": a.get("colors") or [], "share": a.get("share") or 0.0,
                        "win_rate": a.get("win_rate"), "cards": [(c["id"], c["n"]) for c in a.get("list") or []]})
    out.sort(key=lambda x: -x["share"])
    _META = out
    return out


def meta_by_side(side):
    for x in meta_decks():
        if x["side"] == side:
            return x
    return None


def deck(side):
    """Registers meta deck `side` as an engine deck (stand-ins as needed);
    returns the side. The four engine decks are returned as they are."""
    if side in E.DECKS:
        return side
    x = meta_by_side(side)
    if x is None:
        raise KeyError(side)
    keys = []
    for cid, n in x["cards"]:
        k = key_of(cid)
        if k is not None:
            keys += [k] * n
    return register_deck(side, keys)


def deck_counts(side):
    """Counter of a deck's cards by engine key (meta decks without registering)."""
    if side in E.DECKS:
        return Counter(E.DECKS[side])
    x = meta_by_side(side)
    c = Counter()
    for cid, n in x["cards"]:
        k = key_of(cid)
        if k is not None:
            c[k] += n
    return c


ENGINE_COLORS = {"ES": ("emerald", "steel"), "RS": ("ruby", "sapphire"),
                 "AE": ("amber", "emerald"), "AR": ("amber", "ruby")}


def colors_of(side):
    if side in ENGINE_COLORS:
        return set(ENGINE_COLORS[side])
    x = meta_by_side(side)
    return set(x["colors"]) if x else set()


_TWIN = {}


def twin(side):
    """The engine deck that is (nearly) this meta list: same colours and at
    least 75% of the same 60 cards; None if there is none."""
    if side in E.SIDES:
        return side
    if side not in _TWIN:
        m = deck_counts(side)
        best, best_ov = None, 0.0
        for s in ENGINE_COLORS:
            if s in E.DECKS and colors_of(s) == colors_of(side):
                ov = sum(min(n, m[k]) for k, n in Counter(E.DECKS[s]).items()) / 60
                if ov > best_ov:
                    best, best_ov = s, ov
        _TWIN[side] = best if best_ov >= 0.75 else None
    return _TWIN[side]


def archetype_odds(keys=(), colors=None, eps=0.25):
    """How likely each meta list is, from what is public: the deck's colours
    (shown in Lorcana) and the cards seen so far. Prior = the list's share of
    the field; each card seen multiplies by (copies in the list + eps) / 60
    (eps: real decks differ from the cluster's list). Returns [(side, p)],
    most likely first."""
    seen = Counter(keys or [])
    cols = {c.lower() for c in colors or []}
    out = []
    for x in meta_decks():
        if cols and set(x["colors"]) != cols:
            continue
        c = deck_counts(x["side"])
        tot = sum(c.values()) or 60
        lp = math.log(max(x["share"], 1e-4))
        for k, n in seen.items():
            lp += n * math.log((c[k] + eps) / tot)
        out.append((x["side"], lp))
    if not out:
        return []
    m = max(lp for _, lp in out)
    z = sum(math.exp(lp - m) for _, lp in out)
    return sorted(((sd, math.exp(lp - m) / z) for sd, lp in out), key=lambda t: -t[1])


def guess_by_colors(keys, colors):
    """The most likely deck given the colours (and the cards seen): its
    engine twin when there is one that holds every card seen, else the
    meta list (registered as an engine deck by deck())."""
    odds = archetype_odds(keys, colors)
    if not odds:
        return None
    side = odds[0][0]
    t = twin(side)
    if t is not None and all(k in set(E.DECKS[t]) for k in keys or []):
        return t
    return side


def guess_deck(keys, sides=None):
    """The deck that best explains the cards seen (engine keys): a four-deck
    list when one holds them all, else the meta list holding the most of
    them (ties: the larger share). None when nothing is seen."""
    if not keys:
        return None
    seen = Counter(keys)
    for s in sides or E.SIDES:
        if s in E.SIDES and all(k in set(E.DECKS[s]) for k in seen):
            return s
    best, best_score = None, -1
    for s in list(E.SIDES) + [x["side"] for x in meta_decks()]:
        c = deck_counts(s)
        score = sum(min(n, c[k]) for k, n in seen.items())
        share = (meta_by_side(s) or {}).get("share", 0.0)
        if score > best_score or (score == best_score and share > best[1]):
            best, best_score = (s, share), score
    return best[0] if best_score > 0 else None


def label(side):
    if side in E.SIDES:
        return side
    x = meta_by_side(side)
    return x["name"] if x else side
