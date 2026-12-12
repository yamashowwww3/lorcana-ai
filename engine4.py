"""Headless Disney Lorcana engine for four decks:
Emerald/Steel (ES), Ruby/Sapphire (RS), Amber/Emerald (AE), Amber/Ruby (AR).
Any two of them can play (Game(decks=("AE", "RS"))); the default is ES vs RS,
which plays exactly as engine.py.

Rules follow the Japanese Comprehensive Rules v2.3.0 (2026-10-16) and the
official Q&A of the cards (data/qa/). Only the cards of the four decks are
implemented; anything else raises.

Decisions are exposed as `legal_actions()` -> list of hashable tuples and
`step(action)`. Choices inside effects (targets, "may" options) are exposed
as pending decisions of the active player, so the AI decides them too.
"""
import json
import os
import random
import re
import unicodedata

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
    # Amber/Emerald
    "006_DLCS3_CAC_Kida_Atlantean_JA": "kida_atlantean",
    "206_DLCS9_QCAX_Aurora_HoldingCourt_JA": "aurora",
    "033_DLCS8_RCEA_Lady_DecisiveDog_JA": "lady_decisive",
    "078_DLCS9_UCEX_BobbyZimuruski_SprayCheeseKid_JA": "bobby",
    "074_DLCS10_Finnick_TinyTerror_JA": "finnick",
    "002_DLCS6_SAC_Lilo_EscapeArtist_JA": "lilo",
    "206_DLCS11_GrandmotherWillow_AncientAdvisor_JA": "willow",
    "018_DLCS13_MikeWazowski_HeroicClimber_JA": "mike",
    "110_DLCS7_RCEX_Tramp_EnterprisingDog_JA": "tramp_enterprising",
    "020_DLCS11_Nani_StageManager_JA": "nani",
    "077_DLCS3_UEC_KitCloudkicker_ToughGuy_JA": "kit",
    "206_DLCS3_EAC_Kida_ProtectorofAtlantis_JA": "kida_protector",
    "028_DLCS7_SCAE_Lady_MissParkAvenue_JA": "lady_park",
    "010_DLCS7_RCEA_Tramp_StreetSmartDog_JA": "tramp_street",
    "095_DLCS4_REA_UndertheSea_JA": "under_sea",
    # Amber/Ruby
    "003_DLCS2_RAC_Cinderella_BallroomSensation_JA": "cinderella",
    "114_DLCS5_CRC_TaffytaMuttonfudge_CrowdFavorite_JA": "taffyta_crowd",
    "140_DLCS13_BunchofBalloons_JA": "balloons",
    "135_DLCS5_RRL_SugarRushSpeedway_StartingLine_JA": "speedway_start",
    "017_DLCS5_CAC_FixItFelixJr_DelightedSightseer_JA": "felix",
    "025_DLCS11_Angel_SirenSinger_JA": "angel",
    "116_DLCS2_URC_MotherGothel_WitheredandWicked_JA": "gothel",
    "118_DLCS11_Beast_SnowfieldTroublemaker_JA": "beast",
    "130_DLCS2_RRA_TeethandAmbitions_JA": "teeth",
    "035_DLCS6_SAL_SugarRushSpeedway_FinishLine_JA": "speedway_finish",
    "142_DLCS13_CarlsHouse_FlyingHigh_JA": "carls_house",
    "125_DLCS11_Elsa_ConcernedSister_JA": "elsa",
    "120_DLCS6_SRC_MinnieMouse_PirateLookout_JA": "minnie",
    "130_DLCS6_URA_TheIslandsIPulledfromtheSea_JA": "islands",
    "018_DLCS1_LAC_Rapunzel_GiftedwithHealing_JA": "rapunzel",
    "117_DLCS5_URC_TaffytaMuttonfudge_SourSpeedster_JA": "taffyta_sour",
}

DECK_FILES = {"ES": "emerald_steel.json", "RS": "ruby_sapphire.json",
              "AE": "amber_emerald.json", "AR": "amber_ruby.json"}
SIDES = tuple(DECK_FILES)

TYPE_MAP = {"キャラクター": "char", "アクション": "action", "アイテム": "item", "ロケーション": "loc"}


class CardDef:
    __slots__ = ("key", "jp", "type", "cost", "inkable", "S", "W", "L", "move", "song",
                 "evasive", "ward", "reckless", "rush", "villain", "base_name", "text",
                 "classes", "royal", "shift", "singer", "together",
                 "challenger", "resist", "bodyguard", "support", "alert", "vanish", "proxy", "en")

    def __init__(self, raw):
        # raw["key"]: a stand-in card built by proxy4 (not one of the decks' files)
        self.key = raw.get("key") or KEYS[raw["card_file"]]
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
        self.classes = frozenset(raw.get("classifications", []))
        self.royal = bool(self.classes & {"プリンセス", "女王"})
        n = unicodedata.normalize("NFKC", t)
        m = re.search(r"<変身>(\d+)", n)
        self.shift = int(m.group(1)) if m else None      # ink shift cost (Diablo herald's shift is special)
        m = re.search(r"<歌声>(\d+)", n)
        self.singer = int(m.group(1)) if m else None
        m = re.search(r"<合唱>(\d+)", n)
        self.together = int(m.group(1)) if m else None
        # keywords none of the four decks has (stand-in cards use them)
        m = re.search(r"<挑戦者>\s*\+?(\d+)", n)
        self.challenger = int(m.group(1)) if m else 0
        m = re.search(r"<耐久>\s*\+?(\d+)", n)
        self.resist = int(m.group(1)) if m else 0
        self.bodyguard = "<ボディガード>" in n
        self.support = "<サポート>" in n
        self.alert = "<警戒>" in n
        self.vanish = "<消散>" in n
        self.proxy = bool(raw.get("proxy"))
        self.en = raw.get("en")


