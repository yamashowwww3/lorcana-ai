"""duels.ink <-> engine.py.

* `compact(game)`: a duels.ink game state (the `game` of a `game_update`
  WebSocket message, or the `game` prop of the board's React component)
  -> a small JSON of what the AI needs ("compact state", version 1).
  duels/extract.js builds the same JSON inside the page.
* `to_engine(state)`: compact state (or a raw duels.ink game) -> an engine
  Game seen from my side, plus the table instanceId <-> engine uid.
  Hidden cards (the opponent's hand and deck, face-down ink, my deck order)
  are dealt at random from the deck lists; the search re-deals them anyway.
* `step_info(...)`: an engine action -> what to do on duels.ink (Japanese
  text, instanceIds, the duels.ink action JSON).
* `check(state)`: compares the engine's legal moves with duels.ink's
  `availableActions` (rule differences and conversion bugs show up here).

The engine knows the 70 cards of the four decks. Any other card becomes a
stand-in (proxy4: its numbers and keywords, its effect not played), and an
opponent outside the four decks gets the closest real-world deck list
(data/meta/) for its hidden cards. Only a card missing from the site's card
list (data/cards_db.json) raises UnsupportedCard.

Field names marked "unverified" below are guesses from the bundle and
must be checked against recorded states (duels/samples/).
"""
import difflib
import json
import os
import random
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from engine4 import DECKS, DEFS, KEYS, SIDES, Card, Game, IllegalAction  # noqa: E402
import proxy4  # noqa: E402

DATA = os.path.join(HERE, "data")


class UnsupportedCard(Exception):
    pass


# ------------------------------------------------------------------ card names and ids
EN = {
    "diablo_spy": "Diablo - Maleficent's Spy",
    "ursula_dec": "Ursula - Deceiver",
    "diablo_servant": "Diablo - Stone Servant",
    "toulouse": "Toulouse - Rough and Tumble",
    "ancient_ways": "Keep the Ancient Ways",
    "touch_sky": "Touch the Sky",
    "ursula_all": "Ursula - Deceiver of All",
    "max_goof": "Max Goof - Rebellious Teen",
    "huntsman": "The Huntsman - On the Queen's Orders",
    "diablo_herald": "Diablo - Devoted Herald",
    "pete": "Pete - Games Referee",
    "malicious": "Malicious, Mean, and Scary",
    "raging_fire": "Strength of a Raging Fire",
    "storm": "Let the Storm Rage On",
    "muses": "The Muses - Proclaimers of Heroes",
    "elinor": "Elinor - Renowned Diplomat",
    "paradise": "Paradise Falls - Exotic Destination",
    "orb": "Vitalisphere",
    "pawpsicle": "Pawpsicle",
    "liquidator": "Liquidator - Iced Over",
    "jebidiah": "Jebidiah Farnsworth - Cookie",
    "hide_away": "Hide Away",
    "azurite": "Sail the Azurite Sea",
    "basil": "Basil's Magnifying Glass",
    "coil": "Sapphire Coil",
    "inkrunner": "Inkrunner",
    "trap": "Hidden Trap",
    "belle": "Belle - Apprentice Inventor",
    "brawl": "Brawl",
    "quill": "Fishbone Quill",
    "maurice": "Maurice's Workshop",
    "scrooge": "Scrooge McDuck - Resourceful Miser",
    "ariel": "Ariel - Collector of Oddities",
    "tamatoa_gorgeous": "Tamatoa - Happy as a Clam",
    "scar": "Scar - Vicious Cheater",
    "be_prepared": "Be Prepared",
    # Amber/Emerald
    "kida_atlantean": "Kida - Atlantean",
    "aurora": "Aurora - Holding Court",
    "lady_decisive": "Lady - Decisive Dog",
    "bobby": "Bobby Zimuruski - Spray Cheese Kid",
    "finnick": "Finnick - Tiny Terror",
    "lilo": "Lilo - Escape Artist",
    "willow": "Grandmother Willow - Ancient Advisor",
    "mike": "Mike Wazowski - Heroic Climber",
    "tramp_enterprising": "Tramp - Enterprising Dog",
    "nani": "Nani - Stage Manager",
    "kit": "Kit Cloudkicker - Tough Guy",
    "kida_protector": "Kida - Protector of Atlantis",
    "lady_park": "Lady - Miss Park Avenue",
    "tramp_street": "Tramp - Street-Smart Dog",
    "under_sea": "Under the Sea",
    # Amber/Ruby
    "cinderella": "Cinderella - Ballroom Sensation",
    "taffyta_crowd": "Taffyta Muttonfudge - Crowd Favorite",
    "balloons": "Bunch of Balloons",
    "speedway_start": "Sugar Rush Speedway - Starting Line",
    "felix": "Fix-It Felix, Jr. - Delighted Sightseer",
    "angel": "Angel - Siren Singer",
    "gothel": "Mother Gothel - Withered and Wicked",
    "beast": "Beast - Snowfield Troublemaker",
    "teeth": "Teeth and Ambitions",
    "speedway_finish": "Sugar Rush Speedway - Finish Line",
    "carls_house": "Carl's House - Flying High",
    "elsa": "Elsa - Concerned Sister",
    "minnie": "Minnie Mouse - Pirate Lookout",
    "islands": "The Islands I Pulled from the Sea",
    "rapunzel": "Rapunzel - Gifted with Healing",
    "taffyta_sour": "Taffyta Muttonfudge - Sour Speedster",
    "dime": "Lucky Dime",
    "sisu": "Sisu - Empowered Sibling",
    "tamatoa_shiny": "Tamatoa - So Shiny!",
}


def _duels_stats():
    """On duels.ink the game's own numbers decide (cost, S, W, L, move): where the decks' files
    (the Japanese official card data) differ, duels.ink's card list (data/cards_db.json) wins.
    Beast - Snowfield Troublemaker: willpower 5 in data/amber_ruby.json, 1 on duels.ink (seen in
    play: banished by 2 damage), and the engine planned with 5 (analysis/mismatch_scan.py)."""
    fixes = []
    try:
        with open(os.path.join(DATA, "cards_db.json"), encoding="utf-8") as f:
            db = json.load(f)
    except (OSError, ValueError):
        return fixes
    cards = db if isinstance(db, list) else db.get("cards", db)
    by = {}
    for c in (cards.values() if isinstance(cards, dict) else cards):
        if isinstance(c, dict) and c.get("n"):
            by.setdefault(c["n"], c)
    for k, name in EN.items():
        d, c = DEFS.get(k), by.get(name)
        if d is None or c is None or d.proxy:
            continue
        for attr, field in (("cost", "c"), ("S", "s"), ("W", "w"), ("L", "l"), ("move", "m")):
            v = c.get(field)
            if v is None and attr != "cost":
                v = 0
            if v is not None and getattr(d, attr) != v:
                fixes.append((k, attr, getattr(d, attr), v))
                setattr(d, attr, v)
    return fixes


