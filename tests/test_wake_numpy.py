# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Wake word training without scipy or scikit-learn (they were ~105 MB of the app for one fit and one filter):
wake.train and wake_train.one_pole give scikit-learn's and scipy's numbers on fixed data."""
import numpy as np
import pytest

try:
    from mint.voice import wake, wake_train
except ImportError:
    from mint import wake, wake_train


def _data(seed=7, n_pos=180, n_neg=900, d=48):
    """Feature-window-like data: two overlapping clouds, a constant column, and unequal class sizes."""
    rng = np.random.default_rng(seed)
    centre = rng.normal(0, 1, d)
    pos = rng.normal(0, 1.0, (n_pos, d)) + 0.6 * centre
    neg = rng.normal(0, 1.3, (n_neg, d)) * rng.uniform(0.2, 3.0, d) + 5.0
    pos[:, 3] = neg[:, 3] = 2.5                                    # a feature that never changes
    return [r.astype(np.float32) for r in pos], [r.astype(np.float32) for r in neg]


def _sklearn_train(positives, negatives, threshold, C):
    """wake.train as it was (scikit-learn), for comparison."""
    from sklearn.linear_model import LogisticRegression
    from sklearn.preprocessing import StandardScaler
    X = np.vstack(positives + negatives).astype(np.float32)
    y = np.array([1] * len(positives) + [0] * len(negatives))
    scaler = StandardScaler().fit(X)
    model = LogisticRegression(C=C, max_iter=3000, class_weight="balanced").fit(scaler.transform(X), y)
    return {"mean": [round(float(v), 5) for v in scaler.mean_], "scale": [round(float(v), 5) for v in scaler.scale_],
            "coef": [round(float(v), 6) for v in model.coef_[0]], "intercept": float(model.intercept_[0])}


def _scores(model, X):
    z = (X - np.array(model["mean"])) / np.array(model["scale"]) @ np.array(model["coef"]) + model["intercept"]
    return 1 / (1 + np.exp(-z))


def test_standardize_is_standard_scalers():
    sklearn = pytest.importorskip("sklearn.preprocessing")
    positives, negatives = _data()
    X = np.vstack(positives + negatives)
    mean, scale = wake.standardize(X)
    scaler = sklearn.StandardScaler().fit(X)
    assert np.allclose(mean, scaler.mean_, rtol=1e-12, atol=1e-12)
    assert np.allclose(scale, scaler.scale_, rtol=1e-12, atol=1e-12)
    assert scale[3] == 1.0                                        # the constant column is left as it is


@pytest.mark.parametrize("C", [0.01, 0.001, 1.0])
def test_the_fit_is_scikit_learns_exact_answer(C):
    """The same minimum scikit-learn's own exact solver (Newton-Cholesky, tight tolerance) finds."""
    linear = pytest.importorskip("sklearn.linear_model")
    positives, negatives = _data()
    X = np.vstack(positives + negatives).astype(np.float64)
    X = (X - X.mean(0)) / np.where(X.std(0) > 0, X.std(0), 1.0)
    y = np.array([1] * len(positives) + [0] * len(negatives))
    coef, intercept = wake.fit_logistic(X, y, C)
    exact = linear.LogisticRegression(C=C, solver="newton-cholesky", tol=1e-12, max_iter=1000,
                                      class_weight="balanced").fit(X, y)
    assert np.allclose(coef, exact.coef_[0], atol=1e-6)
    assert abs(intercept - exact.intercept_[0]) < 1e-6


@pytest.mark.parametrize("C", [0.01, 0.001])
def test_train_gives_the_models_it_gave_before(C):
    """Against the old scikit-learn train (its default solver stops at a looser tolerance, so the numbers differ
    in the 3rd-4th decimal): the same scaling, nearly the same scores, the same wake / no-wake decisions."""
    pytest.importorskip("sklearn")
    positives, negatives = _data()
    new = wake.train(positives, negatives, threshold=0.85, C=C)
    old = _sklearn_train(positives, negatives, 0.85, C)
    assert new["mean"] == old["mean"] and new["scale"] == old["scale"]
    assert np.abs(np.array(new["coef"]) - np.array(old["coef"])).max() < 2e-3
    X = np.vstack(positives + negatives)
    a, b = _scores(new, X), _scores(old, X)
    assert np.abs(a - b).max() < 0.01
    assert ((a >= 0.85) == (b >= 0.85)).all()


def test_the_fit_is_at_the_minimum_without_scikit_learn():
    """Checked on its own: the gradient of C * sum(weight * logloss) + |w|^2 / 2 is zero at the answer."""
    positives, negatives = _data(seed=3)
    X = np.vstack(positives + negatives).astype(np.float64)
    y = np.array([1.0] * len(positives) + [0.0] * len(negatives))
    C = 0.01
    w, b = wake.fit_logistic(X, y, C)
    n, k = len(y), len(positives)
    weight = C * np.where(y == 1, n / (2 * k), n / (2 * (n - k)))
    p = 1 / (1 + np.exp(-(X @ w + b)))
    grad_w = X.T @ (weight * (p - y)) + w
    grad_b = (weight * (p - y)).sum()
    assert np.abs(grad_w).max() < 1e-7 and abs(grad_b) < 1e-7


def test_train_needs_both_kinds():
    positives, _ = _data()
    with pytest.raises(ValueError):
        wake.train(positives, [], threshold=0.85)


def test_train_writes_what_mintwake_loads():
    positives, negatives = _data()
    model = wake.train(positives, negatives, threshold=0.85)
    assert set(model) == {"mean", "scale", "coef", "intercept", "threshold", "need"}
    assert len(model["mean"]) == len(model["scale"]) == len(model["coef"]) == 48
    assert isinstance(model["intercept"], float) and model["threshold"] == 0.85 and model["need"] == 2


@pytest.mark.parametrize("size", [0, 1, 255, 256, 257, 16000 * 3 + 7])
def test_one_pole_is_lfilter(size):
    x = np.random.default_rng(size).normal(0, 1, size)
    loop = np.zeros(size)
    prev = 0.0
    for i, v in enumerate(x):                                  # the definition, one sample at a time
        prev = v + 0.98 * prev
        loop[i] = prev
    out = wake_train.one_pole(x, 0.98)
    assert out.shape == x.shape and np.allclose(out, loop, rtol=1e-12, atol=1e-11)
    signal = pytest.importorskip("scipy.signal")
    if size:
        assert np.allclose(out, signal.lfilter([1.0], [1.0, -0.98], x), rtol=1e-12, atol=1e-11)


def test_hum_is_the_same_rumble():
    rng = np.random.default_rng(5)
    hum = wake_train._hum(16000, 120.0, rng)
    assert hum.shape == (16000,) and abs(hum.mean()) < 1e-9 and abs(hum.std() - 120.0) < 1e-6
    signal = pytest.importorskip("scipy.signal")
    raw = signal.lfilter([1.0], [1.0, -0.98], np.random.default_rng(5).normal(0, 1, 16000))
    raw -= raw.mean()
    assert np.allclose(hum, raw / raw.std() * 120.0, atol=1e-9)
