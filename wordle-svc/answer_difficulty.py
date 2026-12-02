"""How hard is a Wordle answer for a player who always makes an uncertainty-minimizing guess?

At each turn the player knows the set S of answers still consistent with the
responses so far.  For every allowed guess g we compute the expected remaining
uncertainty (in bits) after playing it:

    h(g, S) = sum over responses r of  c_r * log2(c_r) / |S|

where c_r is the number of answers in S that would give response r to g.
The player picks a guess with minimal h.  When several guesses tie, we break
the tie the same way Wordle.py does: a guess that could itself be the answer
(i.e. is in S) is preferred over one that can't.  If that still leaves several
guesses, the player picks one of them uniformly at random.

Objective (--objective, default entropy): what "best guess" means above the
endgame.  entropy minimizes h as above; parts maximizes the number of distinct
responses (Hartley entropy, the "most parts" rule from Mastermind); minimax
minimizes the size of the largest bucket (Knuth's Mastermind rule).  The same
tie-breaking applies to all three.

Endgame (--endgame N, default 0 = off): once N or fewer answers remain, the
player stops minimizing bits and instead plays exactly optimally, minimizing
the expected number of guesses still needed (averaged over the answers left,
all equally likely).  Every guess achieving that minimum is a branch.

Lookahead (--lookahead K, default 0 = off): with more than the endgame number
of answers left, instead of taking the single best guess by bits, the player
shortlists the K best guesses by bits and picks the one with the lowest
estimated expected number of guesses, looking two guesses deep: for each
response to the guess it assumes the best follow-up guess (again from that
bucket's K best by bits) and values whatever is left after that with the exact
solver if it is within the endgame size, or with an estimate of the expected
guesses for a set of that size (see estimated_guesses) if not.

So for a fixed answer the game is a tree: each node is a candidate set S, each
tied optimal guess is a branch (equally weighted), and the answer's response
to that guess determines the child node.  This script walks the whole tree
and reports the probability distribution of the number of guesses needed and
its mean.

Usage:
    python answer_difficulty.py woozy
    python answer_difficulty.py --tree jazzy
    python answer_difficulty.py --endgame 20 --tree woozy
    python answer_difficulty.py --endgame 50 --lookahead 10 --tree woozy
    python answer_difficulty.py --start=trice,salon woozy
    python answer_difficulty.py --hard --dbname plausible-wordle.sqlite woozy jazzy
"""

import argparse
import json
import os
import sqlite3
import sys
import time
from fractions import Fraction

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TIE_TOLERANCE = 1e-9   # bits (or guesses, in the endgame); closer values count as tied


def estimated_guesses(m):
    """Rough expected number of guesses to finish from m equally likely answers.

    Used only by --lookahead, for sets too big to solve exactly.  Fitted to
    exact solves of sets reached in play on the 2315-answer db (8 -> 2.10,
    15 -> 2.29, 35 -> 2.47, 75 -> 2.65), and never below the (2m - 1)/m
    lower bound.
    """
    if m <= 1:
        return float(m)
    return max((2 * m - 1) / m, 1.55 + 0.18 * np.log2(m))


def log(msg):
    print(msg, file=sys.stderr, flush=True)


def load(db_path):
    """Return (guesses, answers, R) where R[g, a] is the response index (uint8).

    Same loader and cache layout as good-guesses/two-guesses/two-guesses-sqlite.py:
    the score matrix is read from sqlite once and cached as a hidden .npy file.
    """
    if not os.path.exists(db_path):
        sys.exit(f"no database at {db_path}")
    con = sqlite3.connect(db_path)
    answers = [r[0] for r in con.execute("select answer from answers order by answer")]
    guesses = [r[0] for r in con.execute("select guess from guesses order by guess")]

    real_db = os.path.realpath(db_path)
    stamp = f"{os.path.getsize(real_db)}-{int(os.path.getmtime(real_db))}"
    cache = os.path.join(os.path.dirname(real_db), f".scores-{os.path.basename(real_db)}-{stamp}.npy")
    if os.path.exists(cache):
        R = np.load(cache)
    else:
        log("reading scores from sqlite (one-time, cached afterwards)...")
        t0 = time.time()
        responses = {r[0]: i for i, r in enumerate(con.execute("select score from responses order by score"))}
        assert len(responses) < 256
        flat = np.empty(len(guesses) * len(answers), dtype=np.uint8)
        cur = con.execute("select score from scores order by guess, answer")
        pos = 0
        while True:
            rows = cur.fetchmany(1_000_000)
            if not rows:
                break
            flat[pos:pos + len(rows)] = [responses[r[0]] for r in rows]
            pos += len(rows)
        assert pos == len(flat), f"expected {len(flat)} scores, got {pos}"
        R = flat.reshape(len(guesses), len(answers))
        np.save(cache, R)
        log(f"  done in {time.time() - t0:.0f}s")
    con.close()
    return guesses, answers, R