STAT_FIXES = _duels_stats()   # [(key, stat, files' value, duels.ink's value)]


def norm(s):
    return re.sub(r"[\W_]+", "", str(s)).lower()


def _file_name(f):
    """'071_DLCS4_CEC_Diablo_MaleficentsSpy_JA' -> 'diablomaleficentsspy'."""
    parts = f.split("_")[2:-1]
    if parts and re.fullmatch(r"[A-Z]{2,5}", parts[0]):
        parts = parts[1:]
    return norm("".join(parts))


NAME2KEY = {}
for _f, _k in KEYS.items():
    NAME2KEY[_file_name(_f)] = _k
for _k, _n in EN.items():
    NAME2KEY[norm(_n)] = _k
for _k, _d in DEFS.items():
    NAME2KEY[norm(_d.jp)] = _k                     # Japanese: card name + version
    NAME2KEY.setdefault(norm(_d.jp.replace("／", "")), _k)

# definitionId = "<set>-<number>" in English numbering. The card file name
# carries both ("090_DLCS3_..." = 3-90); collector_number is the Japanese
# number, which differs in set 3. Checked on duels.ink: 3-90, 3-91, 4-71, 9-75.
# Learned pairs (an id seen together with a name) go to duels/idmap.json.
ID2KEY = {}
for _f, _k in KEYS.items():
    _m = re.match(r"(\d+)_DLCS(\d+)_", _f)
    ID2KEY[f"{int(_m.group(2))}-{int(_m.group(1))}"] = _k
IDMAP_FILE = os.path.join(HERE, "duels", "idmap.json")
if os.path.exists(IDMAP_FILE):
    ID2KEY.update(json.load(open(IDMAP_FILE, encoding="utf-8")))


BASE2KEYS = {}
for _k, _n in EN.items():
    BASE2KEYS.setdefault(norm(_n.split(" - ")[0]), []).append(_k)


def key_by_name(name, cost=None):
    """Engine key from an English or Japanese card name. Falls back to a
    close spelling, then to the character name alone when only one of the
    39 cards has it (English versions are not all verified), with the cost
    to tell versions apart."""
    n = norm(name)
    if n in NAME2KEY:
        return NAME2KEY[n]
    close = difflib.get_close_matches(n, list(NAME2KEY), n=1, cutoff=0.85)
    if close:
        return NAME2KEY[close[0]]
    ks = BASE2KEYS.get(norm(str(name).split(" - ")[0]), [])
    if cost is not None:
        ks = [k for k in ks if DEFS[k].cost == cost]
    return ks[0] if len(ks) == 1 else None


def card_key(def_id, name=None, names=None):
    """Engine key of a duels.ink card (by name when known, else by id).
    names: definitionId -> name, or -> [name, cost]."""
    name = name or (names or {}).get(def_id)
    cost = None
    if isinstance(name, (list, tuple)):
        name, cost = name[0], (name[1] if len(name) > 1 else None)
    if name:
        # the site's card list first (exact id / full name: a variant of a
        # character is not taken for the engine's card of the same name),
        # then the engine's own name matching for a card the list lacks
        k = proxy4.key_of(def_id, name)
        if k is None:
            k = key_by_name(name, cost)
        if k is None:
            raise UnsupportedCard(f"{name} ({def_id})")
        if proxy4.outside(k):
            return k
        if def_id and ID2KEY.get(def_id) != k:
            ID2KEY[def_id] = k
            _LEARNED[def_id] = k
        return k
    if def_id in ID2KEY:
        return ID2KEY[def_id]
    k = proxy4.key_of(def_id)
    if k is not None:
        return k
    raise UnsupportedCard(f"unknown definitionId {def_id} (no name given)")


_LEARNED = {}


