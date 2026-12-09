"""Birdle's tiles, and the table of what every guess shows against every possible answer.

Birdle (https://navarog.github.io/wingsearch/birdle) is a daily game on Wingspan bird cards. This
module implements the game's published rules (its how-to-play sheet and tile legend):

  * Each guess gets seven tiles comparing it with the day's bird: habitat, food, nest, wingspan,
    points, eggs and power colour.
  * A tile is a match when the guess has the same as the day's bird. Habitat and food are partial
    when the two birds have some habitats or foods in common. The three numbers are "close" when
    within 10 cm, 1 point or 1 egg, and otherwise "far"; either way the tile says whether the day's
    bird's number is larger or smaller. Anything else is no match.
  * A flightless bird has no wingspan (the card prints "*"), so its wingspan tile is a match
    against another flightless bird and plain no-match against anything else, with no larger or
    smaller.
  * The day's bird is from the base game or an expansion. Promo-pack birds can be guessed but are
    never the answer. Two birds share every clue, so a guess is only a win when it is the day's bird;
    that outcome is its own response here (WIN).

Card values come from the card spreadsheet used by the wingsearch site, `master.json`. It is not
copied into this repo: pass --data with a local copy, or let `load` download it once into
birdle/.cache/.
"""

import argparse
import json
import os
import sys
import urllib.request
from typing import NamedTuple, Optional

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(HERE, ".cache")
CARDS_URL = "https://raw.githubusercontent.com/navarog/wingsearch/master/src/assets/data/master.json"

# Spreadsheet columns, as named in master.json.
HABITAT_COLUMNS = ("Forest", "Grassland", "Wetland")
FOOD_COLUMNS = ("Invertebrate", "Seed", "Fish", "Fruit", "Rodent", "Nectar", "Wild (food)")


class Bird(NamedTuple):
    """The seven things a Birdle tile compares."""
    habitats: frozenset
    foods: frozenset
    nest: str
    wingspan: Optional[float]   # None for a flightless bird
    points: float
    eggs: float
    power: str                  # colour of the power, "none" for a bird without one


# Tile states.  Every tile uses the same numbering so a response is easy to read back.
MATCH, PARTIAL, MISS = 0, 1, 2
CLOSE_LARGER, CLOSE_SMALLER, FAR_LARGER, FAR_SMALLER = 3, 4, 5, 6
STATES = 7
TILES = ("habitat", "food", "nest", "wingspan", "points", "eggs", "power")
STATE_NAMES = ("match", "partial", "miss", "close, larger", "close, smaller", "far, larger", "far, smaller")

# A response is the seven tile states read as a base-7 number; WIN is guessing the day's bird.
WIN = STATES ** len(TILES)
SOLVED = WIN   # the name the other scripts use

MARGINS = {"wingspan": 10, "points": 1, "eggs": 1}


def _as_float(value):
    """A spreadsheet cell as a number: blank is 0; text that is not a number gives None."""
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def bird_of(card):
    return Bird(
        habitats=frozenset(col for col in HABITAT_COLUMNS if card.get(col)),
        foods=frozenset(col for col in FOOD_COLUMNS if (_as_float(card.get(col)) or 0) > 0),
        nest=str(card.get("Nest type")),
        wingspan=_as_float(card.get("Wingspan")),
        points=_as_float(card.get("Victory points")) or 0.0,
        eggs=_as_float(card.get("Egg limit")) or 0.0,
        power=card.get("Color") or "none",
    )


def set_tile(guessed, answer):
    if guessed == answer:
        return MATCH
    return PARTIAL if guessed & answer else MISS


def value_tile(guessed, answer):
    return MATCH if guessed == answer else MISS


def number_tile(guessed, answer, margin):
    if guessed == answer:
        return MATCH
    if guessed is None or answer is None:     # flightless on one side only
        return MISS
    larger = answer > guessed
    if abs(answer - guessed) <= margin:
        return CLOSE_LARGER if larger else CLOSE_SMALLER
    return FAR_LARGER if larger else FAR_SMALLER


