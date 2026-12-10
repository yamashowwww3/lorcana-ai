"""Headless Disney Lorcana engine for one fixed matchup:
Emerald/Steel (ES) vs Ruby/Sapphire (RS).

Rules follow the Japanese Comprehensive Rules v2.3.0 (2026-10-16).
Only the 39 cards in the two decks are implemented; anything else raises.

Decisions are exposed as `legal_actions()` -> list of hashable tuples and
`step(action)`. Choices inside effects (targets, "may" options) are exposed
as pending decisions of the active player, so the AI decides them too.
"""
import json
import os
import random

DATA = os.path.join(os.path.dirname(__file__), "data")

# ---------------------------------------------------------------- card table
# key: (file-prefix match, short name)
KEYS = {
    "071_DLCS4_CEC_Diablo_MaleficentsSpy_JA": "diablo_spy",
    "090_DLCS3_UEC_Ursula_Deceiver_JA": "ursula_dec",
    "196_DLCS12_Diablo_StoneServant_JA": "diablo_servant",
    "182_DLCS14_Toulouse_RoughandTumble_JA": "toulouse",
    "196_DLCS11_KeeptheAncientWays_JA": "ancient_ways",
    "199_DLCS12_TouchtheSky_JA": "touch_sky",
    "091_DLCS3_LEC_Ursula_DeceiverofAll_JA": "ursula_all",
    "075_DLCS9_RCEX_MaxGoof_RebelliousTeen_JA": "max_goof",
    "094_DLCS12_TheHuntsman_OntheQueensOrders_JA": "huntsman",
    "070_DLCS4_LEC_Diablo_DevotedHerald_JA": "diablo_herald",
    "195_DLCS5_UTC_Pete_GamesReferee_JA": "pete",
    "097_DLCS10_MaliciousMeanandScary_JA": "malicious",
    "201_DLCS2_RTA_StrengthofaRagingFire_JA": "raging_fire",
    "199_DLCS2_CTA_LettheStormRageOn_JA": "storm",
    "090_DLCS4_REC_TheMuses_ProclaimersofHeroes_JA": "muses",
    "086_DLCS12_Elinor_RenownedDiplomat_JA": "elinor",
    "108_DLCS13_ParadiseFalls_ExoticDestination_JA": "paradise",
    "134_DLCS4_CRI_Vitalisphere_JA": "orb",
    "169_DLCS2_CSI_Pawpsicle_JA": "pawpsicle",
    "111_DLCS11_Liquidator_IcedOver_JA": "liquidator",
    "117_DLCS12_JebidiahFarnsworth_Cookie_JA": "jebidiah",
    "163_DLCS5_USA_HideAway_JA": "hide_away",
    "163_DLCS6_CSA_SailtheAzuriteSea_JA": "azurite",
    "166_DLCS5_RSI_BasilsMagnifyingGlass_JA": "basil",
    "179_DLCS7_UISX_SapphireCoil_JA": "coil",
    "169_DLCS10_Inkrunner_JA": "inkrunner",
    "170_DLCS11_HiddenTrap_JA": "trap",
    "159_DLCS7_CCSX_Belle_ApprenticeInventor_JA": "belle",
    "130_DLCS4_CRA_Brawl_JA": "brawl",
    "168_DLCS1_RSI_FishboneQuill_JA": "quill",
    "168_DLCS2_RSI_MauricesWorkshop_JA": "maurice",
    "154_DLCS7_LCSX_ScroogeMcDuck_ResourcefulMiser_JA": "scrooge",
    "156_DLCS14_Ariel_CollectorofOddities_JA": "ariel",
    "162_DLCS7_LCSX_Tamatoa_HappyasaClam_JA": "tamatoa_gorgeous",
    "125_DLCS2_LRC_Scar_ViciousCheater_JA": "scar",
    "128_DLCS1_RRA_BePrepared_JA": "be_prepared",
    "165_DLCS3_LSI_LuckyDime_JA": "dime",
    "125_DLCS4_LRC_Sisu_EmpoweredSibling_JA": "sisu",
    "159_DLCS1_SSC_Tamatoa_SoShiny_JA": "tamatoa_shiny",
}

TYPE_MAP = {"キャラクター": "char", "アクション": "action", "アイテム": "item", "ロケーション": "loc"}