# Where the Japanese card data (data/*.json, kept as fetched) differs from the card as played,
# the game's number wins. Beast - Snowfield Troublemaker: willpower 5 in the data, 1 on duels.ink
# (banished by 2 damage in a game on 12/12); a 2-cost Rush that takes no damage when challenging
# from a location is a 3/1 card. Until 12/12 the AR games were played with a 3/5.
STAT_FIXES = {"beast": {"W": 1}}


def load_decks():
    defs, decks = {}, {}
    for side, fn in DECK_FILES.items():
        d = json.load(open(os.path.join(DATA, fn), encoding="utf-8"))
        lst = []
        for raw in d["cards"]:
            cd = CardDef(raw)
            for attr, v in STAT_FIXES.get(cd.key, {}).items():
                setattr(cd, attr, v)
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
                 "tmpS", "rush_t", "alert_t", "noquest_t", "nt0", "nt1", "once", "chal_t", "rchal_t")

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
        self.nt0 = 0             # -S until the start of player 0's next turn (Kida)
        self.nt1 = 0             # same, player 1
        self.once = False        # a "once per turn" ability was used this turn
        self.chal_t = 0          # Challenger +N this turn (Merlin - Crab)
        self.rchal_t = False     # may challenge ready characters this turn (Cinderella - Stouthearted)
        # (for an item, `loc` is the location it affects: Bunch of Balloons)

    def clone(self):
        c = Card.__new__(Card)
        c.uid = self.uid; c.key = self.key; c.d = self.d; c.exerted = self.exerted; c.dry = self.dry
        c.damage = self.damage; c.loc = self.loc; c.under = list(self.under)
        c.tmpS = self.tmpS; c.rush_t = self.rush_t; c.alert_t = self.alert_t
        c.noquest_t = self.noquest_t
        c.nt0 = self.nt0; c.nt1 = self.nt1; c.once = self.once
        c.chal_t = self.chal_t; c.rchal_t = self.rchal_t
        return c


class Player:
    __slots__ = ("side", "deck", "hand", "ink", "ink_ready", "inked", "discard", "lore",
                 "chars", "items", "locs", "lock_actions", "lock_items",
                 "ink_used", "ink_extra", "turns_taken", "stats",
                 "known", "mull_n", "hist", "played", "next_royal", "next_loc", "next_char", "songs_t")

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
        self.next_royal = 0      # this turn, the next princess/queen costs this much less (Aurora)
        self.next_loc = 0        # this turn, the next location costs this much less (Elsa)
        self.next_char = 0       # this turn, the next character costs this much less (Akood et Emuti)
        self.songs_t = ()        # songs played this turn (Aurora - Delightful Musician)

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
        p.next_royal = self.next_royal; p.next_loc = self.next_loc
        p.next_char = self.next_char; p.songs_t = self.songs_t
        return p


class IllegalAction(Exception):
    pass