def tiles(guessed: Bird, answer: Bird):
    """The seven tile states, in the order of TILES."""
    return (
        set_tile(guessed.habitats, answer.habitats),
        set_tile(guessed.foods, answer.foods),
        value_tile(guessed.nest, answer.nest),
        number_tile(guessed.wingspan, answer.wingspan, MARGINS["wingspan"]),
        number_tile(guessed.points, answer.points, MARGINS["points"]),
        number_tile(guessed.eggs, answer.eggs, MARGINS["eggs"]),
        value_tile(guessed.power, answer.power),
    )


def encode(states):
    code = 0
    for s in states:
        code = code * STATES + s
    return code


def decode(code):
    """A response back into words, for reading results."""
    if code == WIN:
        return "the day's bird"
    states = []
    for _ in TILES:
        code, s = divmod(code, STATES)
        states.append(s)
    return ", ".join(f"{tile}: {STATE_NAMES[s]}" for tile, s in zip(TILES, reversed(states)))


def read_cards(path=None):
    if path is None:
        path = os.path.join(CACHE_DIR, "master.json")
        if not os.path.exists(path):
            os.makedirs(CACHE_DIR, exist_ok=True)
            print(f"downloading card data from {CARDS_URL}", file=sys.stderr)
            urllib.request.urlretrieve(CARDS_URL, path)
    with open(path) as f:
        return json.load(f)


def load(path=None):
    """(guessable names, answer names, R, guessable Birds, answer Birds); R[g, a] is the response."""
    cards = [c for c in read_cards(path) if c.get("CardType") == "Bird"]
    pool = [c for c in cards if not str(c.get("Set", "")).startswith("promo")]
    guess_birds = [bird_of(c) for c in cards]
    answer_birds = [bird_of(c) for c in pool]
    R = np.empty((len(cards), len(pool)), dtype=np.int32)
    for i, g in enumerate(guess_birds):
        R[i] = [encode(tiles(g, a)) for a in answer_birds]
    position = {c["Scientific name"]: j for j, c in enumerate(pool)}
    for i, c in enumerate(cards):
        if c["Scientific name"] in position:
            R[i, position[c["Scientific name"]]] = WIN
    return [c["Common name"] for c in cards], [c["Common name"] for c in pool], R, guess_birds, answer_birds


def data_arg(ap):
    ap.add_argument("--data", help="path to master.json (default: download once into birdle/.cache)")


def main():
    """Sanity checks against facts on the cards and in the game's rules."""
    ap = argparse.ArgumentParser(description=main.__doc__)
    data_arg(ap)
    args = ap.parse_args()
    names, pool, R, birds, pool_birds = load(args.data)
    by_name = dict(zip(names, birds))
    osprey = by_name["Osprey"]
    twins = {}
    for name, b in zip(pool, pool_birds):
        twins.setdefault(b, []).append(name)
    checks = [
        ("Osprey: wetland, fish, platform nest, 160 cm, 5 points, 2 eggs, brown power",
         osprey == Bird(frozenset({"Wetland"}), frozenset({"Fish"}), "platform", 160.0, 5.0, 2.0, "brown")),
        ("Emu is flightless", by_name["Emu"].wingspan is None),
        ("American Crow lives in all three habitats and eats wild food",
         by_name["American Crow"].habitats == frozenset(HABITAT_COLUMNS) and by_name["American Crow"].foods == {"Wild (food)"}),
        ("exactly two birds of the pool share every clue", sum(len(v) > 1 for v in twins.values()) == 1
         and max(len(v) for v in twins.values()) == 2),
        ("a guess's tiles against itself are all matches, and it is a win",
         all(encode(tiles(b, b)) == 0 for b in pool_birds) and all(R[names.index(p), j] == WIN for j, p in enumerate(pool))),
        ("close means within 10 cm, 1 point, 1 egg",
         number_tile(30, 40, 10) == CLOSE_LARGER and number_tile(30, 41, 10) == FAR_LARGER
         and number_tile(3, 2, 1) == CLOSE_SMALLER and number_tile(None, 100, 10) == MISS),
    ]
    print(f"{len(names)} birds can be guessed, {len(pool)} can be the answer, {len(np.unique(R))} distinct responses")
    for label, ok in checks:
        print(f"  {'ok  ' if ok else 'FAIL'} {label}")
    print("  twins:", [v for v in twins.values() if len(v) > 1][0])
    sys.exit(0 if all(ok for _, ok in checks) else 1)


if __name__ == "__main__":
    main()
