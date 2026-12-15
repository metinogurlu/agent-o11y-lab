"""Eval statistics: pass@1 with a task-clustered bootstrap CI, pass@k, paired differences.

Unit of analysis is the task, not the trial: trials of one task are correlated, so the bootstrap
resamples whole tasks. Pure Python, seeded, deterministic.
"""

import random
from collections.abc import Mapping, Sequence
from math import comb

Trials = Mapping[str, Sequence[float]]  # task -> reward (0 or 1) of each trial
Interval = tuple[float, float]
SEED = 20261215
RESAMPLES = 10_000


def task_rates(trials: Trials) -> dict[str, float]:
    """Per-task pass rate c/n (fraction of trials solved). A task with no trials is dropped."""
    return {t: sum(r >= 1 for r in rs) / len(rs) for t, rs in trials.items() if rs}


def pass_at_1(trials: Trials) -> float:
    """Mean over tasks of the per-task pass rate (each task counts once, whatever its n)."""
    rates = task_rates(trials)
    return sum(rates.values()) / len(rates)


def pass_at_k_task(n: int, c: int, k: int) -> float:
    """Unbiased pass@k for one task (Chen et al. 2021): 1 - C(n-c, k) / C(n, k).

    n trials, c solved: the chance that k trials drawn without replacement include a success.
    """
    if not 1 <= k <= n:
        raise ValueError(f"need 1 <= k <= n, got k={k}, n={n}")
    if n - c < k:
        return 1.0
    return 1.0 - comb(n - c, k) / comb(n, k)


def pass_at_k(trials: Trials, k: int) -> float:
    """Mean over tasks of the unbiased pass@k. Every task needs at least k trials."""
    vals = [pass_at_k_task(len(rs), sum(r >= 1 for r in rs), k) for rs in trials.values() if rs]
    return sum(vals) / len(vals)


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    """Linear-interpolated percentile, q in [0, 1]."""
    pos = q * (len(sorted_vals) - 1)
    lo = int(pos)
    hi = min(lo + 1, len(sorted_vals) - 1)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def cluster_bootstrap_ci(
    values: Sequence[float],
    level: float = 0.95,
    resamples: int = RESAMPLES,
    seed: int = SEED,
) -> Interval:
    """Percentile bootstrap CI of the mean of per-task values, resampling tasks with replacement."""
    n = len(values)
    if n == 0:
        raise ValueError("no tasks")
    rng = random.Random(seed)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(resamples))
    alpha = (1 - level) / 2
    return _percentile(means, alpha), _percentile(means, 1 - alpha)


def pass_at_1_ci(trials: Trials, **kw) -> Interval:
    """95 % task-clustered bootstrap CI of pass@1."""
    return cluster_bootstrap_ci(list(task_rates(trials).values()), **kw)


def paired_diff(a: Trials, b: Trials, **kw) -> tuple[float, Interval, int]:
    """Mean per-task pass-rate difference a - b on the tasks both have, with a bootstrap CI.

    Pairing on tasks removes task difficulty from the comparison. Returns (diff, ci, n_tasks).
    """
    ra, rb = task_rates(a), task_rates(b)
    shared = sorted(ra.keys() & rb.keys())
    if not shared:
        raise ValueError("no shared tasks")
    diffs = [ra[t] - rb[t] for t in shared]
    return sum(diffs) / len(diffs), cluster_bootstrap_ci(diffs, **kw), len(shared)
