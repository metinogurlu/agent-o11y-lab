from math import isclose

import pytest

from agent_o11y_lab.stats import (
    cluster_bootstrap_ci,
    paired_diff,
    pass_at_1,
    pass_at_1_ci,
    pass_at_k,
    pass_at_k_task,
    task_rates,
)


def test_pass_at_k_task_known_values() -> None:
    assert pass_at_k_task(10, 0, 1) == 0.0
    assert pass_at_k_task(10, 10, 5) == 1.0
    assert isclose(pass_at_k_task(10, 3, 1), 0.3)
    # 1 - C(7,2)/C(10,2) = 1 - 21/45
    assert isclose(pass_at_k_task(10, 3, 2), 1 - 21 / 45)
    # fewer failures than k: always at least one success
    assert pass_at_k_task(5, 4, 2) == 1.0
    # Chen et al.: n=200, c=10, k=1 is c/n
    assert isclose(pass_at_k_task(200, 10, 1), 0.05)


def test_pass_at_k_task_rejects_bad_k() -> None:
    with pytest.raises(ValueError):
        pass_at_k_task(3, 1, 4)


def test_pass_at_k_equals_pass_at_1_for_k1() -> None:
    t = {"a": [1, 0, 0, 1], "b": [0, 0, 0, 0], "c": [1, 1, 1, 1]}
    assert isclose(pass_at_k(t, 1), pass_at_1(t))
    assert isclose(pass_at_1(t), (0.5 + 0 + 1) / 3)


def test_pass_at_1_weights_tasks_equally() -> None:
    assert task_rates({"a": [1], "b": [0, 0, 0, 1]}) == {"a": 1.0, "b": 0.25}
    assert isclose(pass_at_1({"a": [1], "b": [0, 0, 0, 1]}), 0.625)


def test_pass_at_k_hand_computed() -> None:
    t = {"a": [1, 0, 0], "b": [0, 0, 0]}  # a: 1-C(2,2)/C(3,2)=2/3, b: 0
    assert isclose(pass_at_k(t, 2), 1 / 3)


def test_bootstrap_is_seeded_and_bounded() -> None:
    vals = [1.0, 0.0, 0.0, 1.0, 1.0, 0.0, 1.0, 0.0]
    assert cluster_bootstrap_ci(vals) == cluster_bootstrap_ci(vals)
    assert cluster_bootstrap_ci(vals, resamples=50, seed=1) == cluster_bootstrap_ci(
        vals, resamples=50, seed=1
    )
    lo, hi = cluster_bootstrap_ci(vals)
    assert 0 <= lo < 0.5 < hi <= 1


def test_bootstrap_degenerate_cases() -> None:
    assert cluster_bootstrap_ci([1.0, 1.0, 1.0]) == (1.0, 1.0)
    assert cluster_bootstrap_ci([0.25]) == (0.25, 0.25)
    with pytest.raises(ValueError):
        cluster_bootstrap_ci([])


def test_bootstrap_ci_matches_normal_approximation() -> None:
    vals = [1.0] * 50 + [0.0] * 50  # p=.5, n=100: se = .05, so about 0.5 +- 0.098
    lo, hi = cluster_bootstrap_ci(vals)
    assert abs(lo - 0.402) < 0.015 and abs(hi - 0.598) < 0.015


def test_pass_at_1_ci_resamples_tasks() -> None:
    t = {"a": [1, 1], "b": [0, 0]}
    assert pass_at_1_ci(t) == (0.0, 1.0)


def test_paired_diff_uses_shared_tasks_only() -> None:
    a = {"t1": [1], "t2": [1], "t3": [0], "only_a": [1]}
    b = {"t1": [0], "t2": [1], "t3": [0], "only_b": [0]}
    diff, (lo, hi), n = paired_diff(a, b)
    assert n == 3 and isclose(diff, 1 / 3)
    assert lo <= diff <= hi


def test_paired_diff_identical_is_zero_and_no_overlap_fails() -> None:
    t = {"a": [1, 0], "b": [0, 0]}
    assert paired_diff(t, t) == (0.0, (0.0, 0.0), 2)
    with pytest.raises(ValueError):
        paired_diff({"a": [1]}, {"b": [1]})