class CardDef:
    __slots__ = ("key", "jp", "type", "cost", "inkable", "S", "W", "L", "move", "song",
                 "evasive", "ward", "reckless", "rush", "villain", "base_name", "text")

    def __init__(self, raw):
        self.key = KEYS[raw["card_file"]]
        self.jp = raw["card_name"] + ("／" + raw["version"] if raw["version"] else "")
        self.type = TYPE_MAP[raw["card_type"]]
        self.cost = raw["ink_cost"]
        self.inkable = raw["inkwell"].lower() == "y"
        self.S = raw["strength"] or 0
        self.W = raw["willpower"] or 0
        self.L = raw["lore_value"] or 0
        self.move = raw["move_cost"] or 0
        self.song = "歌" in raw.get("classifications", [])
        t = raw["rules_text"]
        self.text = t
        self.evasive = "<回避>" in t
        self.ward = "<魔除>" in t
        self.reckless = "<暴勇>" in t
        self.rush = "<突進>" in t
        self.villain = "ヴィランズ" in raw.get("classifications", [])
        self.base_name = raw["card_name"]


def load_decks():
    defs, decks = {}, {}
    for side, fn in (("ES", "emerald_steel.json"), ("RS", "ruby_sapphire.json")):
        d = json.load(open(os.path.join(DATA, fn), encoding="utf-8"))
        lst = []
        for raw in d["cards"]:
            cd = CardDef(raw)
            defs[cd.key] = cd
            lst += [cd.key] * raw["count"]
        decks[side] = lst
    # Lorcast-style fix: the Paradise Falls move cost is 2 in the data already.
    return defs, decks


DEFS, DECKS = load_decks()
DECK_KEYS = {s: sorted(set(v), key=lambda k: (DEFS[k].cost, k)) for s, v in DECKS.items()}


class Card:
    """A card on the board (character, item or location)."""
    __slots__ = ("uid", "key", "d", "exerted", "dry", "damage", "loc", "under",
                 "tmpS", "rush_t", "alert_t", "noquest_t")

    def __init__(self, uid, key):
        self.uid = uid
        self.key = key
        self.d = DEFS[key]       # card definition (cached; a card's key never changes)
        self.exerted = False
        self.dry = False
        self.damage = 0
        self.loc = None
        self.under = []
        self.tmpS = 0
        self.rush_t = False
        self.alert_t = False
        self.noquest_t = False

    def clone(self):
        c = Card.__new__(Card)
        c.uid = self.uid; c.key = self.key; c.d = self.d; c.exerted = self.exerted; c.dry = self.dry
        c.damage = self.damage; c.loc = self.loc; c.under = list(self.under)
        c.tmpS = self.tmpS; c.rush_t = self.rush_t; c.alert_t = self.alert_t
        c.noquest_t = self.noquest_t
        return c


class Player:
    __slots__ = ("side", "deck", "hand", "ink", "ink_ready", "inked", "discard", "lore",
                 "chars", "items", "locs", "lock_actions", "lock_items",
                 "ink_used", "ink_extra", "turns_taken", "stats",
                 "known", "mull_n", "hist", "played")

    def __init__(self, side, deck):
        self.side = side
        self.deck = list(deck)
        self.hand = []
        self.ink = 0
        self.ink_ready = 0
        self.inked = []          # keys put into inkwell (for stats)
        self.discard = []
        self.lore = 0
        self.chars, self.items, self.locs = [], [], []
        self.lock_actions = False
        self.lock_items = False
        self.ink_used = 0
        self.ink_extra = 0
        self.turns_taken = 0
        self.stats = None
        # public information about the hand (for hand reading):
        self.known = []          # cards everyone knows are in this hand (returned to hand, revealed)
        self.mull_n = 0          # cards put back at the mulligan
        self.hist = ()           # per own turn: (ink, ink left unused, hand size, inked, cards played)
        self.played = 0          # cards played this turn

    def lose(self, k):
        """A card leaves the hand (played, inked, discarded)."""
        self.hand.remove(k)
        if k in self.known:
            self.known.remove(k)

    def clone(self):
        p = Player.__new__(Player)
        p.side = self.side; p.deck = list(self.deck); p.hand = list(self.hand)
        p.ink = self.ink; p.ink_ready = self.ink_ready; p.inked = list(self.inked)
        p.discard = list(self.discard); p.lore = self.lore
        p.chars = [c.clone() for c in self.chars]
        p.items = [c.clone() for c in self.items]
        p.locs = [c.clone() for c in self.locs]
        p.lock_actions = self.lock_actions; p.lock_items = self.lock_items
        p.ink_used = self.ink_used; p.ink_extra = self.ink_extra
        p.turns_taken = self.turns_taken
        p.stats = None
        p.known = list(self.known); p.mull_n = self.mull_n; p.hist = self.hist; p.played = self.played
        return p


class IllegalAction(Exception):
    pass


