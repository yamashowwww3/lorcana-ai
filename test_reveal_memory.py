"""The advisor keeps the opponent's hand seen in a reveal (Spy, Ursula) for the rest of the game."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "duels"))
import advisor


def st(hand_n, rh=None, field=(), ink=(), discard=(), gid="g"):
    return {"id": gid, "opp": {"handCount": hand_n, "revealedHand": list(rh) if rh else None,
                               "field": [{"d": d} for d in field], "inkwell": [{"d": d} for d in ink],
                               "discard": [{"d": d} for d in discard]}}


def test_seen_cards_stay_until_they_are_played():
    A = advisor.Advisor.__new__(advisor.Advisor)
    A.keep_reveal(st(3, rh=["a", "b", "c"]))
    s = st(3)
    A.keep_reveal(s)
    assert s["opp"]["revealedHand"] == ["a", "b", "c"]
    s = st(3, field=["b"])                    # b played; a card drawn
    A.keep_reveal(s)
    assert s["opp"]["revealedHand"] == ["a", "c"]
    s = st(1, field=["b"], ink=[None], discard=["c"])
    A.keep_reveal(s)
    assert s["opp"]["revealedHand"] == ["a"]


def test_a_new_game_forgets():
    A = advisor.Advisor.__new__(advisor.Advisor)
    A.keep_reveal(st(2, rh=["a", "b"]))
    s = st(2, gid="h")
    A.keep_reveal(s)
    assert not s["opp"]["revealedHand"]