class Game:
    # per player: may Let the Storm Rage On target one's own character (the real rule: any chosen
    # character; drawing is strong, and Ursula - Deceiver of All plays it twice). Off by default:
    # the models were trained without it; play_game4 turns it on for an agent with self_target.
    self_target = (False, False)

    def __init__(self, seed=None, first=None, log=False, decks=("ES", "RS")):
        self.rng = random.Random(seed)
        self.P = [Player(decks[0], DECKS[decks[0]]), Player(decks[1], DECKS[decks[1]])]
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
        g.self_target = self.self_target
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
        s = c.d.S + c.tmpS - c.nt0 - c.nt1
        if c.key == "diablo_servant" and any(x.d.villain for x in self.P[pi].chars):
            s += 2
        # ---- environment decks (envdecks4)
        if c.key == "sisu_emb":
            s += len(self.P[1 - pi].hand)
        elif c.key == "namaari":
            s += len(self.P[pi].discard)
        if c.d.singer is not None and any(i.key == "speaker_stack" for i in self.P[pi].items):
            s += 1
        return s

    def willpower(self, pi, c):
        w = c.d.W
        if c.d.singer is not None and any(i.key == "speaker_stack" for i in self.P[pi].items):
            w += 1
        return w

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
        if c.key == "lady_decisive" and self.strength(pi, c) >= 3:
            l += 2
        if c.key == "powerline":
            l += sum(1 for x in p.chars if x is not c and x.d.singer is not None)
        return max(l, 0)

    def char_cost(self, c):
        return c.d.cost

    def sing_value(self, c):
        """Cost a character counts as when singing (Singer N)."""
        return c.d.singer if c.d.singer is not None else c.d.cost

    def play_cost(self, pi, k, shift=False):
        """Ink to pay to play card k from hand (or its ink shift cost)."""
        p = self.P[pi]
        d = DEFS[k]
        cost = d.shift if shift else d.cost
        if not shift:
            if k in ("liquidator", "angel") and p.turns_taken == 1 and self.first != pi:
                cost -= 1
            if k == "tramp_enterprising" and any(c.d.base_name == "レディ" for c in p.chars):
                cost -= 1
            if k == "tramp_street":
                cost -= len(p.chars)
        if d.type == "char":
            cost -= sum(1 for c in p.chars if c.key == "willow" and not c.once)
            cost -= p.next_char
            if d.royal:
                cost -= p.next_royal
        elif d.type == "loc":
            cost -= p.next_loc
        return max(0, cost)

    def _paid(self, pi, k):
        """One-shot cost reductions are used up by playing card k."""
        p = self.P[pi]
        d = DEFS[k]
        if d.type == "char":
            for c in p.chars:
                if c.key == "willow":
                    c.once = True
            p.next_char = 0
            if d.royal:
                p.next_royal = 0
        elif d.type == "loc":
            p.next_loc = 0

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
    def gain_lore(self, pi, n, src="", key=None):
        """key: the card the lore came from (logged with the source)."""
        if n <= 0 or self.winner is not None:
            return
        self.ev("lore", pi, src, n, key or src)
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
        if c.d.type == "char":
            if c.key == "diablo_raven":          # may draw a card
                self.draw(pi)
            if c.loc is not None:
                l = next((x for x in p.locs if x.uid == c.loc), None)
                if l is not None and l.key == "library":     # may draw a card
                    self.draw(pi)
            self._left_play(pi, c)

    def _left_play(self, pi, c):
        """A character left play (banished, returned to hand, put into the deck)."""
        k = c.key
        if k == "merlin_crab":
            if pi == self.active:     # chosen character gains Challenger +3 this turn
                self.push("crab")
        elif k == "merlin_rabbit":    # may draw a card
            self.draw(pi)
        elif k == "merlin_goat":
            self.gain_lore(pi, 1, "merlin_goat", k)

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
            self._left_play(pi, c)

    def state_check(self):
        for pi in (0, 1):
            p = self.P[pi]
            for c in list(p.chars) + list(p.locs):
                if c.damage >= self.willpower(pi, c):
                    self.banish(c.uid)

    def damage(self, uid, n, deal=True):
        """Damage to a card. deal=False: damage counters are put (Resist
        does not reduce them)."""
        pi, zone, c = self.find(uid)
        if c is None:
            return
        if deal:
            n -= c.d.resist
        if n <= 0:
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
        p.next_royal = 0
        p.next_loc = 0
        p.next_char = 0
        p.songs_t = ()
        for pl in self.P:
            for z in (pl.chars, pl.items, pl.locs):
                for c in z:
                    c.once = False
        # ready
        for z in (p.chars, p.items, p.locs):
            for c in z:
                c.exerted = False
        p.ink_ready = p.ink
        # effects until start of this player's next turn end (locks on opponent, Kida's -S)
        o.lock_actions = False
        o.lock_items = False
        for pl in self.P:
            for c in pl.chars:
                if pi == 0:
                    c.nt0 = 0
                else:
                    c.nt1 = 0
        # set
        for c in p.chars:
            c.dry = True
        for l in p.locs:
            self.gain_lore(pi, self.lore_of(pi, l), "location", l.key)
        if self.winner is not None:
            return
        # start-of-turn abilities (environment decks)
        for c in list(p.chars):
            if c.key == "beast_tragic":
                if c.damage == 0:
                    self.draw(pi)
                else:
                    c.tmpS += 4
            elif c.key == "namaari":
                self.push("bobby")       # may draw a card, then choose and discard a card
        for l in p.locs:
            if l.key == "queens_castle":
                self.draw(pi, sum(1 for c in p.chars if c.loc == l.uid))
        # draw
        if not (self.turn == 1):
            self.draw(pi)
        p.ink_used = 0
        p.ink_extra = 0
        self.ending = False
        # Lilo - Escape Artist: at the start of your turn, if she is in your
        # discard, you may play her (paying her cost, Q&A set6-no2-1), exerted.
        for _ in range(p.discard.count("lilo")):
            self.push("lilo")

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
                    c.chal_t = 0; c.rchal_t = False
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
            if c.exerted or not (c.dry or self.has_rush(c)):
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

    def _move(self, pi, c, l):
        """Character c moves to location l (paid or free)."""
        prev = c.loc
        c.loc = l.uid
        self.ev("move", c.key)
        if c.key == "taffyta_sour" and not c.once:
            c.once = True
            self.gain_lore(pi, 2, "taffyta", c.key)
        if l.key == "speedway_finish" and prev is not None and prev != l.uid:
            self.push("finish", uid=l.uid)

    def _reckless_blocks_end(self, pi):
        for c in self.P[pi].chars:
            if c.d.reckless and not c.exerted and (c.dry or self.has_rush(c)) and self.challenge_targets(pi, c):
                return True
        return False

    def has_rush(self, c):
        """Rush (printed or gained), unless Flash - Efficient Clerk is in play: all
        characters lose Rush and can't gain it."""
        if not (c.d.rush or c.rush_t):
            return False
        return not any(x.key == "flash" for pl in self.P for x in pl.chars)

    def challenge_targets(self, pi, c):
        o = self.P[1 - pi]
        protect_villains = any(x.key == "diablo_servant" and x.exerted for x in o.chars)
        res = []
        guards = []
        alert = c.d.evasive or c.d.alert or c.alert_t
        for t in o.chars:
            if not t.exerted and not c.rchal_t:
                continue
            if t.d.evasive and not alert:
                continue
            if protect_villains and t.d.villain:
                continue
            res.append(t.uid)
            if t.d.bodyguard:
                guards.append(t.uid)
        if guards:                   # Bodyguard: must be challenged first if able
            res = guards
        for l in o.locs:
            if not alert and any(
                    it.key == "balloons" and it.loc == l.uid for it in o.items):
                continue
            res.append(l.uid)
        return res

    def _song_targets(self, pi, key):
        """Returns list of target tuples for a song/action effect."""
        o = self.P[1 - pi]
        if key in ("raging_fire", "storm"):
            t = [c.uid for c in self.targetable_opp_chars(pi)]
            if key == "storm" and self.self_target[pi]:
                t += [c.uid for c in self.P[pi].chars]      # one's own character: 2 damage for the draw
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
        if key == "zeus":          # 5 damage to chosen character or location (opposing ones offered)
            return [c.uid for c in self.targetable_opp_chars(pi)] + [l.uid for l in o.locs]
        if key == "beyond_horizon":   # chosen players discard their hands and draw 3
            return ["opp", "me", "both"]
        if key == "teeth":
            # deal 2 to one of yours to deal 2 to another character; only
            # opposing targets are offered (hurting a second own character
            # is never wanted), own payers deduplicated by state.
            others = [c.uid for c in self.targetable_opp_chars(pi)]
            if not others:
                return []
            payers, seen = [], set()
            for c in self.P[pi].chars:
                k = (c.key, c.damage, c.exerted, c.dry, c.loc is not None, c.tmpS)
                if k not in seen:
                    seen.add(k)
                    payers.append(c.uid)
            return [(m, t) for m in payers for t in others] or [None]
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
        cost = self.play_cost(pi, k)
        targets = self._song_targets(pi, k) if d.type == "action" else [None]
        if d.type == "action" and not targets:
            return acts
        if p.ink_ready >= cost:
            for t in targets:
                acts.append(("play", k, "ink", None, t))
        if d.song:
            for c in p.chars:
                if not c.exerted and c.dry and self.sing_value(c) >= d.cost:
                    for t in targets:
                        acts.append(("play", k, "sing", c.uid, t))
            if d.together:
                for grp in self._together_groups(pi, d.together):
                    for t in targets:
                        acts.append(("play", k, "together", grp, t))
        if k == "diablo_herald":
            actions_in_hand = {x for x in p.hand if DEFS[x].type == "action"}
            for c in p.chars:
                if c.d.base_name == "ディアブロ":
                    for a in actions_in_hand:
                        acts.append(("play", k, "shift", c.uid, a))
        if d.shift is not None and p.ink_ready >= self.play_cost(pi, k, shift=True):
            for c in p.chars:
                if c.d.base_name == d.base_name:
                    acts.append(("play", k, "shift", c.uid, None))
        if k == "belle":
            for it in {i.key: i for i in p.items}.values():
                acts.append(("play", k, "belle", it.uid, None))
        if k == "scrooge":
            if sum(1 for i in p.items if not i.exerted) >= 4:
                acts.append(("play", k, "scrooge", None, None))
        return acts

    def _together_groups(self, pi, need):
        """Sing Together: minimal groups (2+) of ready dry characters whose
        costs add up to `need`, one per distinct group of cards."""
        cands = [c for c in self.P[pi].chars if not c.exerted and c.dry]
        vals = [self.sing_value(c) for c in cands]
        if sum(vals) < need:
            return []
        res, seen = [], set()
        n = len(cands)
        for mask in range(3, 1 << n):
            idx = [i for i in range(n) if mask >> i & 1]
            if len(idx) < 2:
                continue
            tot = sum(vals[i] for i in idx)
            if tot < need or any(tot - vals[i] >= need for i in idx):
                continue
            key = tuple(sorted((cands[i].key, cands[i].damage, cands[i].loc is not None) for i in idx))
            if key in seen:
                continue
            seen.add(key)
            res.append(tuple(sorted(cands[i].uid for i in idx)))
        return res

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
            elif k == "balloons" and p.ink_ready >= 3:
                acts.append(("act", it.uid, None))
            elif k == "guidebook" and not it.exerted and p.ink_ready >= 1 and p.deck:
                acts.append(("act", it.uid, None))     # [EXERT], 1 ink, banish it: draw 2
        # characters' abilities (environment decks)
        dumbo = any(c.key == "dumbo" for c in p.chars)
        if p.ink_ready >= 1:
            seen = set()
            for c in p.chars:
                if dumbo and not c.exerted and c.dry and (c.key == "dumbo" or c.d.evasive):
                    # Dumbo, and your other Evasive characters: [EXERT], 1 ink - draw a card, gain 1 lore
                    sig = (c.key, c.damage, c.loc is not None)
                    if sig not in seen:
                        seen.add(sig)
                        acts.append(("act", c.uid, "dumbo"))
                if c.key == "luisa_climber":
                    srcs = [x.uid for x in p.chars if x is not c and x.damage > 0] + [None]
                    opp = [x.uid for x in self.targetable_opp_chars(pi)]
                    for s in srcs:
                        if c.damage + (s is not None) >= 3:
                            for t in opp or [None]:
                                acts.append(("act", c.uid, (s, t)))
                        elif s is not None:
                            acts.append(("act", c.uid, (s, None)))
        # Heihei - At the Crosswalk: once a turn, at a location, move him to another one for free: 1 lore
        for c in p.chars:
            if c.key == "heihei_cross" and not c.once and c.loc is not None:
                for dst in p.locs:
                    if dst.uid != c.loc:
                        acts.append(("act", c.uid, ("heihei", dst.uid)))
        for l in p.locs:
            if l.once or len(p.locs) < 2:
                continue
            if l.key == "speedway_start":
                # exert a dry character here and deal 1 damage to it: move it for free
                # (it may be banished by that damage after moving: Q&A set5-no135-2)
                for c in p.chars:
                    if c.loc == l.uid and not c.exerted and c.dry:
                        for dst in p.locs:
                            if dst is not l:
                                acts.append(("act", l.uid, (c.uid, dst.uid)))
            elif l.key == "carls_house":
                for c in p.chars:
                    if c.loc == l.uid:
                        for dst in p.locs:
                            if dst is not l:
                                acts.append(("act", l.uid, (c.uid, dst.uid)))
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
            f = pd.get("f", "item")
            for x in set(pd["cards"]):
                d = DEFS[x]
                if f == "item":
                    ok = d.type == "item"
                elif f == "song":
                    ok = d.song
                elif f == "song_panda":
                    ok = d.song or x == "meilin"
                elif f == "any":
                    ok = True
                else:
                    ok = d.type == "char" and d.cost <= 2
                if ok:
                    opts.append(("choose", x))
        elif k == "return_item":
            for x in set(p.discard):
                if DEFS[x].type == "item":
                    opts.append(("choose", x))
        elif k == "scar_ready":
            opts.append(("choose", "ready"))
        elif k == "return_cheap":     # Lady - Miss Park Avenue
            for x in set(p.discard):
                if DEFS[x].type == "char" and DEFS[x].cost <= 2:
                    opts.append(("choose", x))
        elif k in ("bobby", "tramp_draw"):
            if p.deck:
                opts.append(("choose", "draw"))
        elif k == "discard":          # mandatory
            opts = [("choose", x) for x in sorted(set(p.hand))] or opts
        elif k in ("finnick", "kit"):
            if k == "kit" or p.ink_ready >= 2:
                for c in self.targetable_opp_chars(pi):
                    if self.strength(1 - pi, c) <= 2:
                        opts.append(("choose", c.uid))
        elif k == "lilo":
            if "lilo" in p.discard and p.ink_ready >= self.play_cost(pi, "lilo"):
                opts.append(("choose", "play"))
        elif k == "tramp_pump":       # chosen character of yours (mandatory)
            opts = [("choose", c.uid) for c in p.chars] or opts
        elif k == "ursula_pick":      # a song from the revealed hand (mandatory)
            o = self.P[1 - pi]
            opts = [("choose", x) for x in sorted({x for x in o.hand if DEFS[x].song})] or opts
        elif k == "rapunzel":
            for c in p.chars:
                if c.damage > 0:
                    opts.append(("choose", c.uid))
        elif k == "islands":          # search the deck for a location (mandatory if any)
            opts = [("choose", x) for x in sorted({x for x in p.deck if DEFS[x].type == "loc"})] or opts
        elif k == "minnie":
            for x in set(p.discard):
                if DEFS[x].type == "loc":
                    opts.append(("choose", x))
        elif k == "balloons":         # one of your locations (mandatory)
            opts = [("choose", l.uid) for l in p.locs] or opts
        elif k == "finish":
            if self.find(pd["uid"])[2] is not None:
                opts.append(("choose", "banish"))
        # ---- environment decks (envdecks4)
        elif k == "aurora_song":      # a song played this turn, cost 3 or less, from the discard
            for s in sorted(set(p.songs_t)):
                if s in p.discard and DEFS[s].cost <= 3:
                    opts.append(("choose", s))
        elif k == "naveen":           # may play a song with cost 6 or less for free
            if not p.lock_actions:
                for s in sorted({x for x in p.hand if DEFS[x].song and DEFS[x].cost <= 6}):
                    for t in self._song_targets(pi, s):
                        opts.append(("choose", (s, t)))
        elif k == "tramp_quick":      # choose one (mandatory): exert a character with 1 S or less, or Rush
            opts = [("choose", "rush")]
            for c in self.targetable_opp_chars(pi):
                if not c.exerted and self.strength(1 - pi, c) <= 1:
                    opts.append(("choose", c.uid))
        elif k == "mim":              # banish her or return another character of yours (mandatory)
            opts = [("choose", "self")] if self.find(pd["uid"])[2] is not None else [("choose", None)]
            for c in p.chars:
                if c.uid != pd["uid"]:
                    opts.append(("choose", c.uid))
        elif k == "crab":             # chosen character gains Challenger +3 (own ones offered)
            opts = [("choose", c.uid) for c in p.chars] or opts
        elif k == "exert_opp":
            t = [("choose", c.uid) for c in self.targetable_opp_chars(pi) if not c.exerted]
            opts = (opts + t) if pd.get("may") else (t or opts)
        elif k == "chernabog":        # may banish them to draw a card
            if self.find(pd["uid"])[2] is not None:
                opts.append(("choose", "banish"))
        elif k == "return_singer":    # a character card with Singer from the discard (mandatory)
            opts = [("choose", x) for x in sorted({x for x in p.discard
                                                   if DEFS[x].type == "char" and DEFS[x].singer is not None})] or opts
        # ---- the meta decks' stand-ins with an effect
        elif k in ("tipo", "cinder_dream"):   # may put a card from hand into the inkwell (any card: facedown)
            opts += [("choose", x) for x in sorted(set(p.hand))]
        elif k == "doc":
            opts.append(("choose", "draw"))
        elif k in ("dragon", "hades"):        # chosen character: opposing ones offered
            opts += [("choose", c.uid) for c in self.targetable_opp_chars(pi)]
        elif k == "cinder_icon":              # (card into the inkwell, the other on top / bottom)
            if len(p.deck) >= 2:              # the top two now (another end-of-turn draw may come first)
                a, b = p.deck[-1], p.deck[-2]
                for ink in sorted({a, b}):
                    opts += [("choose", (ink, "top")), ("choose", (ink, "bottom"))]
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
            self.gain_lore(pi, 1, "elinor", "elinor")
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
        elif k == "return_cheap":
            if v is not None:
                p.discard.remove(v)
                p.hand.append(v)
                p.known.append(v)
                if pd.get("more", 0) > 0:
                    self.pending.insert(0, {"kind": "return_cheap", "more": pd["more"] - 1})
        elif k == "bobby":
            if v is not None:
                self.draw(pi)
                self.pending.insert(0, {"kind": "discard"})
        elif k == "tramp_draw":
            if v is not None:
                n = sum(1 for c in p.chars if c.uid != pd["uid"])
                self.draw(pi, n)
                for _ in range(n):
                    self.pending.insert(0, {"kind": "discard"})
        elif k == "discard":
            if v is not None and v in p.hand:
                p.lose(v)
                p.discard.append(v)
        elif k == "finnick":
            if v is not None:
                p.ink_ready -= 2
                self.ev("bounce", self.find(v)[2].key)
                self.to_hand(v)
        elif k == "kit":
            if v is not None:
                self.ev("bounce", self.find(v)[2].key)
                self.to_hand(v)
        elif k == "lilo":
            if v is not None:
                p.ink_ready -= self.play_cost(pi, "lilo")
                p.discard.remove("lilo")
                p.played += 1
                self.ev("play", "lilo", "discard")
                self._paid(pi, "lilo")
                c = self.new_card("lilo")
                c.exerted = True
                self._enter_char(pi, c)
        elif k == "tramp_pump":
            if v is not None:
                _, _, c = self.find(v)
                if c is not None:
                    c.tmpS += sum(1 for x in p.chars if x.uid != pd["uid"])
        elif k == "ursula_pick":
            o = self.P[1 - pi]
            if v is not None and v in o.hand:
                o.lose(v)
                o.discard.append(v)
                self.ev("discard_song", v)
            o.known = list(o.hand)
        elif k == "rapunzel":
            if v is not None:
                _, _, c = self.find(v)
                if c is not None:
                    r = min(3, c.damage)
                    c.damage -= r
                    self.draw(pi, r)
        elif k == "islands":
            if v is not None:
                p.deck.remove(v)
                p.hand.append(v)
                p.known.append(v)
            self.rng.shuffle(p.deck)
        elif k == "minnie":
            if v is not None:
                p.discard.remove(v)
                p.hand.append(v)
                p.known.append(v)
        elif k == "balloons":
            _, _, it = self.find(pd["uid"])
            if v is not None and it is not None:
                it.loc = v
        elif k == "finish":
            if v is not None:
                self.banish(pd["uid"])
                self.gain_lore(pi, 3, "finish_line", "speedway_finish")
                self.draw(pi, 3)
        # ---- environment decks (envdecks4)
        elif k in ("aurora_song", "return_singer"):
            if v is not None and v in p.discard:
                p.discard.remove(v)
                p.hand.append(v)
                p.known.append(v)
        elif k == "naveen":
            if v is not None:
                s, t = v
                p.lose(s)
                p.played += 1
                self.ev("play", s, "free")
                self._resolve_action(pi, s, t)
        elif k == "tramp_quick":
            if v == "rush":
                _, _, c = self.find(pd["uid"])
                if c is not None:
                    c.rush_t = True
            elif v is not None:
                _, _, c = self.find(v)
                if c is not None:
                    c.exerted = True
        elif k == "mim":
            if v == "self":
                self.banish(pd["uid"])
            elif v is not None:
                self.ev("mim_return", self.find(v)[2].key)
                self.to_hand(v)
        elif k == "crab":
            if v is not None:
                _, _, c = self.find(v)
                if c is not None:
                    c.chal_t += 3
        elif k == "exert_opp":
            if v is not None:
                _, _, c = self.find(v)
                if c is not None:
                    c.exerted = True
        elif k == "chernabog":
            if v is not None:
                self.banish(pd["uid"])
                self.draw(pi)
        # ---- the meta decks' stand-ins with an effect
        elif k in ("tipo", "cinder_dream"):
            if v is not None and v in p.hand:
                p.lose(v)
                p.ink += 1           # Tipo: exerted (not ready); Cinderella: at the end of the turn
                p.inked.append(v)
                self.ev("ink_" + k, v)
                self._on_inkwell(pi)
                if k == "cinder_dream":
                    self.draw(pi)
        elif k == "doc":
            if v is not None:
                p.discard.extend(p.hand)
                p.hand = []
                p.known = []
                self.draw(pi, 2)
        elif k == "dragon":
            if v is not None:
                self.banish(v)
        elif k == "hades":
            if v is not None:
                tpi, zone, c = self.find(v)
                if c is not None:
                    zone.remove(c)
                    tp = self.P[tpi]
                    tp.ink += 1
                    tp.inked.append(c.key)
                    tp.discard.extend(c.under)
                    self.ev("hades_ink", c.key)
                    self._left_play(tpi, c)
        elif k == "cinder_icon":
            if v is not None and len(p.deck) >= 2:
                ink, where = v
                a, b = p.deck.pop(), p.deck.pop()          # the top two (as offered)
                rest = b if ink == a else a
                p.ink += 1                                  # exerted
                p.inked.append(ink)
                if where == "top":
                    p.deck.append(rest)
                else:
                    p.deck.insert(0, rest)
                self._on_inkwell(pi)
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
            self.gain_lore(pi, self.lore_of(pi, c), "quest", c.key)
            if self.winner is None:
                if c.key == "tamatoa_gorgeous":
                    self.push("tamatoa_play")
                if c.key == "tamatoa_shiny":
                    self.push("return_item", more=0)
                if c.key == "aurora":
                    p.next_royal += 1
                if c.key == "mike":
                    self._mike(pi)
                if c.key == "chernabog":
                    self.push("chernabog", uid=c.uid)
                if c.key == "merlin_curious":
                    self.draw(pi)
        elif t == "challenge":
            self._challenge(pi, a[1], a[2])
        elif t == "move":
            _, _, c = self.find(a[1])
            _, _, l = self.find(a[2])
            p.ink_ready -= l.d.move
            self._move(pi, c, l)
        elif t == "act":
            self._activate(pi, a)
        elif t == "end":
            self.ev("end")
            self.ending = True
            nexh = sum(1 for c in p.chars if c.exerted)
            for c in p.chars:
                if c.key == "elinor" and nexh >= 3:
                    self.push("elinor")
            if p.songs_t:
                for c in list(p.chars):
                    if c.key == "aurora_musician":
                        self.gain_lore(pi, 1, "aurora_musician", c.key)
            # end-of-turn abilities of the meta decks' cards
            # a princess played this turn: one of mine not dry yet (one shifted onto a dry
            # character, or one banished since, is missed)
            princess = any(not c.dry and "プリンセス" in c.d.classes for c in p.chars)
            for c in list(p.chars):
                if c.key == "cinder_dream" and princess and p.hand and p.deck:
                    self.push("cinder_dream")
                elif c.key == "cinder_icon" and len(p.deck) >= 2:
                    self.push("cinder_icon")
                elif c.key == "smee" and c.exerted and not any("Captain" in x.d.classes for x in p.chars):
                    self.damage(c.uid, 1)
            self.state_check()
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
        p = self.P[pi]
        for it in p.items:
            if it.key == "coil":
                self.push("coil")
        if pi == self.active:
            for c in p.chars:
                if c.key == "minnie" and not c.once and any(DEFS[x].type == "loc" for x in p.discard):
                    c.once = True
                    self.push("minnie")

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
        if k == "fortisphere" and len(p.deck) > 6:     # may draw a card (not near the end of the deck)
            self.draw(pi)
        if k == "balloons" and p.locs:
            if len(p.locs) == 1:
                c.loc = p.locs[0].uid
            else:
                self.push("balloons", uid=c.uid)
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
            cost = self.play_cost(pi, k)
            if p.ink_ready < cost:
                raise IllegalAction(a)
            p.ink_ready -= cost
        elif mode == "sing":
            _, _, singer = self.find(arg)
            singer.exerted = True
        elif mode == "together":
            for u in arg:
                _, _, singer = self.find(u)
                singer.exerted = True
        elif mode == "shift":
            if d.shift is not None:
                p.ink_ready -= self.play_cost(pi, k, shift=True)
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
        if mode in ("ink", "shift"):
            self._paid(pi, k)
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
                c.nt0 = base.nt0
                c.nt1 = base.nt1
                zone.remove(base)
            self._enter_char(pi, c)
        elif d.type == "item":
            self._enter_item(pi, k)
        elif d.type == "loc":
            p.locs.append(self.new_card(k))
        elif d.type == "action":
            self._resolve_action(pi, k, target, sung_by=arg if mode == "sing" else None)

    def _enter_item_from_hand(self, pi, k):
        self._enter_item(pi, k)

    def _enter_char(self, pi, c):
        """A character is played (from hand, by shift, or Lilo from the discard)."""
        p = self.P[pi]
        p.chars.append(c)
        # Lady - Decisive Dog: whenever you play a character (herself included)
        for x in p.chars:
            if x.key == "lady_decisive":
                x.tmpS += 1
        self._on_play_char(pi, c)

    def _mike(self, pi):
        """Mike Wazowski: each player reveals the top card of their deck and
        may put it into their hand if it is a character (always done), else
        puts it on the bottom of their deck."""
        for qi in (pi, 1 - pi):
            q = self.P[qi]
            if not q.deck:
                continue
            top = q.deck.pop()
            if DEFS[top].type == "char":
                q.hand.append(top)
                q.known.append(top)
            else:
                q.deck.insert(0, top)

    def _on_play_char(self, pi, c):
        p = self.P[pi]
        o = self.P[1 - pi]
        k = c.key
        if k == "ursula_dec":
            songs = sorted({x for x in o.hand if DEFS[x].song})
            if len(songs) > 1:
                self.push("ursula_pick")
            else:
                if songs:
                    o.lose(songs[0])
                    o.discard.append(songs[0])
                    self.ev("discard_song", songs[0])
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
        # ---- Amber/Emerald
        elif k == "bobby":
            self.push("bobby")
        elif k == "finnick":
            self.push("finnick")
        elif k == "kit":
            self.push("kit")
        elif k == "mike":
            self._mike(pi)
        elif k == "tramp_enterprising":
            self.push("tramp_pump", uid=c.uid)
        elif k == "nani":
            top = []
            for _ in range(min(4, len(p.deck))):
                top.append(p.deck.pop())
            self.push("search", cards=top, f="char2")
        elif k == "kida_protector":
            # all characters in play now get -3 S until the start of my next turn (Q&A set3-no7-1)
            for pl in self.P:
                for x in pl.chars:
                    if pi == 0:
                        x.nt0 += 3
                    else:
                        x.nt1 += 3
        elif k == "lady_park":
            self.push("return_cheap", more=1)
        elif k == "tramp_street":
            self.push("tramp_draw", uid=c.uid)
        # ---- Amber/Ruby
        elif k == "taffyta_crowd":
            if p.locs:
                o.lore = max(0, o.lore - 1)
        elif k == "felix":
            if p.locs:
                self.draw(pi)
        elif k == "gothel":
            c.damage += 3            # enters with 3 damage counters (not dealt damage)
        elif k == "elsa":
            p.next_loc += 2
        elif k == "rapunzel":
            if any(x.damage > 0 for x in p.chars):
                self.push("rapunzel")
        # ---- environment decks (envdecks4): Steelsong
        elif k in ("ariel_singer", "meilin"):
            top = [p.deck.pop() for _ in range(min(4, len(p.deck)))]
            self.push("search", cards=top, f="song" if k == "ariel_singer" else "song_panda")
        elif k == "aurora_musician":
            if any(s in p.discard and DEFS[s].cost <= 3 for s in p.songs_t):
                self.push("aurora_song")
        elif k == "naveen":
            if not p.lock_actions and any(DEFS[x].song and DEFS[x].cost <= 6 for x in p.hand):
                self.push("naveen")
        elif k == "namaari":
            self.push("bobby")
        # ---- Bounce
        elif k == "tramp_quick":
            self.push("tramp_quick", uid=c.uid)
        elif k in ("mim_snake", "mim_fox"):
            self.push("mim", uid=c.uid)
        elif k == "merlin_crab":
            self.push("crab")
        elif k == "merlin_rabbit":
            self.draw(pi)
        elif k == "merlin_goat":
            self.gain_lore(pi, 1, "merlin_goat", k)
        elif k == "shadow":
            self.push("exert_opp", may=True)
        elif k == "elsa_fifth":
            self.push("exert_opp", may=False)
        elif k == "merlin_curious":
            p.ink_ready += 1         # an ink drop (played as 1 ink this turn)
        elif k == "tremaine":
            # each opponent chooses and banishes one of their characters: the
            # opponent gives up its least valuable one (cost, then lore, strength)
            if o.chars:
                t = min(o.chars, key=lambda x: (x.d.cost, x.d.L, x.d.S, x.uid))
                self.banish(t.uid)
        # ---- the meta decks' stand-ins with an effect (envdecks4.ENV_ID)
        elif k == "tipo":            # may put a card from hand into the inkwell, exerted
            if p.hand:
                self.push("tipo")
        elif k == "doc_bold":        # may discard the hand to draw 2
            if p.deck:
                self.push("doc")
        elif k == "mal_dragon":      # may banish chosen character
            if self.targetable_opp_chars(pi):
                self.push("dragon")
        elif k == "hades_schemer":   # may put chosen opposing character into its owner's inkwell
            if self.targetable_opp_chars(pi):
                self.push("hades")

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
                    self._move(pi, c, l)
                    self.draw(pi, self.lore_of(pi, l))
        elif k == "malicious":
            for c in list(o.chars):
                self.damage(c.uid, 1, deal=False)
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
        elif k == "under_sea":
            # opposing characters with 2 S or less go to the bottom of their deck
            gone = [c for c in o.chars if self.strength(1 - pi, c) <= 2]
            self.rng.shuffle(gone)
            for c in gone:
                o.chars.remove(c)
                for x in c.under + [c.key]:
                    o.deck.insert(0, x)
                self.ev("under_sea", c.key)
                self._left_play(1 - pi, c)
        elif k == "teeth":
            if target is not None:
                m, t = target
                if self.find(m)[2] is not None:
                    self.damage(m, 2)
                    self.damage(t, 2)
        elif k == "islands":
            if any(DEFS[x].type == "loc" for x in p.deck):
                self.push("islands")
            else:
                self.rng.shuffle(p.deck)
        # ---- environment decks (envdecks4)
        elif k == "friends":
            self.draw(pi, 2)
        elif k == "akood":
            p.next_char += 2
            self.draw(pi)
        elif k == "zeus":
            if target is not None:
                self.damage(target, 5)
        elif k == "whole_new_world":
            for qi in (pi, 1 - pi):
                q = self.P[qi]
                q.discard.extend(q.hand)
                q.hand = []
                q.known = []
                self.draw(qi, 7)
        elif k == "beyond_horizon":
            if target is not None:
                for qi in ((pi,) if target == "me" else (1 - pi,) if target == "opp" else (pi, 1 - pi)):
                    q = self.P[qi]
                    q.discard.extend(q.hand)
                    q.hand = []
                    q.known = []
                    self.draw(qi, 3)
        elif k in ("vision", "develop_brain"):
            # look at the top 5 (2) cards, one into the hand, the rest to the bottom
            top = [p.deck.pop() for _ in range(min(5 if k == "vision" else 2, len(p.deck)))]
            if top:
                self.push("search", cards=top, f="any")
        elif k == "pirates_life":    # each opponent loses 2 lore, you gain 2
            o.lore = max(0, o.lore - 2)
            self.gain_lore(pi, 2, "pirates_life", k)
        elif k == "sudden_chill":
            # each opponent chooses and discards a card: the opponent gives up
            # its cheapest one (a stand-in for its own choice, as Tremaine)
            if o.hand:
                x = min(o.hand, key=lambda h: (DEFS[h].cost, h))
                o.lose(x)
                o.discard.append(x)
        elif DEFS[k].proxy:
            pass                     # a stand-in (proxy4): its effect is not played
        else:
            raise IllegalAction("unknown action " + k)
        if to_bottom:
            p.deck.insert(0, k)
        else:
            p.discard.append(k)
        self.state_check()
        if DEFS[k].song:
            p.songs_t = p.songs_t + (k,)
            # Muses: whenever you play a song
            for m in p.chars:
                if m.key == "muses":
                    self.pending.append({"kind": "muse"})
                elif m.key == "cinderella_stout":
                    m.rchal_t = True
                elif m.key == "powerline" and not m.once and any(
                        DEFS[x].type == "char" and DEFS[x].singer is not None for x in p.discard):
                    m.once = True
                    self.pending.append({"kind": "return_singer"})
            if sung_by is not None:
                _, _, s = self.find(sung_by)
                if s is not None and s.key == "ursula_all" and not to_bottom:
                    self.pending.insert(0, {"kind": "ursula_replay", "song": k})

    def _challenge(self, pi, au, du):
        _, _, a = self.find(au)
        dpi, _, d = self.find(du)
        a.exerted = True
        sa = max(0, self.strength(pi, a) + a.d.challenger + a.chal_t)
        self.ev("challenge", a.key, d.key)
        if d.d.type == "loc":
            d.damage += max(0, sa - d.d.resist)
        else:
            sd = max(0, self.strength(dpi, d))
            d.damage += max(0, sa - d.d.resist)
            if not (a.key == "beast" and a.loc is not None):
                a.damage += max(0, sd - a.d.resist)
        killed = d.d.type == "char" and d.damage >= self.willpower(dpi, d)
        self.state_check()
        if killed and a.key == "scar" and self.find(au)[2] is not None:
            self.push("scar_ready", uid=au)

    def _activate(self, pi, a):
        p = self.P[pi]
        _, iu, tgt = a
        _, _, it = self.find(iu)
        k = it.key
        self.ev("act", k)
        if tgt == "dumbo":
            it.exerted = True
            p.ink_ready -= 1
            self.draw(pi)
            self.gain_lore(pi, 1, "dumbo", k)
        elif k == "luisa_climber":
            p.ink_ready -= 1
            s, t = tgt
            if s is not None:
                _, _, x = self.find(s)
                if x is not None and x.damage > 0:
                    x.damage -= 1
                    it.damage += 1
            if it.damage >= 3 and t is not None:
                _, _, y = self.find(t)
                if y is not None:
                    y.damage += it.damage      # moved, not dealt (Resist does not apply)
                    it.damage = 0
        elif k == "orb":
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
            self.gain_lore(pi, self.lore_of(pi, c), "dime", c.key)
        elif k == "balloons":
            p.ink_ready -= 3
            self.to_hand(iu)
        elif k == "guidebook":
            p.ink_ready -= 1
            self.banish(iu)
            self.draw(pi, 2)
        elif k == "heihei_cross":
            it.once = True
            _, _, dst = self.find(tgt[1])
            if dst is not None:
                self._move(pi, it, dst)
                self.gain_lore(pi, 1, "heihei_cross", k)
        elif k in ("speedway_start", "carls_house"):
            it.once = True
            cu, lu = tgt
            _, _, c = self.find(cu)
            _, _, dst = self.find(lu)
            if k == "speedway_start":
                c.exerted = True
                c.damage += 1        # a cost: banished only after the move (Q&A set5-no135-2)
            self._move(pi, c, dst)
            if k == "carls_house":
                self.gain_lore(pi, 1, "carls_house", "carls_house")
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
                 "belle": f"（{nm(a[3])}を退場）", "scrooge": "（アイテム4つエグザート）",
                 "together": f"（{nm(a[3])}が合唱）"}[a[2]]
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