class Game:
    def __init__(self, seed=None, first=None, log=False):
        self.rng = random.Random(seed)
        self.P = [Player("ES", DECKS["ES"]), Player("RS", DECKS["RS"])]
        for p in self.P:
            self.rng.shuffle(p.deck)
        self.first = self.rng.randrange(2) if first is None else first
        self.active = self.first
        self.turn = 0              # global turn counter (1 = first turn of first player)
        self.winner = None
        self.win_reason = None
        self.uid = 0
        self.pending = []          # list of pending decisions (dicts)
        self.ending = False
        self.phase = "mulligan"
        self.mull_idx = 0          # who is to mulligan (0 = first player, 1 = second)
        self.log_on = log
        self.logs = []
        self.events = []           # compact event list for analysis
        self.snaps = []
        for p in self.P:
            for _ in range(7):
                p.hand.append(p.deck.pop())

    # ------------------------------------------------------------ utilities
    def clone(self):
        g = Game.__new__(Game)
        # The first clone of a real game gets its own generator (thinking never
        # changes the real game's luck); clones of clones share it (cheaper).
        g.rng = self.rng if getattr(self, "sim", False) else random.Random(self.rng.random())
        g.sim = True
        g.P = [p.clone() for p in self.P]
        g.first = self.first; g.active = self.active; g.turn = self.turn
        g.winner = self.winner; g.win_reason = self.win_reason; g.uid = self.uid
        g.pending = [dict(x) for x in self.pending]
        g.ending = self.ending; g.phase = self.phase; g.mull_idx = self.mull_idx
        g.log_on = False; g.logs = []; g.events = []
        return g

    def log(self, msg):
        if self.log_on:
            self.logs.append(f"T{self.turn} {self.P[self.active].side}: {msg}")

    def ev(self, *e):
        if self.log_on:
            self.events.append((self.turn, self.active) + e)

    def new_card(self, key):
        self.uid += 1
        return Card(self.uid, key)

    def opp(self, i):
        return 1 - i

    def find(self, uid):
        for pi, p in enumerate(self.P):
            for zone in (p.chars, p.items, p.locs):
                for c in zone:
                    if c.uid == uid:
                        return pi, zone, c
        return None, None, None

    def decider(self):
        """Index of player that must decide now."""
        if self.phase == "mulligan":
            return (self.first + self.mull_idx) % 2
        return self.active

    # --------------------------------------------------------- derived stats
    def strength(self, pi, c):
        s = c.d.S + c.tmpS
        if c.key == "diablo_servant" and any(x.d.villain for x in self.P[pi].chars):
            s += 2
        return s

    def lore_of(self, pi, c):
        p = self.P[pi]
        if c.d.type == "loc":
            l = c.d.L
            if c.key == "paradise" and any(x.loc == c.uid for x in p.chars):
                l += 3
            return l
        l = c.d.L
        if c.key == "diablo_servant" and any(x.d.villain for x in p.chars):
            l += 1
        if c.key == "ariel":
            l += len({i.key for i in p.items})
        if c.key == "tamatoa_shiny":
            l += len(p.items)
        return max(l, 0)

    def char_cost(self, c):
        return c.d.cost

    # ---------------------------------------------------------------- draws
    def draw(self, pi, n=1):
        p = self.P[pi]
        for _ in range(n):
            if not p.deck:
                return
            p.hand.append(p.deck.pop())
            # Diablo – Devoted Herald (opponent's exerted herald)
            if pi == self.active:
                o = self.P[1 - pi]
                for h in o.chars:
                    if h.key == "diablo_herald" and h.exerted and len(o.deck) > 6:
                        if o.deck:
                            o.hand.append(o.deck.pop())

    # ---------------------------------------------------------------- lore
    def gain_lore(self, pi, n, src=""):
        if n <= 0 or self.winner is not None:
            return
        self.P[pi].lore += n
        if self.P[pi].stats is not None:
            self.P[pi].stats[src] = self.P[pi].stats.get(src, 0) + n
        if self.P[pi].lore >= 20:
            self.winner = pi
            self.win_reason = "lore"
            self.phase = "over"

    # ------------------------------------------------------- banish / leave
    def banish(self, uid):
        pi, zone, c = self.find(uid)
        if c is None:
            return
        p = self.P[pi]
        zone.remove(c)
        p.discard.extend(c.under)
        p.discard.append(c.key)
        if c.d.type == "loc":
            for x in p.chars:
                if x.loc == uid:
                    x.loc = None
        self.ev("banish", c.key, pi)

    def to_hand(self, uid):
        pi, zone, c = self.find(uid)
        if c is None:
            return
        p = self.P[pi]
        zone.remove(c)
        p.hand.append(c.key)
        p.hand.extend(c.under)  # 8.9.7: cards underneath move to the same zone
        p.known.append(c.key)
        p.known.extend(c.under)
        if c.d.type == "char":
            pass

    def state_check(self):
        for pi in (0, 1):
            p = self.P[pi]
            for c in list(p.chars) + list(p.locs):
                if c.damage >= c.d.W:
                    self.banish(c.uid)

    def damage(self, uid, n):
        pi, zone, c = self.find(uid)
        if c is None or n <= 0:
            return
        c.damage += n

    # ------------------------------------------------------- targeting helpers
    def targetable_opp_chars(self, pi):
        """Chars of opponent of pi that pi may choose with effects (ward)."""
        return [c for c in self.P[1 - pi].chars if not c.d.ward]

    def all_choosable_chars(self, pi):
        return list(self.P[pi].chars) + self.targetable_opp_chars(pi)

    # ---------------------------------------------------------- mulligan
    def do_mulligan(self, put_back):
        """Mulligan for the current decider; starts the game after both."""
        pi = self.decider()
        self.ev("mulligan", pi, tuple(put_back), tuple(self.P[pi].hand))
        self.mulligan(pi, put_back)
        self.ev("opening", pi, tuple(self.P[pi].hand))
        self.mull_idx += 1
        if self.mull_idx == 2:
            self.start_game()

    def mulligan(self, pi, put_back):
        p = self.P[pi]
        p.mull_n = len(put_back)
        for k in put_back:
            p.hand.remove(k)
            p.deck.insert(0, k)  # bottom of deck
        for _ in range(len(put_back)):
            p.hand.append(p.deck.pop())
        if put_back:
            self.rng.shuffle(p.deck)

    # ------------------------------------------------------------ turn flow
    def start_game(self):
        self.phase = "main"
        self.active = self.first
        self.start_turn()

    def start_turn(self):
        self.turn += 1
        pi = self.active
        p = self.P[pi]
        o = self.P[1 - pi]
        p.turns_taken += 1
        p.played = 0
        # ready
        for z in (p.chars, p.items, p.locs):
            for c in z:
                c.exerted = False
        p.ink_ready = p.ink
        # effects until start of this player's next turn end (locks on opponent)
        o.lock_actions = False
        o.lock_items = False
        # set
        for c in p.chars:
            c.dry = True
        for l in p.locs:
            self.gain_lore(pi, self.lore_of(pi, l), "location")
        if self.winner is not None:
            return
        # draw
        if not (self.turn == 1):
            self.draw(pi)
        p.ink_used = 0
        p.ink_extra = 0
        self.ending = False

    def end_turn_finish(self):
        pi = self.active
        p = self.P[pi]
        p.hist = p.hist + ((p.ink, p.ink_ready, len(p.hand), p.ink_used, p.played),)
        if self.log_on:
            self.snaps.append((self.turn, pi, self.P[0].lore, self.P[1].lore, self.P[0].ink, self.P[1].ink,
                               len(self.P[0].chars), len(self.P[1].chars), len(self.P[0].hand), len(self.P[1].hand)))
        for pl in self.P:
            for z in (pl.chars,):
                for c in z:
                    c.tmpS = 0; c.rush_t = False; c.alert_t = False; c.noquest_t = False
        if not p.deck:
            self.winner = 1 - pi
            self.win_reason = "deckout"
            self.phase = "over"
            return
        self.active = 1 - pi
        self.start_turn()

    # ------------------------------------------------------- legal actions
    def legal_actions(self):
        if self.winner is not None:
            return []
        if self.phase == "mulligan":
            raise IllegalAction("use mulligan()")
        if self.pending:
            return self.pending_options()
        pi = self.active
        p = self.P[pi]
        o = self.P[1 - pi]
        acts = []
        # ink
        if p.ink_used < 1 + p.ink_extra:
            for k in set(p.hand):
                if DEFS[k].inkable:
                    acts.append(("ink", k))
        # play cards
        seen = set()
        for k in p.hand:
            if k in seen:
                continue
            seen.add(k)
            acts.extend(self._play_options(pi, k))
        # quest
        for c in p.chars:
            if not c.exerted and c.dry and not c.d.reckless and not c.noquest_t:
                acts.append(("quest", c.uid))
        # challenge
        for c in p.chars:
            if c.exerted or not (c.dry or c.d.rush or c.rush_t):
                continue
            for t in self.challenge_targets(pi, c):
                acts.append(("challenge", c.uid, t))
        # move to location
        for l in p.locs:
            if p.ink_ready >= l.d.move:
                for c in p.chars:
                    if c.loc != l.uid:
                        acts.append(("move", c.uid, l.uid))
        # activated abilities
        acts.extend(self._activate_options(pi))
        # end turn (reckless restriction 8.6.3)
        if not self._reckless_blocks_end(pi):
            acts.append(("end",))
        return acts

    def _reckless_blocks_end(self, pi):
        for c in self.P[pi].chars:
            if c.d.reckless and not c.exerted and (c.dry or c.rush_t) and self.challenge_targets(pi, c):
                return True
        return False

    def challenge_targets(self, pi, c):
        o = self.P[1 - pi]
        protect_villains = any(x.key == "diablo_servant" and x.exerted for x in o.chars)
        res = []
        for t in o.chars:
            if not t.exerted:
                continue
            if t.d.evasive and not (c.d.evasive or c.alert_t):
                continue
            if protect_villains and t.d.villain:
                continue
            res.append(t.uid)
        for l in o.locs:
            res.append(l.uid)
        return res

    def _song_targets(self, pi, key):
        """Returns list of target tuples for a song/action effect."""
        o = self.P[1 - pi]
        if key in ("raging_fire", "storm"):
            t = [c.uid for c in self.targetable_opp_chars(pi)]
            return t if t else ([None] if key == "storm" else [])
        if key == "touch_sky":
            p = self.P[pi]
            t = [(c.uid, l.uid) for l in p.locs for c in p.chars if c.loc != l.uid]
            return t if t else [None]
        if key == "brawl":
            return [c.uid for c in self.all_choosable_chars(pi)
                    if self.strength(self.owner_of(c.uid), c) <= 2 and self.owner_of(c.uid) != pi]
        if key == "hide_away":
            res = [c.uid for c in o.items + o.locs]
            res += [c.uid for c in self.P[pi].items]
            return res
        return [None]

    def owner_of(self, uid):
        return self.find(uid)[0]

    def _play_options(self, pi, k):
        p = self.P[pi]
        d = DEFS[k]
        acts = []
        if d.type == "action" and p.lock_actions:
            return acts
        if d.type == "item" and p.lock_items:
            return acts
        cost = d.cost
        if k == "liquidator" and p.turns_taken == 1 and self.first != pi:
            cost -= 1
        targets = self._song_targets(pi, k) if d.type == "action" else [None]
        if d.type == "action" and not targets:
            return acts
        if p.ink_ready >= cost:
            for t in targets:
                acts.append(("play", k, "ink", None, t))
        if d.song:
            for c in p.chars:
                if not c.exerted and c.dry and c.d.cost >= d.cost:
                    for t in targets:
                        acts.append(("play", k, "sing", c.uid, t))
        if k == "diablo_herald":
            actions_in_hand = {x for x in p.hand if DEFS[x].type == "action"}
            for c in p.chars:
                if c.d.base_name == "ディアブロ":
                    for a in actions_in_hand:
                        acts.append(("play", k, "shift", c.uid, a))
        if k == "sisu" and p.ink_ready >= 6:
            for c in p.chars:
                if c.key == "sisu":
                    acts.append(("play", k, "shift", c.uid, None))
        if k == "belle":
            for it in {i.key: i for i in p.items}.values():
                acts.append(("play", k, "belle", it.uid, None))
        if k == "scrooge":
            if sum(1 for i in p.items if not i.exerted) >= 4:
                acts.append(("play", k, "scrooge", None, None))
        return acts

    def _activate_options(self, pi):
        p = self.P[pi]
        acts = []
        done = set()
        for it in p.items:
            sig = (it.key, it.exerted)
            if sig in done:
                continue
            done.add(sig)
            k = it.key
            if k == "orb" and p.ink_ready >= 1:
                for c in p.chars:
                    if not c.exerted:
                        acts.append(("act", it.uid, c.uid))
            elif k == "pawpsicle":
                for c in p.chars:
                    if c.damage > 0:
                        acts.append(("act", it.uid, c.uid))
            elif k == "basil" and not it.exerted and p.ink_ready >= 2 and p.deck:
                acts.append(("act", it.uid, None))
            elif k == "inkrunner" and not it.exerted and p.ink_ready >= 1:
                for c in p.chars:
                    if not c.exerted and not c.alert_t:
                        acts.append(("act", it.uid, c.uid))
            elif k == "trap" and not it.exerted:
                for c in self.targetable_opp_chars(pi):
                    acts.append(("act", it.uid, c.uid))
            elif k == "quill" and not it.exerted:
                for h in set(p.hand):
                    acts.append(("act", it.uid, h))
            elif k == "dime" and not it.exerted and p.ink_ready >= 2:
                best = {}
                for c in p.chars:
                    best.setdefault(self.lore_of(pi, c), c.uid)
                for l, u in best.items():
                    if l > 0:
                        acts.append(("act", it.uid, u))
        return acts

    # ---------------------------------------------------- pending decisions
    def push(self, kind, **kw):
        kw["kind"] = kind
        self.pending.append(kw)

    def pending_options(self):
        pd = self.pending[0]
        pi = self.active
        p = self.P[pi]
        k = pd["kind"]
        opts = [("choose", None)]
        if k == "muse":
            for c in self.all_choosable_chars(pi):
                if self.strength(self.owner_of(c.uid), c) <= 2:
                    opts.append(("choose", c.uid))
        elif k == "ursula_replay":
            song = pd["song"]
            if song in p.discard and not p.lock_actions:
                for t in self._song_targets(pi, song):
                    opts.append(("choose", ("replay", t)))
        elif k == "maxgoof":
            if p.ink_ready >= 1:
                for s in {x for x in p.discard if DEFS[x].song and DEFS[x].cost <= 3}:
                    opts.append(("choose", s))
        elif k == "coil":
            for c in self.all_choosable_chars(pi):
                if self.owner_of(c.uid) != pi:
                    opts.append(("choose", c.uid))
        elif k == "maurice":
            if p.ink_ready >= 1 and p.deck:
                opts.append(("choose", "draw"))
        elif k == "tamatoa_play":
            if not p.lock_items:
                for x in set(p.hand):
                    if DEFS[x].type == "item":
                        opts.append(("choose", x))
        elif k == "elinor":
            t = self.targetable_opp_chars(pi)
            if t:
                opts = [("choose", c.uid) for c in t]
        elif k == "search":
            for x in set(pd["cards"]):
                if DEFS[x].type == "item":
                    opts.append(("choose", x))
        elif k == "return_item":
            for x in set(p.discard):
                if DEFS[x].type == "item":
                    opts.append(("choose", x))
        elif k == "scar_ready":
            opts.append(("choose", "ready"))
        else:
            raise IllegalAction(k)
        return opts

    def resolve_pending(self, choice):
        pd = self.pending.pop(0)
        pi = self.active
        p = self.P[pi]
        k = pd["kind"]
        v = choice
        if k == "muse":
            if v is not None:
                self.ev("muse_bounce", self.find(v)[2].key)
                self.to_hand(v)
        elif k == "ursula_replay":
            if v is not None:
                song = pd["song"]
                p.discard.remove(song)
                self.ev("ursula_replay", song)
                self._resolve_action(pi, song, v[1], to_bottom=True)
        elif k == "maxgoof":
            if v is not None:
                p.ink_ready -= 1
                p.discard.remove(v)
                p.hand.append(v)
                p.known.append(v)
        elif k == "coil":
            if v is not None:
                _, _, c = self.find(v)
                if c is not None:
                    c.tmpS -= 2
        elif k == "maurice":
            if v is not None:
                p.ink_ready -= 1
                self.draw(pi)
        elif k == "tamatoa_play":
            if v is not None:
                p.lose(v)
                self._enter_item(pi, v)
        elif k == "elinor":
            if v is not None:
                self.damage(v, 1)
                self.state_check()
            self.gain_lore(pi, 1, "elinor")
            self.draw(pi)
        elif k == "search":
            cards = list(pd["cards"])
            if v is not None:
                cards.remove(v)
                p.hand.append(v)
                p.known.append(v)
            self.rng.shuffle(cards)
            for x in cards:
                p.deck.insert(0, x)
        elif k == "return_item":
            if v is not None:
                p.discard.remove(v)
                p.hand.append(v)
                p.known.append(v)
                if pd.get("more", 0) > 0:
                    self.pending.insert(0, {"kind": "return_item", "more": pd["more"] - 1})
        elif k == "scar_ready":
            if v is not None:
                _, _, c = self.find(pd["uid"])
                if c is not None:
                    c.exerted = False
                    c.noquest_t = True
        self._after_action()

    # ---------------------------------------------------------------- step
    def step(self, a):
        if self.winner is not None:
            raise IllegalAction("game over")
        if self.pending:
            if a[0] != "choose":
                raise IllegalAction(a)
            self.resolve_pending(a[1])
            return
        t = a[0]
        pi = self.active
        p = self.P[pi]
        if t == "ink":
            p.lose(a[1])
            p.ink += 1
            p.ink_ready += 1
            p.ink_used += 1
            p.inked.append(a[1])
            self.ev("ink", a[1])
            self._on_inkwell(pi)
        elif t == "play":
            self._play(pi, a)
        elif t == "quest":
            _, _, c = self.find(a[1])
            c.exerted = True
            self.ev("quest", c.key)
            self.gain_lore(pi, self.lore_of(pi, c), "quest")
            if self.winner is None:
                if c.key == "tamatoa_gorgeous":
                    self.push("tamatoa_play")
                if c.key == "tamatoa_shiny":
                    self.push("return_item", more=0)
        elif t == "challenge":
            self._challenge(pi, a[1], a[2])
        elif t == "move":
            _, _, c = self.find(a[1])
            _, _, l = self.find(a[2])
            p.ink_ready -= l.d.move
            c.loc = l.uid
            self.ev("move", c.key)
        elif t == "act":
            self._activate(pi, a)
        elif t == "end":
            self.ev("end")
            self.ending = True
            nexh = sum(1 for c in p.chars if c.exerted)
            for c in p.chars:
                if c.key == "elinor" and nexh >= 3:
                    self.push("elinor")
        else:
            raise IllegalAction(a)
        self._after_action()

    def _after_action(self):
        self.state_check()
        if self.winner is not None:
            return
        if self.ending and not self.pending:
            self.end_turn_finish()

    # --------------------------------------------------------------- play
    def _on_inkwell(self, pi):
        for it in self.P[pi].items:
            if it.key == "coil":
                self.push("coil")

    def _enter_item(self, pi, k):
        """Item enters play (paid or free). Handles item triggers."""
        p = self.P[pi]
        other_names = {i.key for i in p.items}
        c = self.new_card(k)
        if k == "trap":
            c.exerted = True
        p.items.append(c)
        self.ev("enter", k)
        if k == "pawpsicle" and len(p.deck) > 6:
            self.draw(pi)
        if k == "inkrunner":
            self.draw(pi)
        for x in p.chars:
            if x.key == "ariel" and k not in other_names:
                self.draw(pi)
        for it in p.items:
            if it.key == "maurice" and it is not c:
                self.push("maurice")

    def _play(self, pi, a):
        _, k, mode, arg, target = a
        p = self.P[pi]
        d = DEFS[k]
        # pay
        if mode == "ink":
            cost = d.cost
            if k == "liquidator" and p.turns_taken == 1 and self.first != pi:
                cost -= 1
            if p.ink_ready < cost:
                raise IllegalAction(a)
            p.ink_ready -= cost
        elif mode == "sing":
            _, _, singer = self.find(arg)
            singer.exerted = True
        elif mode == "shift":
            if k == "sisu":
                p.ink_ready -= 6
            else:
                p.lose(target)
                p.discard.append(target)
        elif mode == "belle":
            self.banish(arg)
        elif mode == "scrooge":
            order = ["maurice", "coil", "orb", "pawpsicle", "dime", "basil", "inkrunner", "quill", "trap"]
            ready = sorted([i for i in p.items if not i.exerted], key=lambda i: order.index(i.key) if i.key in order else len(order))   # stand-in items last
            for i in ready[:4]:
                i.exerted = True
        p.lose(k)
        p.played += 1
        self.ev("play", k, mode)
        if d.type == "char":
            c = self.new_card(k)
            if mode == "shift":
                _, zone, base = self.find(arg)
                c.under = base.under + [base.key]
                c.exerted = base.exerted
                c.dry = base.dry
                c.damage = base.damage
                c.loc = base.loc
                c.tmpS = base.tmpS
                zone.remove(base)
            p.chars.append(c)
            self._on_play_char(pi, c)
        elif d.type == "item":
            self._enter_item(pi, k)
        elif d.type == "loc":
            p.locs.append(self.new_card(k))
        elif d.type == "action":
            self._resolve_action(pi, k, target, sung_by=arg if mode == "sing" else None)

    def _enter_item_from_hand(self, pi, k):
        self._enter_item(pi, k)

    def _on_play_char(self, pi, c):
        p = self.P[pi]
        o = self.P[1 - pi]
        k = c.key
        if k == "ursula_dec":
            if "be_prepared" in o.hand:
                o.lose("be_prepared")
                o.discard.append("be_prepared")
                self.ev("discard_song", "be_prepared")
            o.known = list(o.hand)   # the opponent revealed their hand
        elif k == "diablo_spy":
            # "may look at each opponent's hand": the cards seen are known to
            # this player from now on (public-information tracking, hand.py)
            o.known = list(o.hand)
        elif k in ("toulouse", "pete"):
            o.lock_actions = True
        elif k == "max_goof":
            self.push("maxgoof")
        elif k == "scrooge":
            top = []
            for _ in range(min(4, len(p.deck))):
                top.append(p.deck.pop())
            self.push("search", cards=top)
        elif k == "tamatoa_gorgeous":
            self.push("return_item", more=1)
        elif k == "tamatoa_shiny":
            self.push("return_item", more=0)
        elif k == "sisu":
            for t in list(o.chars):
                if self.strength(1 - pi, t) <= 2:
                    self.banish(t.uid)
                    self.ev("sisu_kill", t.key)

    def _resolve_action(self, pi, k, target, sung_by=None, to_bottom=False):
        p = self.P[pi]
        o = self.P[1 - pi]
        if k == "ancient_ways":
            o.lock_actions = True
            o.lock_items = True
        elif k == "touch_sky":
            if target is not None:
                cu, lu = target
                _, _, c = self.find(cu)
                _, _, l = self.find(lu)
                if c is not None and l is not None:
                    c.loc = l.uid
                    self.draw(pi, self.lore_of(pi, l))
        elif k == "malicious":
            for c in list(o.chars):
                self.damage(c.uid, 1)
        elif k == "raging_fire":
            if target is not None:
                self.damage(target, len(p.chars))
        elif k == "storm":
            if target is not None:
                self.damage(target, 2)
            self.draw(pi)
        elif k == "hide_away":
            if target is not None:
                tpi, zone, c = self.find(target)
                if c is not None:
                    zone.remove(c)
                    tp = self.P[tpi]
                    for x in tp.chars:
                        if x.loc == c.uid:
                            x.loc = None
                    tp.ink += 1
                    tp.inked.append(c.key)
                    tp.discard.extend(c.under)
                    if tpi == pi:
                        self._on_inkwell(pi)
                    self.ev("hide_away", c.key)
        elif k == "azurite":
            p.ink_extra += 1
            self.draw(pi)
        elif k == "brawl":
            if target is not None:
                self.banish(target)
        elif k == "be_prepared":
            for pl in self.P:
                for c in list(pl.chars):
                    self.banish(c.uid)
        else:
            raise IllegalAction("unknown action " + k)
        if to_bottom:
            p.deck.insert(0, k)
        else:
            p.discard.append(k)
        self.state_check()
        if DEFS[k].song:
            # Muses: whenever you play a song
            for m in p.chars:
                if m.key == "muses":
                    self.pending.append({"kind": "muse"})
            if sung_by is not None:
                _, _, s = self.find(sung_by)
                if s is not None and s.key == "ursula_all" and not to_bottom:
                    self.pending.insert(0, {"kind": "ursula_replay", "song": k})

    def _challenge(self, pi, au, du):
        _, _, a = self.find(au)
        dpi, _, d = self.find(du)
        a.exerted = True
        sa = max(0, self.strength(pi, a))
        self.ev("challenge", a.key, d.key)
        if d.d.type == "loc":
            d.damage += sa
        else:
            sd = max(0, self.strength(dpi, d))
            d.damage += sa
            a.damage += sd
        killed = d.d.type == "char" and d.damage >= d.d.W
        self.state_check()
        if killed and a.key == "scar" and self.find(au)[2] is not None:
            self.push("scar_ready", uid=au)

    def _activate(self, pi, a):
        p = self.P[pi]
        _, iu, tgt = a
        _, _, it = self.find(iu)
        k = it.key
        self.ev("act", k)
        if k == "orb":
            p.ink_ready -= 1
            self.banish(iu)
            _, _, c = self.find(tgt)
            c.rush_t = True
            c.tmpS += 2
        elif k == "pawpsicle":
            self.banish(iu)
            _, _, c = self.find(tgt)
            c.damage = max(0, c.damage - 2)
        elif k == "basil":
            it.exerted = True
            p.ink_ready -= 2
            top = [p.deck.pop() for _ in range(min(3, len(p.deck)))]
            self.push("search", cards=top)
        elif k == "inkrunner":
            it.exerted = True
            p.ink_ready -= 1
            _, _, c = self.find(tgt)
            c.alert_t = True
        elif k == "trap":
            it.exerted = True
            self.banish(iu)
            _, _, c = self.find(tgt)
            if c is not None:
                c.tmpS -= 2
        elif k == "quill":
            it.exerted = True
            p.lose(tgt)
            p.ink += 1
            p.ink_ready += 1
            p.inked.append(tgt)
            self.ev("ink_quill", tgt)
            self._on_inkwell(pi)
        elif k == "dime":
            it.exerted = True
            p.ink_ready -= 2
            _, _, c = self.find(tgt)
            self.gain_lore(pi, self.lore_of(pi, c), "dime")
        else:
            raise IllegalAction(a)

    # ----------------------------------------------------------- rendering
    def describe(self, a):
        def nm(u):
            if u is None:
                return "-"
            if isinstance(u, str):
                return DEFS[u].jp if u in DEFS else u
            if isinstance(u, tuple):
                return "→".join(nm(x) for x in u)
            _, _, c = self.find(u)
            return DEFS[c.key].jp if c else str(u)
        t = a[0]
        if t == "ink":
            return f"インク: {nm(a[1])}"
        if t == "play":
            m = {"ink": "", "sing": f"（{nm(a[3])}が歌う）", "shift": f"（{nm(a[3])}に変身）",
                 "belle": f"（{nm(a[3])}を退場）", "scrooge": "（アイテム4つエグザート）"}[a[2]]
            tgt = "" if a[4] is None or a[2] == "shift" else f" 対象:{nm(a[4])}"
            return f"プレイ: {nm(a[1])}{m}{tgt}"
        if t == "quest":
            return f"クエスト: {nm(a[1])}"
        if t == "challenge":
            return f"チャレンジ: {nm(a[1])} → {nm(a[2])}"
        if t == "move":
            return f"移動: {nm(a[1])} → {nm(a[2])}"
        if t == "act":
            return f"起動: {nm(a[1])} 対象:{nm(a[2])}"
        if t == "end":
            return "ターン終了"
        if t == "choose":
            kind = self.pending[0]["kind"] if self.pending else "?"
            return f"選択[{kind}]: {nm(a[1])}"
        return str(a)
