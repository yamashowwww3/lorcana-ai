"""Two decks of the real-world field as practice opponents ("environment
decks") for the four-deck engine:

* SS: Steelsong (amber/steel), singers and songs;
* BM: Bounce (amethyst/ruby), Madam Mim returning the Merlins, Be Prepared.

The lists are the median lists of the duels.ink JA BO1 clusters
(data/meta/core-ja-bo1_2026-12-09.json). Unlike the stand-ins of proxy4,
their cards are played with their effects (engine4, by key). A card is
described to the value net from its English text the same way as a
stand-in (proxy4.pseudo_text), so the net sees the same card either way.

ENV_ID also names the meta decks' most played stand-ins that have an effect
(Tipo, the Cinderellas, Vision of the Future, ...): they are played with
their effects too, in any list that has them (proxy4.key_of).

The decks are not in engine4.SIDES (the self-play loop does not play them).
register(side) puts a deck into engine4.DECKS on demand (and features4, if
loaded); play4.run_job calls it for any side it does not know.
"""
import engine4 as E
import proxy4

# duels.ink id -> engine key (cards the four decks do not have)
ENV_ID = {
    # Steelsong
    "7-11": "troubadour", "4-25": "ursula_vanessa", "14-32": "speaker_stack", "1-2": "ariel_singer",
    "11-29": "akood", "14-19": "aurora_musician", "13-16": "meilin", "3-195": "zeus",
    "5-3": "naveen", "2-173": "beast_tragic", "1-195": "whole_new_world", "8-198": "namaari",
    "14-17": "powerline", "2-177": "cinderella_stout", "8-202": "beyond_horizon",
    # Bounce
    "12-62": "luisa_push", "6-49": "diablo_raven", "3-36": "chernabog", "3-54": "rafiki",
    "14-122": "tramp_quick", "2-49": "mim_snake", "14-40": "pepita", "1-64": "friends",
    "2-46": "mim_fox", "2-50": "merlin_crab", "5-68": "library", "14-47": "shadow",
    "4-124": "sisu_emb", "2-52": "merlin_rabbit", "2-51": "merlin_goat", "3-67": "queens_castle",
    "9-45": "dumbo", "14-57": "merlin_curious", "5-48": "elsa_fifth", "12-60": "luisa_climber",
    "2-110": "tremaine",
    # the meta decks' most played stand-ins with an effect (analysis/proxy_priority.py, 12/12);
    # the keyword-only ones (Ward, Bodyguard, Challenger, ...) were already played as stand-ins
    "5-157": "tipo", "14-157": "cinder_icon", "10-155": "cinder_dream", "4-200": "fortisphere",
    "5-193": "doc_bold", "14-171": "flash", "5-160": "vision", "3-184": "smee", "14-103": "heihei_cross",
    "4-128": "pirates_life", "1-113": "mal_dragon", "1-98": "sudden_chill", "1-147": "hades_schemer",
    "10-66": "guidebook", "1-161": "develop_brain",
}
ID_OF = {k: i for i, k in ENV_ID.items()}

# names a Shift needs to match (the engine's characters have Japanese names)
BASE = {"cinderella_stout": "シンデレラ", "beast_tragic": "野獣", "luisa_push": "ルイーサ・マドリガル",
        "luisa_climber": "ルイーサ・マドリガル", "tremaine": "トレメイン夫人",
        "cinder_icon": "シンデレラ", "cinder_dream": "シンデレラ"}

LISTS = {
    "SS": [("2-3", 4), ("11-25", 2), ("11-196", 2), ("2-199", 4), ("2-201", 4), ("5-195", 4), ("1-18", 2),
           ("7-11", 4), ("4-25", 2), ("14-32", 1), ("1-2", 4), ("11-29", 4), ("14-19", 4), ("13-16", 2),
           ("3-195", 4), ("5-3", 1), ("2-173", 3), ("1-195", 1), ("8-198", 1), ("14-17", 1),
           ("2-177", 3), ("8-202", 3)],
    "BM": [("12-117", 4), ("4-130", 3), ("1-128", 3),
           ("12-62", 4), ("6-49", 3), ("3-36", 1), ("3-54", 1), ("14-122", 3), ("2-49", 2), ("14-40", 2),
           ("1-64", 4), ("2-46", 4), ("2-50", 4), ("5-68", 4), ("14-47", 1), ("4-124", 1), ("2-52", 4),
           ("2-51", 3), ("3-67", 1), ("9-45", 1), ("14-57", 1), ("5-48", 4), ("12-60", 1), ("2-110", 1)],
}
NAMES = {"SS": "Steelsong（アンバー/スティール）", "BM": "Bounce（アメジスト/ルビー）"}
COLORS = {"SS": ("amber", "steel"), "BM": ("amethyst", "ruby")}
SIDES = tuple(LISTS)


def card(key):
    """Defines env card `key` in engine4.DEFS (once); returns the key."""
    if key in E.DEFS:
        return key
    d = proxy4.db()[ID_OF[key]]
    text, _ = proxy4.pseudo_text(d)
    cls = [proxy4.CLASS_JP.get(s, s) for s in d.get("st") or []]
    raw = {"key": key, "en": d["n"], "card_name": d["n"], "version": "",
           "card_type": proxy4.TYPE_JP.get(d.get("t"), "キャラクター"), "ink_cost": d.get("c") or 0,
           "inkwell": "Y" if d.get("i") else "N", "strength": d.get("s") or 0, "willpower": d.get("w") or 0,
           "lore_value": d.get("l") or 0, "move_cost": d.get("m") or 0, "classifications": cls,
           "rules_text": text}
    cd = E.CardDef(raw)
    cd.jp = d["n"]
    cd.base_name = BASE.get(key, d["n"].split(" - ")[0])
    E.DEFS[key] = cd
    return key


def key_of(cid):
    if cid in proxy4.ID_ENGINE:
        return proxy4.ID_ENGINE[cid]
    return card(ENV_ID[cid])


def register(side):
    """Puts env deck `side` into engine4 (and features4 when loaded)."""
    if side in E.DECKS:
        return side
    keys = []
    for cid, n in LISTS[side]:
        keys += [key_of(cid)] * n
    assert len(keys) == 60, (side, len(keys))
    return proxy4.register_deck(side, keys)


def ensure(*sides):
    for s in sides:
        if s not in E.DECKS and s in LISTS:
            register(s)