def save_learned():
    """Writes id -> key pairs learned from names (duels/idmap.json)."""
    if not _LEARNED:
        return
    cur = json.load(open(IDMAP_FILE, encoding="utf-8")) if os.path.exists(IDMAP_FILE) else {}
    cur.update(_LEARNED)
    json.dump(dict(sorted(cur.items())), open(IDMAP_FILE, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    _LEARNED.clear()


def jp(k):
    return DEFS[k].jp


def label(k):
    if k not in EN:                              # a stand-in: its English name, marked
        return DEFS[k].jp
    return f"{DEFS[k].jp}（{EN[k]}）"


# ------------------------------------------------------------------ duels.ink game -> compact state
LOC_FIELDS = ("locationInstanceId", "atLocationInstanceId", "atLocationId", "locationId", "atLocation",
              "location")   # unverified: which one duels.ink uses


def _name_of(c):
    for f in ("fullName", "name", "cardName"):
        if c.get(f):
            return c[f]
    d = c.get("definition") or c.get("cardDefinition")
    if isinstance(d, dict):
        return _name_of(d)
    return None


def _def_of(c):
    if isinstance(c, str):
        return c
    for f in ("definitionId", "cardId", "defId"):
        if c.get(f):
            return c[f]
    d = c.get("definition") or c.get("card")
    if isinstance(d, dict):
        return _def_of(d)
    return None


def _card(c, names):
    if isinstance(c, dict) and isinstance(c.get("card"), dict) and "instanceId" not in c:
        c = c["card"]
    d = _def_of(c)
    n = _name_of(c) if isinstance(c, dict) else None
    if d and n:
        names[d] = [n, c.get("cost")] if isinstance(c.get("cost"), int) else n
    if not isinstance(c, dict):
        return {"d": d}
    loc = None
    for f in LOC_FIELDS:
        v = c.get(f)
        if v:
            loc = v.get("instanceId") if isinstance(v, dict) else v
            break
    under = []
    for u in c.get("cardsUnder") or []:
        ud = _def_of(u)
        un = _name_of(u) if isinstance(u, dict) else None
        if ud and un:
            names[ud] = un
        under.append(ud)
    out = {"d": d, "i": c.get("instanceId"), "dmg": c.get("damage") or 0, "ex": bool(c.get("exerted")),
           "new": bool(c.get("justPlayed")), "u": under, "loc": loc}
    if c.get("appliedEffects"):
        out["eff"] = c["appliedEffects"]
    return out


def _disc(c, names):
    x = _card(c, names)
    return {"d": x["d"], "i": x.get("i")}


def _dk(x):
    """definitionId of a discard entry (compact: {"d", "i"}; older: the id)."""
    return x.get("d") if isinstance(x, dict) else x


def _ink(x, names):
    if isinstance(x, dict) and x.get("hidden") is False and x.get("card"):
        return {"d": _card(x["card"], names)["d"], "ex": bool(x.get("exerted"))}
    if isinstance(x, dict) and "hidden" not in x and _def_of(x):
        return {"d": _card(x, names)["d"], "ex": bool(x.get("exerted"))}
    return {"d": None, "ex": bool(x.get("exerted")) if isinstance(x, dict) else False}


def _player(p, names, me):
    out = {"lore": p.get("lore", 0), "deckCount": p.get("deckCount"),
           "field": [_card(c, names) for c in p.get("field") or []],
           "items": [_card(c, names) for c in p.get("items") or []],
           "locations": [_card(c, names) for c in p.get("locations") or []],   # unverified (maybe in field)
           "inkwell": [_ink(x, names) for x in p.get("inkwell") or []],
           "discard": [_disc(c, names) for c in p.get("discard") or []]}
    if me:
        out["hand"] = [_card(c, names) for c in p.get("hand") or []]
    else:
        out["handCount"] = p.get("handCount", len(p.get("hand") or []))
        rh = p.get("revealedHand")
        out["revealedHand"] = [_card(c, names)["d"] for c in rh] if rh else None
        if p.get("activePlayRestrictions"):
            out["restrictions"] = p["activePlayRestrictions"]
    return out


def compact(game):
    """Raw duels.ink game (WebSocket or React form) -> compact state."""
    if game.get("v") == 1:
        return game
    if "game" in game and isinstance(game["game"], dict):
        game = game["game"]
    names = {}
    st = {"v": 1, "id": game.get("id"), "stateVersion": game.get("stateVersion"), "status": game.get("status"),
          "viewingAs": game.get("viewingAs"), "currentPlayer": game.get("currentPlayer"),
          "firstPlayer": game.get("firstPlayer"), "turnNumber": game.get("turnNumber"),
          "hasInkedThisTurn": bool(game.get("hasInkedThisTurn")), "winner": game.get("winner"),
          "me": _player(game.get("myPlayer") or {}, names, True),
          "opp": _player(game.get("opponent") or {}, names, False),
          "aa": game.get("availableActions") or {},
          "prompts": game.get("pendingPrompts") or [],
          "mull": game.get("mulliganState")}
    if game.get("opponentPlayRestrictions"):
        st["opp"]["restrictions"] = game["opponentPlayRestrictions"]
    mi = game.get("mulliganInks") or {}
    opp = next((v for k, v in mi.items() if k != "myInks" and isinstance(v, list) and v), None)
    st["inks"] = {"me": mi.get("myInks"), "opp": opp}
    st["names"] = names
    return st


# ------------------------------------------------------------------ compact state -> engine
class Conv:
    """Result of to_engine: the game and the instanceId <-> uid tables."""

    def __init__(self):
        self.g = None
        self.me = None              # my player index in the engine (0 = ES, 1 = RS)
        self.uid2iid = {}
        self.iid2uid = {}
        self.hand_iids = {}         # key -> [instanceIds of my hand cards with that key]
        self.iid2key = {}
        self.discard_iids = {}      # key -> [instanceIds of my discard cards]
        self.warnings = []
        self.info = []


def _keys_of(cards, names):
    return [card_key(c["d"], None, names) for c in cards]


DECKSET = {s: set(v) for s, v in DECKS.items()}
DEFAULT_OPP = {"ES": "RS", "RS": "ES", "AE": "AR", "AR": "AE"}


def _side_of(keys, colors=None):
    """The deck list that holds the most of these cards (None if no card).
    With a card outside the four decks: the real-world list (proxy4.meta_decks)
    holding the most of them, registered as an engine deck.
    colors (the deck's colours, public): the most likely list of those
    colours given the cards seen (proxy4.archetype_odds), even before any
    card is seen."""
    if colors:
        s = proxy4.guess_by_colors(keys, colors)
        if s:
            return proxy4.deck(s)
    if not keys:
        return None
    if any(proxy4.outside(k) for k in keys):
        s = proxy4.guess_deck(keys)
        return proxy4.deck(s) if s else None
    score = {s: sum(1 for k in keys if k in DECKSET[s]) for s in SIDES}
    best = max(score.values())
    if best == 0:
        return None
    # cards in several lists (Ursula, Elinor, Jebidiah): a list holding all of them first
    full = [s for s in SIDES if score[s] == best and all(k in DECKSET[s] for k in keys)]
    return (full or [s for s in SIDES if score[s] == best])[0]


FOUR_COLORS = {"ES": {"emerald", "steel"}, "RS": {"ruby", "sapphire"},
               "AE": {"amber", "emerald"}, "AR": {"amber", "ruby"}}
MY_MIN_SHARE = 0.6      # my deck stays one of the four when this share of my cards seen is in its list


def _my_side_of(keys, colors=None):
    """My deck: one of the four decks (of my colours, when known) when most of
    my cards seen are in its list; the other cards are played as stand-ins.
    My own list can differ from the engine's by a few cards: one such card
    must not turn my side into a real-world deck. Else as _side_of."""
    if not keys:
        return None
    cols = {c.lower() for c in colors if c} if colors else None
    sides = [s for s in SIDES if not cols or FOUR_COLORS.get(s) == cols]
    score = {s: sum(1 for k in keys if k in DECKSET[s]) for s in sides}
    best = max(score.values()) if score else 0
    if best and best >= MY_MIN_SHARE * len(keys):
        inside = [k for k in keys if not proxy4.outside(k)]
        full = [s for s in sides if score[s] == best and all(k in DECKSET[s] for k in inside)]
        return (full or [s for s in sides if score[s] == best])[0]
    return _side_of(keys)


def deck_hint(name):
    """A deck named by the player: ES / RS / AE / AR, or a real-world list
    by its id ("M-xxxxxx") or part of its name ("Steelsong", "サファイア/スティール";
    the largest match). Returns the engine deck (registered)."""
    if name in SIDES:
        return name
    n = str(name).strip().lower()
    for x in proxy4.meta_decks():                # largest share first
        if n == x["side"].lower() or n in x["name"].lower():
            return proxy4.deck(x["side"])
    names = "、".join(dict.fromkeys(x["name"] for x in proxy4.meta_decks()[:12]))
    raise ValueError(f"opp_deck は {', '.join(SIDES)}、または環境のデッキ名の一部（{names} など）")


def decks_of(st, names=None, opp_hint=None):
    """(my deck, opponent's deck) from the cards seen. The opponent's deck
    before any of its cards is seen: opp_hint, else LORCANA_OPP_DECK, else
    the usual pairing (ES-RS, AE-AR)."""
    names = names if names is not None else (st.get("names") or {})
    me = st["me"]
    mine = (_keys_of(me["hand"], names) + _keys_of(me["field"] + me["items"] + me["locations"], names)
            + [card_key(_dk(d), None, names) for d in me["discard"] if _dk(d)])
    my = _my_side_of(mine, (st.get("inks") or {}).get("me")) or os.environ.get("LORCANA_MY_DECK") or "ES"
    theirs = opp_seen_keys(st, names)
    colors = opp_colors(st)
    if not theirs and opp_hint:              # named by the player: before any card is seen
        return my, opp_hint
    opp = _side_of(theirs, colors) or opp_hint or os.environ.get("LORCANA_OPP_DECK") or DEFAULT_OPP.get(my, "ES")
    return my, opp


def opp_seen_keys(st, names=None):
    """Engine keys of the opponent's cards seen so far (board, cards under,
    discard, inkwell cards shown, revealed hand)."""
    names = names if names is not None else (st.get("names") or {})
    op = st["opp"]
    return (_keys_of(op["field"] + op["items"] + op["locations"], names)
            + [card_key(u, None, names) for c in op["field"] + op["items"] + op["locations"] for u in c.get("u") or [] if u]
            + [card_key(_dk(d), None, names) for d in op["discard"] if _dk(d)]
            + [card_key(x["d"], None, names) for x in op["inkwell"] if x.get("d")]
            + [card_key(d, None, names) for d in (op.get("revealedHand") or []) if d])


def opp_colors(st):
    """The opponent's deck colours from the state (extract.js "inks"), or
    LORCANA_OPP_COLORS ("ruby/sapphire"); None if unknown."""
    c = (st.get("inks") or {}).get("opp")
    if not c and os.environ.get("LORCANA_OPP_COLORS"):
        c = re.split(r"[/,\s]+", os.environ["LORCANA_OPP_COLORS"].strip().lower())
    return [x for x in c if x] if c else None


def _minus(pool, keys, conv, who):
    pool = Counter(pool)
    for k in keys:
        if pool[k] > 0:
            pool[k] -= 1
        else:
            conv.warnings.append(f"{who}: more {k} seen than in the deck list")
    return list(pool.elements())


def to_engine(state, seed=0, opp_hint=None):
    st = compact(state)
    names = st.get("names") or {}
    conv = Conv()
    rng = random.Random(seed)
    me, op = st["me"], st["opp"]
    my_side, op_side = decks_of(st, names, opp_hint)
    # ES vs RS keeps the seats of the ES/RS engine (ES = player 0)
    pm = 1 if my_side == "RS" and op_side == "ES" else 0
    conv.me = pm
    g = Game(seed=seed, decks=(my_side, op_side) if pm == 0 else (op_side, my_side))
    g.rng = random.Random(seed + 1)
    g.sim = False
    g.phase = "main" if st.get("status") != "mulligan" else "mulligan"
    g.pending = []
    g.ending = False
    g.winner = None
    va = st.get("viewingAs") or 1
    side_of_seat = lambda seat: pm if seat == va else 1 - pm   # noqa: E731
    g.first = side_of_seat(st.get("firstPlayer") or va)
    g.active = side_of_seat(st.get("currentPlayer") or va)
    k = max(1, st.get("turnNumber") or 1)
    g.turn = 2 * (k - 1) + (1 if g.active == g.first else 2)
    if st.get("winner"):
        g.winner = side_of_seat(st["winner"])
    g.uid = 0
    aa = st.get("aa") or {}
    acards = aa.get("cards") or {}

    for pi, side, P, mine in ((pm, my_side, me, True), (1 - pm, op_side, op, False)):
        p = g.P[pi]
        p.side = side
        p.lore = P.get("lore") or 0
        p.chars, p.items, p.locs = [], [], []
        board = P["field"] + P["items"] + P["locations"]
        seen = []
        for c in board:
            key = card_key(c["d"], None, names)
            card = Card(0, key)
            g.uid += 1
            card.uid = g.uid
            conv.uid2iid[card.uid] = c.get("i")
            conv.iid2uid[c.get("i")] = card.uid
            conv.iid2key[c.get("i")] = key
            card.exerted = bool(c.get("ex"))
            card.damage = int(c.get("dmg") or 0)
            card.dry = not c.get("new")
            card.under = [card_key(u, None, names) for u in c.get("u") or [] if u]
            _effects(card, c.get("eff"))
            seen += [key] + card.under
            {"char": p.chars, "item": p.items, "loc": p.locs, "action": p.chars}[DEFS[key].type].append(card)
        p.discard = [card_key(_dk(d), None, names) for d in P["discard"] if _dk(d)]
        seen += p.discard
        if mine:
            for d in P["discard"]:
                if isinstance(d, dict) and d.get("i") and d.get("d"):
                    k_ = card_key(d["d"], None, names)
                    conv.discard_iids.setdefault(k_, []).append(d["i"])
                    conv.iid2key[d["i"]] = k_
        ink_known = [card_key(x["d"], None, names) for x in P["inkwell"] if x.get("d")]
        n_hidden_ink = sum(1 for x in P["inkwell"] if not x.get("d"))
        seen += ink_known
        if mine:
            p.hand = _keys_of(P["hand"], names)
            for c in P["hand"]:
                conv.hand_iids.setdefault(card_key(c["d"], None, names), []).append(c.get("i"))
                conv.iid2key[c.get("i")] = card_key(c["d"], None, names)
            seen += p.hand
            p.known = []
        else:
            rh = [card_key(d, None, names) for d in (P.get("revealedHand") or []) if d]
            seen += rh
        unseen = _minus(DECKS[side], seen, conv, side)
        rng.shuffle(unseen)
        # face-down ink: inkable cards from the unseen ones
        hidden_ink = []
        for x in list(unseen):
            if len(hidden_ink) >= n_hidden_ink:
                break
            if DEFS[x].inkable:
                hidden_ink.append(x)
                unseen.remove(x)
        p.inked = ink_known + hidden_ink
        p.ink = len(P["inkwell"])
        if not mine:
            n = int(P.get("handCount") or 0)
            extra = max(0, n - len(rh))
            p.hand = rh + unseen[:extra]
            p.known = list(rh)
            unseen = unseen[extra:]
        dc = P.get("deckCount")
        if dc is not None and dc != len(unseen):
            # a few cards can be out of every zone for a moment (cards being looked
            # at by Scrooge/Basil, an action being resolved): not an error
            limbo = 0 < len(unseen) - dc <= 4
            (conv.info if limbo else conv.warnings).append(
                f"{side}: deck {len(unseen)} by the list, {dc} on duels.ink")
            if dc < len(unseen):
                unseen = unseen[:dc]
            else:
                pad = list(DECKS[side])
                while len(unseen) < dc:
                    unseen.append(rng.choice(pad))
        p.deck = unseen
        p.ink_ready = sum(1 for x in P["inkwell"] if not x.get("ex"))
        p.ink_used = 0
        p.ink_extra = 0
        p.lock_actions = p.lock_items = False
        p.played = 0
        p.mull_n = 0
        p.hist = ()
        p.stats = None
    # who has taken how many turns
    other = 1 - g.active
    g.P[g.active].turns_taken = k
    g.P[other].turns_taken = k if other == g.first else k - 1
    _fix_locations(g, conv, st)
    # my turn: ink, locks, temporary effects from availableActions
    mine = g.P[pm]
    if g.active == pm:
        if "availableInk" in aa:
            mine.ink_ready = int(aa["availableInk"])
        mine.ink_used = 1 if st.get("hasInkedThisTurn") else 0
        if "remainingInkActions" in aa:
            mine.ink_extra = max(0, int(aa["remainingInkActions"]) + mine.ink_used - 1)
        for r in aa.get("activePlayRestrictions") or []:
            bt = r.get("blockedTypes") or []
            mine.lock_actions |= "action" in bt
            mine.lock_items |= "item" in bt
        _temp_effects(g, conv, acards)
        _turn_state(g, conv, st, acards)
        # locks I put on the opponent this turn (they last through its turn)
        o = g.P[1 - pm]
        for c in mine.chars:
            if c.key in ("pete", "toulouse") and not c.dry:
                o.lock_actions = True
    for r in (st["opp"].get("restrictions") or []):
        bt = r.get("blockedTypes") or []
        g.P[1 - pm].lock_actions |= "action" in bt
        g.P[1 - pm].lock_items |= "item" in bt
    conv.g = g
    return conv


def _effects(card, effs):
    """Effects for this turn from duels.ink's appliedEffects (permanent and
    static ones, e.g. Stone Servant's +2, the engine computes itself)."""
    for e in effs or []:
        if not isinstance(e, dict) or e.get("duration") != "until_end_of_turn":
            continue
        t = str(e.get("type", ""))
        if t == "strength_modifier":
            card.tmpS += int(e.get("value") or 0)
        elif t == "cannot_quest":
            card.noquest_t = True
        elif "rush" in t.lower() or "rush" in str(e.get("keyword", "")).lower():
            card.rush_t = True
        elif "alert" in t.lower() or "alert" in str(e.get("keyword", "")).lower():
            card.alert_t = True


def _fix_locations(g, conv, st):
    """Characters at a location (the location's uid in Card.loc)."""
    for P in (st["me"], st["opp"]):
        for c in P["field"] + P["items"]:
            if c.get("loc") and c.get("i") in conv.iid2uid:
                lu = conv.iid2uid.get(c["loc"])
                _, _, card = g.find(conv.iid2uid[c["i"]])
                if card is not None and lu is not None:
                    card.loc = lu


def _temp_effects(g, conv, acards):
    """Strength changes, Rush, Alert and "can't quest" of my characters,
    read back from availableActions (they are not in the card data)."""
    pm = conv.me
    o = g.P[1 - pm]
    opp_tmp = {}
    for c in g.P[pm].chars:
        a = acards.get(conv.uid2iid.get(c.uid)) or {}
        if "effectiveStrength" in a:
            c.tmpS = 0
            c.tmpS = int(a["effectiveStrength"]) - g.strength(pm, c)
        if a.get("canChallenge") and not c.dry and not c.d.rush:
            c.rush_t = True
        targets = set(a.get("validChallengeTargets") or [])
        if not c.d.evasive:
            for t in o.chars:
                if t.d.evasive and conv.uid2iid.get(t.uid) in targets:
                    c.alert_t = True
        if (not c.exerted and c.dry and not c.d.reckless and a and a.get("canQuest") is False
                and "canQuest" in a):
            c.noquest_t = True
        for info in a.get("challengeTargetInfo") or []:
            if "damageToAttacker" in info:
                opp_tmp[info.get("instanceId")] = int(info["damageToAttacker"])
    for t in o.chars:
        iid = conv.uid2iid.get(t.uid)
        if iid in opp_tmp:
            t.tmpS = 0
            t.tmpS = opp_tmp[iid] - max(0, g.strength(1 - pm, t))


def _can_activate(a):
    """duels.ink: whether an activated ability of this card can be used now
    (None: the card lists none). The flags sit in activatedAbilities[], one
    per ability, with a blockedReason such as "Already used this turn"."""
    abl = a.get("activatedAbilities")
    if abl:
        return any(x.get("canActivate") for x in abl)
    if "canActivate" in a:
        return bool(a["canActivate"])
    return None


def _used_this_turn(a):
    return any("already used" in str(x.get("blockedReason") or "").lower() for x in a.get("activatedAbilities") or [])


def _turn_state(g, conv, st, acards):
    """This turn's state that the card data does not show, read back from
    availableActions: location abilities already used (once per turn),
    Grandmother Willow's discount already used, and the discount on the
    next princess/queen (Aurora) or location (Elsa)."""
    pm = conv.me
    p = g.P[pm]
    for l in p.locs:
        a = acards.get(conv.uid2iid.get(l.uid)) or {}
        if _used_this_turn(a) or (_can_activate(a) is False
                                  and any(x[0] == "act" and x[1] == l.uid for x in g.legal_actions())):
            l.once = True       # e.g. Carl's House MOVING DAY already used: "Already used this turn"
    hand = [(c.get("i"), conv.iid2key.get(c.get("i"))) for c in st["me"]["hand"]]
    blocked = lambda k: (p.lock_actions and DEFS[k].type == "action") or (p.lock_items and DEFS[k].type == "item")  # noqa: E731
    # Willow: a character duels.ink cannot play that the engine could, with a Willow counted
    for _ in range(4):
        willows = [c for c in p.chars if c.key == "willow" and not c.once]
        if not willows:
            break
        # affordable only thanks to an unused Willow, yet duels.ink says no
        if not any((acards.get(i) or {}).get("canPlay") is False and k and DEFS[k].type == "char"
                   and g.play_cost(pm, k) <= p.ink_ready < g.play_cost(pm, k) + len(willows)
                   for i, k in hand):
            break
        willows[0].once = True
    # Aurora / Elsa: a card duels.ink can play that the engine finds too costly. Only up to what a
    # source on my board gives (Aurora exerted: quested this turn, 1 each; Elsa played this turn,
    # 2 each), and never from a card the engine can play another way: duels.ink says canPlay for
    # Belle - Apprentice Inventor with 0 ink (WHAT A MESS banishes an item instead), and reading
    # that as a princess discount made Ariel cost 2 (game 01a2665d, turn 6).
    try:
        alt = {a[1] for a in g.legal_actions() if a[0] == "play" and a[2] != "ink"}
    except IllegalAction:       # the mulligan: nothing to play yet
        alt = set()
    cap = {"royal": sum(1 for c in p.chars if c.key == "aurora" and c.exerted),
           "loc": 2 * sum(1 for c in p.chars if c.key == "elsa" and not c.dry)}
    for i, k in hand:
        a = acards.get(i) or {}
        if not k or a.get("canPlay") is not True or blocked(k) or k in alt:
            continue
        need = g.play_cost(pm, k) - p.ink_ready
        if need <= 0:
            continue
        if DEFS[k].type == "char" and DEFS[k].royal:
            p.next_royal += max(0, min(need, cap["royal"] - p.next_royal))
        elif DEFS[k].type == "loc":
            p.next_loc += max(0, min(need, cap["loc"] - p.next_loc))


# ------------------------------------------------------------------ engine action -> duels.ink step
def _iid(conv, uid):
    """instanceId of a board card; None for a card that entered play during
    the plan (its id does not exist yet: find it by name)."""
    if uid is None:
        return None
    return conv.uid2iid.get(uid)


def _ref(g, conv, uid, f):
    """{f: name, f+"InstanceId": id, f+"Key": engine key} of a board card."""
    _, _, c = g.find(uid)
    return {f: _uname(g, uid), f + "InstanceId": _iid(conv, uid), f + "Key": c.key if c is not None else None}


def _uname(g, uid, en=True):
    """Name of a card on the board; with its place (n-th of that name,
    in the order duels.ink lists them) when there are several."""
    pi, zone, c = g.find(uid)
    if c is None:
        return str(uid)
    same = [x for x in zone if x.key == c.key]
    tag = f"〔{same.index(c) + 1}枚目〕" if len(same) > 1 else ""
    return (label(c.key) if en else jp(c.key)) + tag


def _text(g, a):
    """Short Japanese text of an action (like Game.describe, with places)."""
    n = lambda u: _uname(g, u, en=False)   # noqa: E731
    t = a[0]
    if t == "ink":
        return f"インク: {jp(a[1])}"
    if t == "play":
        _, k, mode, arg, target = a
        m = {"ink": "", "sing": f"（{n(arg)}が歌う）", "shift": f"（{n(arg)}にシフト）",
             "belle": f"（{n(arg)}を退場させて）", "scrooge": "（アイテム4つをエグザートして）",
             "together": ""}[mode]
        if mode == "together":
            m = "（" + "・".join(n(u) for u in arg) + "が合唱）"
        tg = ""
        if target is not None and mode != "shift":
            tg = (f" 対象:{n(target[0])}→{n(target[1])}" if isinstance(target, tuple) else f" 対象:{n(target)}")
        if mode == "shift" and k == "diablo_herald" and target:
            tg = f" 捨てる:{jp(target)}"
        return f"プレイ: {jp(k)}{m}{tg}"
    if t == "quest":
        return f"クエスト: {n(a[1])}"
    if t == "challenge":
        return f"チャレンジ: {n(a[1])} → {n(a[2])}"
    if t == "move":
        return f"移動: {n(a[1])} → {n(a[2])}"
    if t == "act":
        _, _, it = g.find(a[1])
        if a[2] is None:
            tg = ""
        elif isinstance(a[2], tuple):       # a location's ability: character there -> other location
            tg = f" 対象:{n(a[2][0])}→{n(a[2][1])}"
        else:
            tg = f" 対象:{jp(a[2])}" if isinstance(a[2], str) else f" 対象:{n(a[2])}"
        return f"起動: {n(a[1])}{tg}"
    if t == "end":
        return "ターン終了"
    return g.describe(a)


class HandIds:
    """Hands out my hand cards' instanceIds as a plan uses them."""

    def __init__(self, conv):
        self.free = {k: list(v) for k, v in conv.hand_iids.items()}
        self.disc = {k: list(v) for k, v in conv.discard_iids.items()}
        self.taken = {}             # key -> ids handed out (a song played earlier in the plan)

    def take(self, key):
        """A hand card of this name; else one from my discard (it can come
        back to the hand during the plan, keeping its id); else None (drawn
        during the plan: find it by name)."""
        v = self.free.get(key) or []
        if v:
            self.taken.setdefault(key, []).append(v[0])
            return v.pop(0)
        v = self.disc.get(key) or []
        return v[-1] if v else None

    def discard(self, key):
        """A card of this name in my discard: one played earlier in the plan,
        else one that was already there."""
        v = self.taken.get(key) or self.disc.get(key) or []
        return v[-1] if v else None


def step_info(g, conv, a, hand):
    """Describes engine action `a` (legal in g, before it is played).
    Card fields: X (name), XInstanceId (None for a card that entered play or
    the hand during the plan: find it by name), XKey (engine key)."""
    t = a[0]
    out = {"engine": repr(a), "text": _text(g, a)}
    if t == "ink":
        iid = hand.take(a[1])
        out.update(op="インク", card=label(a[1]), cardInstanceId=iid, cardKey=a[1],
                   duels={"type": "ADD_TO_INK", "cardInstanceId": iid},
                   how="手札のこの札を、インク置き場左端の点線枠へドラッグ")
    elif t == "play":
        _, k, mode, arg, target = a
        iid = hand.take(k)
        act = {"type": "PLAY_CARD", "cardInstanceId": iid}
        out.update(op="プレイ", card=label(k), cardInstanceId=iid, cardKey=k, how="手札のこの札を自分の場へドラッグ")
        if mode == "sing":
            act["singerInstanceIds"] = [_iid(conv, arg)]
            out.update(op="歌う", how="歌の札を、歌い手のキャラの上へドラッグ", **_ref(g, conv, arg, "singer"))
        elif mode == "together":
            act["singerInstanceIds"] = [_iid(conv, u) for u in arg]
            out.update(op="合唱", how="歌の札をプレイし、歌い手のキャラを全員選ぶ（合計コストが歌のコスト以上）",
                       singers=[_uname(g, u) for u in arg], singerInstanceIds=act["singerInstanceIds"],
                       singerKeys=[g.find(u)[2].key for u in arg])
        elif mode == "shift":
            act["shiftTargetInstanceId"] = _iid(conv, arg)
            out.update(op="シフト", how="手札の札を、シフト先（場の同名キャラ）の上へドラッグ",
                       **_ref(g, conv, arg, "shiftTarget"))
            if k == "diablo_herald" and target:
                did = hand.take(target)
                act["discardedCardIds"] = [did]
                out.update(discard=label(target), discardInstanceId=did, discardKey=target,
                           note="シフトのコストとして、このアクションを捨てる")
        elif mode == "belle":
            out.update(op="プレイ（別コスト）", note=f"別コスト: 自分のアイテム {_uname(g, arg)} を退場させる",
                       **_ref(g, conv, arg, "item"))
            act["alternativePlayCost"] = {"banishItemInstanceId": _iid(conv, arg)}   # unverified
        elif mode == "scrooge":
            out.update(op="プレイ（別コスト）", note="別コスト: 自分のアイテム4つをエグザート")
            act["alternativePlayCost"] = "exert_items"                              # unverified
        if DEFS[k].type == "action" and target is not None and mode != "shift":
            out.update(_target_info(g, conv, k, target))
        out["duels"] = act
    elif t == "quest":
        out.update(op="クエスト", **_ref(g, conv, a[1], "card"),
                   duels={"type": "QUEST", "cardInstanceId": _iid(conv, a[1])},
                   how="場のこのキャラにマウスを乗せ、ポップアップの「[Q] クエスト」")
    elif t == "challenge":
        out.update(op="チャレンジ", **_ref(g, conv, a[1], "card"), **_ref(g, conv, a[2], "target"),
                   duels={"type": "ATTACK", "attackerInstanceId": _iid(conv, a[1]),
                          "targetInstanceId": _iid(conv, a[2])},
                   how="キャラにマウスを乗せ「[C] チャレンジ」→ 対象をクリック")
    elif t == "move":
        out.update(op="移動", **_ref(g, conv, a[1], "card"), **_ref(g, conv, a[2], "location"),
                   duels={"type": "MOVE_TO_LOCATION", "characterInstanceId": _iid(conv, a[1]),
                          "locationInstanceId": _iid(conv, a[2])},
                   how="キャラにマウスを乗せ、ポップアップの「移動」→ ロケーションの札をクリック")
    elif t == "act":
        _, iu, tgt = a
        _, _, it = g.find(iu)
        act = {"type": "ACTIVATE_ABILITY", "cardInstanceId": _iid(conv, iu)}
        out.update(op="起動", **_ref(g, conv, iu, "card"))
        if isinstance(tgt, tuple):          # location: character there -> another location
            out.update(_ref(g, conv, tgt[0], "target"))
            out.update(_ref(g, conv, tgt[1], "location"))
            act["cardInstanceId"] = _iid(conv, iu)
            act["targetCharacterInstanceId"] = _iid(conv, tgt[0])                     # unverified
            act["targetLocationInstanceId"] = _iid(conv, tgt[1])                      # unverified
            out["how"] = "ロケーションの能力を起動 → そこにいる自分のキャラ → 移動先のロケーション"
        elif it is not None and it.key == "balloons":
            out["note"] = "3インク: このアイテムを手札に戻す"
        elif it is not None and it.key == "quill":
            hid = hand.take(tgt)
            out.update(target=label(tgt), targetInstanceId=hid, targetKey=tgt, note="手札のこの札をインクにする")
            act["targetCardInstanceId"] = hid                                         # unverified
        elif tgt is not None:
            out.update(_ref(g, conv, tgt, "target"))
            act["targetCharacterInstanceId"] = _iid(conv, tgt)
        out["duels"] = act
    elif t == "end":
        out.update(op="ターン終了", duels={"type": "END_TURN"}, how="右下「ターンを終了」→ 確認の「ターンを終了」")
    elif t == "choose":
        kind = g.pending[0]["kind"] if g.pending else "?"
        v = a[1]
        # Elinor's trigger happens anyway (lore, draw): None = no character to damage
        out.update(op="選択", pending_kind=kind, prompt=PROMPT_TEXT.get(kind, kind),
                   choice=_choice_text(g, conv, kind, v, hand),
                   answer="decline" if v is None and kind != "elinor" else "resolve")
        if kind == "ursula_replay" and v is not None and g.pending:
            song = g.pending[0].get("song")
            out.update(song=label(song), songInstanceId=hand.discard(song), songKey=song)
        if isinstance(v, int) and not isinstance(v, bool):
            out.update(_ref(g, conv, v, "target"))
        elif isinstance(v, tuple) and v and v[0] == "replay" and v[1] is not None:
            t2 = v[1]
            if isinstance(t2, tuple):           # Touch the Sky: character -> location
                out.update(_ref(g, conv, t2[0], "target"), **_ref(g, conv, t2[1], "location"))
            else:
                out.update(_ref(g, conv, t2, "target"))
        elif isinstance(v, str) and v in DEFS:  # a card by name (discard, hand, looked-at cards)
            src = (hand.discard(v) if kind in ("maxgoof", "return_item", "return_cheap", "minnie")
                   else hand.take(v) if kind == "discard" else None)
            out.update(target=label(v), targetInstanceId=src, targetKey=v)
        out["text"] = f"選択: {out['choice']}"
    missing = [f for f in out if f.endswith("InstanceId") and out[f] is None]
    if missing:
        out["find_by_name"] = ("IDの無い札は、このプランの途中で場や手札に入った札。"
                               "画面で名前（〔N枚目〕も）で探す: " + ", ".join(missing))
    return out


def _target_info(g, conv, k, target):
    if k == "touch_sky":
        cu, lu = target
        return {**_ref(g, conv, cu, "target"), **_ref(g, conv, lu, "location")}
    if k == "teeth":            # one of mine takes 2, then another character takes 2
        m, t = target
        return {**_ref(g, conv, m, "target"), **_ref(g, conv, t, "target2")}
    return _ref(g, conv, target, "target")


PROMPT_TEXT = {
    "muse": "ミューズ（歌を出したとき）: 強さ2以下のキャラ1体を持ち主の手札に戻してよい",
    "ursula_replay": "アースラ（七つの海の騙し屋）: 歌った歌をもう一度使ってよい（その後デッキの下へ）",
    "maxgoof": "マックス・グーフ: 1インク払って、捨て札のコスト3以下の歌を手札に戻してよい",
    "coil": "サファイア・コイル（インクに置いたとき）: キャラ1体の強さ-2（このターン）",
    "maurice": "モーリスの工房（ほかのアイテムが出たとき）: 1インク払って1枚引いてよい",
    "tamatoa_play": "タマトア（ゴージャス！クエスト時）: 手札のアイテム1枚を無料で出してよい",
    "elinor": "エリノア（ターン終了時）: 相手キャラ1体に1ダメージ、ロア+1、1枚引く",
    "search": "デッキの上を見て、アイテム1枚を手札に加えてよい",
    "return_item": "捨て札のアイテム1枚を手札に戻してよい",
    "scar_ready": "スカー: 相手キャラを退場させた → レディにしてよい（このターンはクエスト不可）",
    # Amber/Emerald
    "return_cheap": "レディ（ミス・パーク・アベニュー）: 捨て札のコスト2以下のキャラを2枚まで手札に戻してよい",
    "bobby": "ボビー（出たとき）: 1枚引いてよい → その後1枚捨てる",
    "tramp_draw": "トランプ（ストリート・スマート）: ほかの自分のキャラの数だけ引いてよい → 同じ数を捨てる",
    "discard": "手札を1枚捨てる",
    "finnick": "フィニック（出たとき）: 2インク払って、強さ2以下の相手キャラ1体を手札に戻してよい",
    "kit": "キット（出たとき）: 強さ2以下の相手キャラ1体を手札に戻してよい",
    "lilo": "リロ（ターン開始時）: 捨て札のリロをコストを払ってエグザート状態でプレイしてよい",
    "tramp_pump": "トランプ（エンタープライジング）: 自分のキャラ1体を、ほかの自分のキャラの数だけ強さ+（このターン）",
    "ursula_pick": "アースラ（公開した手札）: 相手の歌1枚を選んで捨てさせる",
    # Amber/Ruby
    "rapunzel": "ラプンツェル（出たとき）: 自分のキャラ1体のダメージを3まで取り除き、その数だけ引いてよい",
    "islands": "デッキからロケーション1枚を手札に加える（その後デッキをシャッフル）",
    "minnie": "ミニー（インクに置いたとき・ターン1回）: 捨て札のロケーション1枚を手札に戻してよい",
    "balloons": "バンチ・オブ・バルーン: どのロケーションに置くか選ぶ",
    "finish": "シュガー・ラッシュ・スピードウェイ（ゴール）: 別のロケーションから移動してきた → 退場させてロア+3・3枚引いてよい",
}


def _choice_text(g, conv, kind, v, hand):
    if v is None:
        return "対象なしで解決（ロア+1、1枚引く）" if kind == "elinor" else "使わない（断る）"
    if kind in ("maxgoof", "tamatoa_play", "search", "return_item", "return_cheap", "discard",
                "ursula_pick", "islands", "minnie"):
        return label(v)
    if kind == "maurice":
        return "1インク払って引く"
    if kind == "bobby":
        return "1枚引く（その後1枚捨てる）"
    if kind == "tramp_draw":
        return "引く（同じ数を捨てる）"
    if kind == "lilo":
        return "リロをプレイする"
    if kind == "finish":
        return "退場させる（ロア+3、3枚引く）"
    if kind == "scar_ready":
        return "レディにする"
    if kind == "ursula_replay":
        t = v[1]
        if isinstance(t, tuple):
            return f"もう一度使う: 対象 {_nid(g, conv, t[0])} → {_nid(g, conv, t[1])}"
        return "もう一度使う" + (f": 対象 {_nid(g, conv, t)}" if t is not None else "")
    return _nid(g, conv, v)


def _nid(g, conv, uid):
    i = _iid(conv, uid)
    return _uname(g, uid) + (f"（{i}）" if i else "（このターンに出た札）")


# ------------------------------------------------------------------ legality check vs availableActions
def check(state, opp_hint=None):
    """Differences between the engine's legal moves and duels.ink's
    availableActions, for my main phase. Returns a list of strings."""
    st = compact(state)
    conv = to_engine(st, opp_hint=opp_hint)
    g = conv.g
    pm = conv.me
    out = list(conv.warnings)
    if g.active != pm or st.get("prompts") or st.get("status") != "playing" or g.winner is not None:
        return out
    acts = g.legal_actions()
    aa = st.get("aa") or {}
    cards = aa.get("cards") or {}
    p = g.P[pm]
    ink_keys = {a[1] for a in acts if a[0] == "ink"}
    play_keys = {a[1] for a in acts if a[0] == "play" and a[2] == "ink"}
    sing = {}
    shift = {}
    for a in acts:
        if a[0] == "play" and a[2] == "sing":
            sing.setdefault(a[1], set()).add(conv.uid2iid.get(a[3]))
        if a[0] == "play" and a[2] == "shift":
            shift.setdefault(a[1], set()).add(conv.uid2iid.get(a[3]))
    for c in st["me"]["hand"]:
        k = conv.iid2key[c["i"]]
        x = cards.get(c["i"]) or {}
        if "canInk" in x and bool(x["canInk"]) != (k in ink_keys):
            out.append(f"ink {jp(k)}: duels {x['canInk']}, engine {k in ink_keys}")
        if k == "raging_fire" and not g.P[1 - pm].chars:
            continue    # known simplification: the engine never aims it at its own characters
        if "canPlay" in x and bool(x["canPlay"]) != (k in play_keys):
            out.append(f"play {jp(k)}: duels {x['canPlay']} ({x.get('playBlockedReason')}), engine {k in play_keys}")
        want = sing.get(k, set())
        if DEFS[k].together:
            # Sing Together: duels.ink lists every ready dry character that can
            # join (even when they do not add up to the song's cost yet)
            want = {conv.uid2iid.get(c.uid) for c in p.chars if not c.exerted and c.dry}
        if "validSingers" in x and set(x["validSingers"] or []) != want and DEFS[k].song:
            out.append(f"singers {jp(k)}: duels {len(x['validSingers'] or [])}, engine {len(want)}")
        # duels.ink lists validShiftTargets even when the shift cannot be paid
        # (Devoted Herald: discard an action); canShift says whether it can
        dshift = set(x.get("validShiftTargets") or []) if x.get("canShift", True) else set()
        if "validShiftTargets" in x and dshift != shift.get(k, set()):
            out.append(f"shift {jp(k)}: duels {len(dshift)}, engine {len(shift.get(k, ()))}")
    quest = {conv.uid2iid.get(a[1]) for a in acts if a[0] == "quest"}
    chal = {}
    for a in acts:
        if a[0] == "challenge":
            chal.setdefault(conv.uid2iid.get(a[1]), set()).add(conv.uid2iid.get(a[2]))
    for c in p.chars:
        iid = conv.uid2iid.get(c.uid)
        x = cards.get(iid) or {}
        if "canQuest" in x and bool(x["canQuest"]) != (iid in quest):
            out.append(f"quest {jp(c.key)}: duels {x['canQuest']}, engine {iid in quest}")
        if "validChallengeTargets" in x or "canChallenge" in x:
            dt = set(x.get("validChallengeTargets") or []) if x.get("canChallenge") else set()
            if dt != chal.get(iid, set()):
                out.append(f"challenge {jp(c.key)}: duels {sorted(map(str, dt))}, "
                           f"engine {sorted(map(str, chal.get(iid, set())))}")
    act_uids = {a[1] for a in acts if a[0] == "act"}
    for x in list(p.locs) + list(p.items):
        iid = conv.uid2iid.get(x.uid)
        dc = _can_activate(cards.get(iid) or {})
        if dc and x in p.locs and len(p.locs) < 2:
            continue    # duels.ink offers a move ability with nowhere to move to; the engine does not
        if dc and x.key == "pawpsicle" and not any(c.damage for c in p.chars):
            continue    # the engine leaves out removing damage when none of mine has any
        if dc is not None and dc != (x.uid in act_uids):
            why = [y.get("blockedReason") for y in (cards.get(iid) or {}).get("activatedAbilities") or [] if y.get("blockedReason")]
            out.append(f"activate {jp(x.key)}: duels {dc}{f' ({why[0]})' if why else ''}, engine {x.uid in act_uids}")
    if "canEndTurn" in aa and bool(aa["canEndTurn"]) != any(a[0] == "end" for a in acts):
        out.append(f"end turn: duels {aa['canEndTurn']}, engine {any(a[0] == 'end' for a in acts)}")
    return out