class Solver:
    def __init__(self, guesses, answers, R, hard_mode=False, endgame=0, lookahead=0, objective="entropy"):
        self.guesses = guesses
        self.answers = answers
        self.R = R
        self.hard_mode = hard_mode
        self.endgame = endgame
        self.lookahead = lookahead
        self.objective = objective
        self._value = {}  # (candidate set, depth) -> estimated expected guesses
        self.gidx = {g: i for i, g in enumerate(guesses)}
        self.aidx = {a: i for i, a in enumerate(answers)}
        # answer index -> guess index (every answer must also be a valid guess)
        self.answer_as_guess = np.array([self.gidx[a] for a in answers])
        # guess index -> answer index (or -1 if the guess can't be an answer)
        self.guess_as_answer = np.array([self.aidx.get(g, -1) for g in guesses])
        self.L = np.zeros(len(answers) + 1)
        self.L[1:] = np.log2(np.arange(1, len(answers) + 1))
        self._best = {}   # candidate set (bytes) -> (description, [optimal guess indexes])
        self._exact = {}  # candidate set (bytes) -> (expected guesses, [optimal guess indexes])
        self._dist = {}   # (candidate set, answer) -> {num guesses: probability}

    def expected_uncertainty(self, S, pool):
        """h(g, S) for every guess index in pool."""
        n = len(S)
        sub = self.R[np.ix_(pool, S)].astype(np.int64)
        keys = sub + (np.arange(len(pool), dtype=np.int64) * 256)[:, None]
        counts = np.bincount(keys.ravel(), minlength=len(pool) * 256)
        return self.L[counts[keys]].sum(axis=1) / n

    def score_guesses(self, S, pool):
        """(score to minimize for each guess in pool, formatter for the best score)."""
        if self.objective == "entropy":
            return self.expected_uncertainty(S, pool), lambda v: f"expected {v:.3f} bits"
        sub = self.R[np.ix_(pool, S)].astype(np.int64)
        keys = sub + (np.arange(len(pool), dtype=np.int64) * 256)[:, None]
        counts = np.bincount(keys.ravel(), minlength=len(pool) * 256).reshape(len(pool), 256)
        if self.objective == "parts":
            return -(counts > 0).sum(axis=1).astype(float), lambda v: f"{-v:.0f} responses"
        if self.objective == "minimax":
            return counts.max(axis=1).astype(float), lambda v: f"largest bucket {v:.0f}"
        raise ValueError(f"unknown objective {self.objective}")

    def pool(self, S):
        """Guess indexes the player may use when the candidates are S."""
        if self.hard_mode:
            return self.answer_as_guess[S]
        return np.arange(len(self.guesses))

    def optimal_guesses(self, S):
        key = S.tobytes()
        if key not in self._best:
            if len(S) <= self.endgame:
                cost, best = self.exact(S)
                self._best[key] = (f"exact: {cost:.3f} more guesses expected", best)
            elif self.lookahead:
                cands = self.shortlist(S)
                costs = np.array([self.guess_cost(S, g, 1) for g in cands])
                cmin = costs.min()
                best = [int(g) for g, c in zip(cands, costs) if c <= cmin + TIE_TOLERANCE]
                self._best[key] = (f"lookahead: ~{cmin:.3f} more guesses expected", best)
            else:
                pool = self.pool(S)
                score, how = self.score_guesses(S, pool)
                smin = score.min()
                tied = pool[score <= smin + TIE_TOLERANCE]
                compatible = tied[np.isin(self.guess_as_answer[tied], S)]
                best = compatible if len(compatible) else tied
                self._best[key] = (how(smin), [int(g) for g in best])
        return self._best[key]

    def shortlist(self, S):
        """The K best guesses for S by expected bits, plus any tied with the K-th."""
        pool = self.pool(S)
        h = self.expected_uncertainty(S, pool)
        k = min(self.lookahead, len(pool))
        cutoff = np.partition(h, k - 1)[k - 1]
        return [int(g) for g in pool[h <= cutoff + TIE_TOLERANCE]]

    def guess_cost(self, S, g, depth):
        """Estimated expected guesses to finish from S if the next guess is g."""
        n = len(S)
        responses = self.R[g, S]
        win = self.R[g, self.guess_as_answer[g]] if self.guess_as_answer[g] >= 0 else -1
        cost = 1.0
        for r in np.unique(responses):
            if r != win:
                B = S[responses == r]
                cost += len(B) / n * self.value(B, depth)
        return cost

    def value(self, S, depth):
        """Estimated expected guesses to finish from S, searching `depth` more guesses."""
        if len(S) == 1:
            return 1.0
        if len(S) <= self.endgame:
            return self.exact(S)[0]
        if depth == 0:
            return estimated_guesses(len(S))
        key = (S.tobytes(), depth)
        if key not in self._value:
            self._value[key] = min(self.guess_cost(S, g, depth - 1) for g in self.shortlist(S))
        return self._value[key]

    def exact(self, S):
        """(min expected number of guesses to finish, [all guesses achieving it]) for candidates S.

        f(S) = min over g of  1 + sum over responses r other than all-green of |B_r|/|S| * f(B_r)

        Guesses are tried in order of a lower bound on that cost, which assumes
        every non-winning bucket will be finished as fast as is conceivable:
        a bucket of size m costs at least (2m - 1)/m, i.e. guess one of its
        words and have it split the rest into singletons.  Once the bound
        exceeds the best cost found, no remaining guess can match it.
        """
        key = S.tobytes()
        if key in self._exact:
            return self._exact[key]
        n = len(S)
        if n == 1:
            result = (1.0, [int(self.answer_as_guess[S[0]])])
            self._exact[key] = result
            return result
        pool = self.pool(S)
        sub = self.R[np.ix_(pool, S)].astype(np.int64)
        keys = sub + (np.arange(len(pool), dtype=np.int64) * 256)[:, None]
        counts = np.bincount(keys.ravel(), minlength=len(pool) * 256).reshape(len(pool), 256)
        is_cand = np.isin(self.guess_as_answer[pool], S).astype(np.int64)
        n_buckets = (counts > 0).sum(axis=1) - is_cand        # buckets that don't win now
        lower = 1 + (2 * (n - is_cand) - n_buckets) / n
        order = np.argsort(lower, kind="stable")
        best_cost, best = np.inf, []
        for i in order:
            if lower[i] > best_cost + TIE_TOLERANCE:
                break
            g = int(pool[i])
            responses = self.R[g, S]
            win = self.R[g, self.guess_as_answer[g]] if self.guess_as_answer[g] >= 0 else -1
            cost = 1.0
            for r in np.unique(responses):
                if r == win:
                    continue
                B = S[responses == r]
                cost += len(B) / n * (1.0 if len(B) == 1 else self.exact(B)[0])
                if cost > best_cost + TIE_TOLERANCE:
                    break
            if cost < best_cost - TIE_TOLERANCE:
                best_cost, best = cost, [g]
            elif cost <= best_cost + TIE_TOLERANCE:
                best.append(g)
        result = (best_cost, best)
        self._exact[key] = result
        return result

    def narrow(self, S, g, a):
        """Candidates in S that give the same response to guess g as answer a does."""
        return S[self.R[g, S] == self.R[g, a]]

    def distribution(self, S, a):
        """{k: P(answer a takes exactly k more guesses)} starting from candidate set S."""
        key = (S.tobytes(), a)
        if key in self._dist:
            return self._dist[key]
        _, best = self.optimal_guesses(S)
        w = Fraction(1, len(best))
        dist = {}
        for g in best:
            if self.guess_as_answer[g] == a:
                sub = {1: Fraction(1)}
            else:
                sub = {k + 1: p for k, p in self.distribution(self.narrow(S, g, a), a).items()}
            for k, p in sub.items():
                dist[k] = dist.get(k, 0) + w * p
        self._dist[key] = dist
        return dist

    def tree(self, S, a, depth, prob, out):
        """Collect the tree of play as printable lines.

        Tied guesses that leave the same candidate set for this answer lead to
        identical subtrees, so they are printed as one branch.
        """
        how, best = self.optimal_guesses(S)
        groups = {}   # child candidate set (or None if solved) -> [guess indexes]
        for g in best:
            child = None if self.guess_as_answer[g] == a else self.narrow(S, g, a).tobytes()
            groups.setdefault(child, []).append(g)
        indent = "  " * depth
        for child, gs in groups.items():
            w = prob * Fraction(len(gs), len(best))
            words = [self.guesses[g] for g in gs]
            label = words[0] if len(words) == 1 else \
                f"{', '.join(words[:4])}{', ...' if len(words) > 4 else ''} ({len(words)} of {len(best)} tied)"
            if child is None:
                out.append(f"{indent}{depth + 1}. {label}  solved  p={float(w):.4f}")
            else:
                S2 = np.frombuffer(child, dtype=S.dtype)
                out.append(f"{indent}{depth + 1}. {label}  {len(S)} -> {len(S2)} left "
                           f"({how})  p={float(w):.4f}")
                self.tree(S2, a, depth + 1, w, out)

    def rate(self, answer, start=(), show_tree=False):
        if answer not in self.aidx:
            sys.exit(f"{answer}: not in the answer list")
        a = self.aidx[answer]
        S = np.arange(len(self.answers))
        played = 0
        lines = []
        for word in start:
            if word not in self.gidx:
                sys.exit(f"{word}: not in the guess list")
            g = self.gidx[word]
            played += 1
            if self.guess_as_answer[g] == a:
                lines.append(f"{played}. {word}  solved (fixed start)")
                return self.report(answer, start, {played: Fraction(1)}, lines if show_tree else None)
            S2 = self.narrow(S, g, a)
            lines.append(f"{'  ' * (played - 1)}{played}. {word}  ({len(S)} -> {len(S2)} left, fixed start)")
            S = S2
        dist = {k + played: p for k, p in self.distribution(S, a).items()}
        if show_tree:
            self.tree(S, a, played, Fraction(1), lines)
        return self.report(answer, start, dist, lines if show_tree else None)

    def report(self, answer, start, dist, lines):
        mean = sum(k * p for k, p in dist.items())
        out = {
            "answer": answer,
            "start": list(start),
            "hard_mode": self.hard_mode,
            "endgame": self.endgame,
            "lookahead": self.lookahead,
            "expected_guesses": round(float(mean), 6),
            "distribution": {k: round(float(dist[k]), 6) for k in sorted(dist)},
            "max_guesses": max(dist),
        }
        if lines is not None:
            out["tree"] = lines
        return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("answers", nargs="+", help="answer word(s) to rate")
    ap.add_argument("--dbname", default="wordle.sqlite")
    ap.add_argument("--dbfolder", default=os.path.join(HERE, "..", "db"))
    ap.add_argument("--hard", action="store_true", help="hard mode: only guess words that could be the answer")
    ap.add_argument("--start", default="", help="comma-separated fixed opening guesses, e.g. trice,salon")
    ap.add_argument("--endgame", type=int, default=0, metavar="N",
                    help="play exactly optimally (min expected guesses) once N or fewer answers remain")
    ap.add_argument("--objective", choices=["entropy", "parts", "minimax"], default="entropy",
                    help="how to pick the best guess: min expected bits, most distinct responses, "
                         "or smallest largest bucket")
    ap.add_argument("--lookahead", type=int, default=0, metavar="K",
                    help="above the endgame, pick among the K best guesses by bits by looking two guesses deep")
    ap.add_argument("--tree", action="store_true", help="also print every path through the tree of play")
    args = ap.parse_args()

    guesses, answers, R = load(os.path.join(args.dbfolder, args.dbname))
    solver = Solver(guesses, answers, R, hard_mode=args.hard, endgame=args.endgame, lookahead=args.lookahead, objective=args.objective)
    start = [w.strip().lower() for w in args.start.split(",") if w.strip()]
    results = [solver.rate(a.lower(), start, args.tree) for a in args.answers]
    for r in results:
        tree = r.pop("tree", None)
        print(json.dumps(r, indent=4))
        if tree:
            print("\n".join(tree))


if __name__ == "__main__":
    main()
