# Birdle

[Birdle](https://navarog.github.io/wingsearch/birdle) is a daily guessing game on the bird cards of
Wingspan. Each guess is a bird; it gets back seven clues comparing it with the day's bird:

| clue | kind | responses |
|---|---|---|
| habitat, food | set | match, partly (shares something), miss |
| nest, power colour | one value | match, miss |
| wingspan, points, eggs | number | match; close (within 10 cm / 1 point / 1 egg) or not, with an arrow up or down; no arrow to or from a flightless bird |

The day's bird is one of the 557 birds of the base game and four expansions. All 707 bird cards
can be guessed, promo packs included. You have eight guesses.

These scripts apply the Wordle techniques in this repo to Birdle: which first guess, or blind pair of
first guesses, tells you the most, and how many guesses perfect play then takes.

## The scripts

* `clues.py`: the seven clues, ported from wingsearch's
  [`daily-clues.ts`](https://github.com/navarog/wingsearch/blob/master/src/app/daily/daily-clues.ts)
  (GPL-3.0), and the 707 x 557 guess-by-answer response matrix. Because it is a port of GPL code,
  this one file is licensed GPL-3.0; everything else in the repo is MIT (see `LICENSE`). Run it directly to check the port
  against the cases in wingsearch's own `daily-clues.spec.ts`.
* `openers.py`: ranks first guesses and all 249,571 blind pairs of first guesses by number of
  different responses and by expected bits left. A few seconds.
* `optimal.py`: scores every first guess with exactly optimal play after it (about 20 seconds), and
  reports any opener or blind pair in detail.

```
python clues.py
python openers.py --top 15
python optimal.py --opener "Little Ringed Plover" --pair "Chiloé Wigeon,White-Browed Tit-Spinetail"
```

The card data is wingsearch's `src/assets/data/master.json`. It is not in this repo: the scripts
download it once into `birdle/.cache/` (gitignored), or take `--data path/to/master.json`.

## Results (card data as of December 2026)

The players modelled here know all seven values of every card, and every answer is equally likely.

### Best first guess: European Bee-Eater

| first guess | expected guesses, optimal play after | different responses | P(win by guess 2) | largest group left |
|---|---|---|---|---|
| **European Bee-Eater** | **2.298** | **393** | 70.6% | 12 |
| Little Ringed Plover | 2.302 | 391 | 70.2% | 9 |
| Southern Rough-Winged Swallow | 2.305 | 389 | 69.8% | 7 |
| Yellow-Headed Blackbird | 2.311 | 386 | 69.3% | 7 |
| Yellow-Bellied Sapsucker | 2.318 | 381 | 68.4% | 14 |
| *California Condor (worst)* | *2.980* | | | |

After the Bee-Eater, optimal play wins on guess 2 70.3% of the time, on guess 3 29.1%, and on guess 4
0.4%. It never needs more.

Counting responses is close to exactly optimal here. Over all 707 openers the exact expected number of
guesses is within about 0.01 of `3 - responses / 557`, because nearly every group left after the first
guess can be finished without wasting a guess. Expected bits (Shannon entropy) puts Little Ringed
Plover first instead.

Good openers have middling values: one habitat, invertebrates, a common nest, wingspan, points and eggs
near the middle of the pool (median 46 cm, 4 points, 3 eggs), and a brown power. A middling number
splits the answers among all five of its responses (match, close or far, up or down). The worst
openers are the vultures and condors: at 170 cm, 1 point and 1 egg, nearly every answer gets the
same arrow.

### Blind pairs of first guesses

| blind pair | different responses | bits left | largest group | expected guesses, optimal after |
|---|---|---|---|---|
| **Chiloé Wigeon + White-Browed Tit-Spinetail** | **526** | **0.123** | 4 | 3.050 |
| Orinoco Goose + Say's Phoebe | 525 | 0.124 | 4 | 3.054 |
| European Bee-Eater + Little Ringed Plover (best two singles) | | | | 3.135 |

The best pair complements itself: one bird is a seed-eating wetland duck with an 81 cm wingspan, the
other an insect-eating forest bird with a 27 cm wingspan, 6 points and a white power. Together they
leave 94% of answers as the only bird left, ready for guess 3.

Even so, a blind second guess costs about 0.75 of a guess against choosing it after seeing the first
clues (3.05 against 2.30). In Wordle the first response says little, so committing to a second word
costs little. In Birdle one guess already leaves about two birds, so the second guess should be picked
from what the first clues said.
