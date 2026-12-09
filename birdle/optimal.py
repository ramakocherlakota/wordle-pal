"""Exactly optimal Birdle play: the expected number of guesses after each first guess.

After a first guess the day's bird is narrowed to a group of a few birds (2.4 on average after the
best opener), so the rest of the game can be solved exactly: f(S), the least expected number of
guesses to finish from the set S of birds still possible (all equally likely), is

    f(S) = min over guesses g of  1 + sum over responses r other than "solved" of |B_r|/|S| * f(B_r)

searched over every guessable bird, with guesses tried in order of a lower bound (a group of m birds
costs at least (2m - 1)/m) and dropped once the bound is above the best found. Every first guess is
scored with optimal play after it; all 707 take about 20 seconds.

The players modelled here know all seven values of every card perfectly.

Usage:
    python optimal.py [--data master.json] [--top 15]
    python optimal.py --opener "European Bee-Eater" --pair "Chiloé Wigeon,White-Browed Tit-Spinetail"
"""

import argparse
import time

import numpy as np

from clues import SOLVED, data_arg, load

TOLERANCE = 1e-9


class Birdle:
    def __init__(self, gname, aname, R):
        self.gname, self.aname, self.R = gname, aname, R
        self.G, self.A = R.shape
        self.gidx = {n: i for i, n in enumerate(gname)}
        self.answer_guess = np.array([self.gidx[n] for n in aname])   # answer index -> guess index
        self.guess_answer = np.full(self.G, -1)                         # guess index -> answer index
        self.guess_answer[self.answer_guess] = np.arange(self.A)
        self.C = np.empty(R.shape, dtype=np.int64)
        for i in range(self.G):
            _, self.C[i] = np.unique(R[i], return_inverse=True)
        self.K = int(self.C.max()) + 1
        self.memo = {}

    def exact(self, S):
        """(f(S), [every guess achieving it])."""
        key = S.tobytes()
        if key in self.memo:
            return self.memo[key]
        n = len(S)
        if n == 1:
            self.memo[key] = (1.0, [int(self.answer_guess[S[0]])])
            return self.memo[key]
        keys = self.C[:, S] + (np.arange(self.G, dtype=np.int64) * self.K)[:, None]
        counts = np.bincount(keys.ravel(), minlength=self.G * self.K).reshape(self.G, self.K)
        is_candidate = np.isin(self.guess_answer, S).astype(np.int64)
        not_winning = (counts > 0).sum(axis=1) - is_candidate
        lower = 1 + (2 * (n - is_candidate) - not_winning) / n
        best, best_guesses = np.inf, []
        for g in np.argsort(lower, kind="stable"):
            if lower[g] > best + TOLERANCE:
                break
            cost = self.cost(S, g, best)
            if cost < best - TOLERANCE:
                best, best_guesses = cost, [int(g)]
            elif cost <= best + TOLERANCE:
                best_guesses.append(int(g))
        self.memo[key] = (best, best_guesses)
        return self.memo[key]

    def cost(self, S, g, give_up=np.inf):
        """Expected guesses to finish from S if the next guess is g and play is optimal after it."""
        n = len(S)
        r = self.R[g, S]
        cost = 1.0
        for v in np.unique(r):
            if v == SOLVED:
                continue
            B = S[r == v]
            if len(B) == n:
                return np.inf          # learns nothing
            cost += len(B) / n * (1.0 if len(B) == 1 else self.exact(B)[0])
            if cost > give_up + TOLERANCE:
                break
        return cost

    def distribution(self, S, a):
        """{k: P(answer a takes k more guesses)} under optimal play, ties weighted equally."""
        _, best = self.exact(S)
        out = {}
        for g in best:
            if self.guess_answer[g] == a:
                sub = {1: 1.0}
            else:
                sub = {k + 1: p for k, p in self.distribution(S[self.R[g, S] == self.R[g, a]], a).items()}
            for k, p in sub.items():
                out[k] = out.get(k, 0) + p / len(best)
        return out

    def after_opening(self, opening, a):
        """Distribution of the total number of guesses for answer a after fixed opening guesses."""
        S = np.arange(self.A)
        for turn, g in enumerate(opening, 1):
            if self.guess_answer[g] == a:
                return {turn: 1.0}
            S = S[self.R[g, S] == self.R[g, a]]
        return {k + len(opening): p for k, p in self.distribution(S, a).items()}

    def report(self, opening):
        names = " + ".join(self.gname[g] for g in opening)
        total, means = {}, []
        for a in range(self.A):
            d = self.after_opening(opening, a)
            means.append(sum(k * p for k, p in d.items()))
            for k, p in d.items():
                total[k] = total.get(k, 0) + p / self.A
        means = np.array(means)
        print(f"\n{names}: {means.mean():.4f} expected guesses")
        print("  guesses needed: " + ", ".join(f"{k}: {p:.1%}" for k, p in sorted(total.items())))
        hardest = np.argsort(-means, kind="stable")[:10]
        print("  hardest answers: " + ", ".join(f"{self.aname[j]} {means[j]:.2f}" for j in hardest))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    data_arg(ap)
    ap.add_argument("--top", type=int, default=15)
    ap.add_argument("--opener", action="append", default=[], help="report this first guess in detail (repeatable)")
    ap.add_argument("--pair", action="append", default=[],
                    help="report this blind opening pair 'bird1,bird2' in detail (repeatable)")
    args = ap.parse_args()

    gname, aname, R, _, _ = load(args.data)
    game = Birdle(gname, aname, R)
    answers = set(aname)

    t = time.time()
    everyone = np.arange(game.A)
    scores = sorted((game.cost(everyone, g), g) for g in range(game.G))
    print(f"all {game.G} first guesses scored with optimal play after them in {time.time() - t:.0f}s")
    print(f"\n  {'first guess':30s} expected guesses  responses")
    for cost, g in scores[:args.top]:
        promo = "" if gname[g] in answers else "  (promo: never the answer)"
        print(f"  {gname[g]:30s} {cost:16.4f}  {len(np.unique(R[g])):9d}{promo}")
    print(f"  ...\n  worst: {gname[scores[-1][1]]} {scores[-1][0]:.4f}")

    openings = [[scores[0][1]]] + [[game.gidx[o]] for o in args.opener] + \
               [[game.gidx[n.strip()] for n in p.split(",")] for p in args.pair]
    for opening in openings:
        game.report(opening)


if __name__ == "__main__":
    main()
