"""Rank Birdle first guesses, and "blind" pairs of first two guesses.

For each first guess: how many different responses it can get (= how many answers you can be
sure of winning by guess 2), the expected uncertainty left in bits, the expected number of birds
left, and the largest group left.

For each pair of first guesses played without looking at the first response (like a fixed
TRICE, SALON opening in Wordle): the same, for the pair of responses together. Every pair of the
707 guessable birds is scored; it takes a few seconds.

Usage:
    python openers.py [--data master.json] [--top 15]
"""

import argparse
import time

import numpy as np

from clues import data_arg, load


def dense(R):
    """Each row's responses renumbered 0..k-1, so pairs of responses make small keys."""
    C = np.empty(R.shape, dtype=np.int64)
    for i in range(len(R)):
        _, C[i] = np.unique(R[i], return_inverse=True)
    return C


def group_stats(keys, L):
    """For each row of keys: (number of groups, expected bits left, largest group)."""
    n, A = keys.shape
    s = np.sort(keys, axis=1)
    starts = np.ones_like(s, dtype=bool)
    starts[:, 1:] = s[:, 1:] != s[:, :-1]
    idx = np.flatnonzero(starts.ravel())
    sizes = np.diff(np.r_[idx, n * A])
    row = idx // A
    groups = np.bincount(row, minlength=n)
    bits = np.bincount(row, weights=sizes * L[sizes], minlength=n) / A
    largest = np.zeros(n, dtype=np.int64)
    np.maximum.at(largest, row, sizes)
    return groups, bits, largest


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    data_arg(ap)
    ap.add_argument("--top", type=int, default=15)
    args = ap.parse_args()

    gname, aname, R, _, _ = load(args.data)
    G, A = R.shape
    answers = set(aname)
    L = np.zeros(A + 1)
    L[1:] = np.log2(np.arange(1, A + 1))
    C = dense(R)
    K = int(C.max()) + 1
    print(f"{G} guessable birds, {A} possible answers ({np.log2(A):.3f} bits)")

    groups, bits, largest = group_stats(C, L)
    for label, order in [("most different responses", np.argsort(-groups, kind="stable")),
                         ("fewest expected bits left (Shannon)", np.argsort(bits, kind="stable"))]:
        print(f"\nfirst guess, {label}:")
        print(f"  {'bird':30s} responses  P(win by 2)  bits left  birds left  largest")
        for i in order[:args.top]:
            left = (np.bincount(C[i]) ** 2).sum() / A
            promo = "" if gname[i] in answers else "  (promo: never the answer)"
            print(f"  {gname[i]:30s} {groups[i]:9d}  {groups[i] / A:10.3f}  {bits[i]:9.3f}  {left:10.2f}  {largest[i]:7d}{promo}")

    t = time.time()
    pairs = []   # (groups, bits, largest, i, j), keeping the best few by each measure as we go
    for i in range(G - 1):
        js = np.arange(i + 1, G)
        g, b, big = group_stats(C[i][None, :] * K + C[js], L)
        keep = np.union1d(np.argsort(-g, kind="stable")[:args.top], np.argsort(b, kind="stable")[:args.top])
        pairs.extend((int(g[k]), float(b[k]), int(big[k]), i, int(js[k])) for k in keep)
    print(f"\n{G * (G - 1) // 2:,} blind pairs scored in {time.time() - t:.0f}s")
    for label, key in [("most different responses", lambda p: (-p[0], p[1])),
                       ("fewest expected bits left (Shannon)", lambda p: (p[1], -p[0]))]:
        print(f"\nblind first two guesses, {label}:")
        for g, b, big, i, j in sorted(pairs, key=key)[:args.top]:
            print(f"  {gname[i]} + {gname[j]}: {g} responses (P(win by 3) {g / A:.3f}), "
                  f"{b:.3f} bits left, largest group {big}")


if __name__ == "__main__":
    main()
