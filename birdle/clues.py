# SPDX-License-Identifier: GPL-3.0-only
# Ported from wingsearch (https://github.com/navarog/wingsearch), src/app/daily/daily-clues.ts.
# Unlike the rest of this repo (MIT), this file is licensed under GPL-3.0.
"""Birdle's clues, and the guess-by-answer response matrix built from them.

Birdle (https://navarog.github.io/wingsearch/birdle) is a daily game on Wingspan bird cards. Each
guess gets seven clues back, compared with the day's bird:

  * habitat, food (sets): match when the sets are equal, "near" when they share something, else miss
  * nest, power colour (one value): match or miss
  * wingspan, points, eggs (numbers): match; "near" within 10 cm / 1 point / 1 egg; and an arrow
    towards the day's bird -- except to or from a flightless bird (no wingspan), which gets no arrow

This is a port of `src/app/daily/daily-clues.ts` from the wingsearch repo (GPL-3.0,
https://github.com/navarog/wingsearch). The day's bird is drawn from the base game and the four
expansions; promo-pack birds can be guessed but are never the answer. Guessing the day's bird
ends the game even though one pair of birds (Mountain Chickadee, Red-Breasted Nuthatch) gets
seven matching clues against each other, so "solved" is its own response here.

The card data is wingsearch's `src/assets/data/master.json`. It is not copied into this repo:
pass --data with a local copy, or let `load` download it once into birdle/.cache/.
"""

import argparse
import json
import math
import os
import sys
import urllib.request

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, ".cache")
DATA_URL = "https://raw.githubusercontent.com/navarog/wingsearch/master/src/assets/data/master.json"

HABITATS = {"forest": "Forest", "grassland": "Grassland", "wetland": "Wetland"}
FOODS = {"invertebrate": "Invertebrate", "seed": "Seed", "fish": "Fish", "fruit": "Fruit",
         "rodent": "Rodent", "nectar": "Nectar", "wild": "Wild (food)"}
CLOSE = {"wingspan": 10, "points": 1, "eggs": 1}
GUESS_LIMIT = 8

# A response is the seven clues packed into one integer (3*3*2*6*6*6*2 = 7776 values), or SOLVED.
SOLVED = 7776


def _number(v):
    """JavaScript's Number(): null and '' are 0, anything unparseable (the flightless '*') is NaN."""
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if s == "":
        return 0.0
    try:
        return float(s)
    except ValueError:
        return math.nan


def values(card):
    """The seven values a card is compared on (valuesOf in daily-clues.ts)."""
    w = _number(card.get("Wingspan"))
    return {
        "habitat": frozenset(h for h, f in HABITATS.items() if card.get(f)),
        "food": frozenset(k for k, f in FOODS.items() if _number(card.get(f)) > 0),
        "nest": str(card.get("Nest type")),
        "wingspan": None if math.isnan(w) else w,
        "points": _number(card.get("Victory points")) or 0.0,
        "eggs": _number(card.get("Egg limit")) or 0.0,
        "power": card.get("Color") or "none",
    }


def _compare_sets(g, a):
    return 0 if g == a else (1 if g & a else 2)        # hit, near, miss


def _compare_numbers(g, a, close):
    if g == a:
        return 0                                         # hit
    if g is None or a is None:
        return 5                                         # miss, no arrow (flightless)
    up = a > g
    if abs(a - g) <= close:
        return 1 if up else 2                            # near, up / down
    return 3 if up else 4                                # miss, up / down


def response(g, a):
    """The clue row a guess with values g gets against a day's bird with values a, as one integer."""
    r = _compare_sets(g["habitat"], a["habitat"])
    r = r * 3 + _compare_sets(g["food"], a["food"])
    r = r * 2 + (g["nest"] != a["nest"])
    r = r * 6 + _compare_numbers(g["wingspan"], a["wingspan"], CLOSE["wingspan"])
    r = r * 6 + _compare_numbers(g["points"], a["points"], CLOSE["points"])
    r = r * 6 + _compare_numbers(g["eggs"], a["eggs"], CLOSE["eggs"])
    r = r * 2 + (g["power"] != a["power"])
    return r


def read_cards(path=None):
    if path is None:
        os.makedirs(CACHE, exist_ok=True)
        path = os.path.join(CACHE, "master.json")
        if not os.path.exists(path):
            print(f"downloading card data from {DATA_URL}", file=sys.stderr)
            urllib.request.urlretrieve(DATA_URL, path)
    with open(path) as f:
        return json.load(f)


def load(path=None):
    """(guess names, answer names, R, guess values, answer values) where R[g, a] is the response."""
    cards = read_cards(path)
    guesses = [c for c in cards if c.get("CardType") == "Bird"]
    answers = [c for c in guesses if not str(c.get("Set", "")).startswith("promo")]
    gv = [values(c) for c in guesses]
    av = [values(c) for c in answers]
    R = np.array([[response(g, a) for a in av] for g in gv], dtype=np.int32)
    index = {c["Scientific name"]: j for j, c in enumerate(answers)}
    for i, c in enumerate(guesses):
        j = index.get(c["Scientific name"])
        if j is not None:
            R[i, j] = SOLVED
    return [c["Common name"] for c in guesses], [c["Common name"] for c in answers], R, gv, av


def data_arg(ap):
    ap.add_argument("--data", help="path to wingsearch's master.json (default: download once into birdle/.cache)")


def main():
    """Check the port against the cases in wingsearch's daily-clues.spec.ts."""
    ap = argparse.ArgumentParser(description=main.__doc__)
    data_arg(ap)
    args = ap.parse_args()
    gname, aname, R, gv, av = load(args.data)
    by = dict(zip(gname, gv))
    checks = {
        "Osprey": by["Osprey"] == {"habitat": frozenset({"wetland"}), "food": frozenset({"fish"}), "nest": "platform",
                                   "wingspan": 160.0, "points": 5.0, "eggs": 2.0, "power": "brown"},
        "Emu is flightless": by["Emu"]["wingspan"] is None,
        "American Crow habitats": by["American Crow"]["habitat"] == frozenset(HABITATS),
        "American Crow food": by["American Crow"]["food"] == frozenset({"wild"}),
        "six birds without a power": sum(v["power"] == "none" for v in gv) == 6,
        "a bird with no food cost": any(not v["food"] for v in gv),
    }
    groups = {}
    for name, v in zip(aname, av):
        groups.setdefault(tuple(sorted((k, tuple(sorted(x)) if isinstance(x, frozenset) else x) for k, x in v.items())), []).append(name)
    shared = sorted(sorted(g) for g in groups.values() if len(g) > 1)
    checks["one pool pair shares all seven"] = shared == [["Mountain Chickadee", "Red-Breasted Nuthatch"]]
    print(f"{len(gname)} birds can be guessed, {len(aname)} can be the answer, {len(np.unique(R))} distinct responses")
    for name, ok in checks.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    sys.exit(0 if all(checks.values()) else 1)


if __name__ == "__main__":
    main()
