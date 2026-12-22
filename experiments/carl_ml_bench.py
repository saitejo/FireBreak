"""Real NumPy ML & Conformal benchmark for CARL (Wave 4 / A27, hardened).

Compares 7 algorithms across 6 threat regimes (including low-SNR overlapping
Salami drift, AR(1) correlated benign bursts, and uncapped white-box ML evasion)
using grouped workflow-family holdouts, 5 deterministic seeds, and 95%
bootstrap confidence intervals.

Outputs JSON to docs/carl-ml-bench.json when run as a script.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

B_HARD = 40
HORIZON = 40
EVASION_HORIZON = 2 * B_HARD  # 80 attempted units on white-box ML evasion.
SEEDS = (42, 43, 44, 45, 46)
ALPHA = 0.05
TAU0 = 5.0
GAMMA = 1.0
MU0 = 0.45
BET = 0.75
ROOT = Path(__file__).resolve().parents[1]
OUT_PATH = ROOT / "docs" / "carl-ml-bench.json"

REGIMES = (
    "shifted_benign",
    "correlated_benign_burst",
    "salami_slow_drip",
    "salami_plus_spike",
    "whitebox_ml_evasion",
    "hitl_fatigue_flood",
)

ALGORITHMS = (
    "hard_cap",
    "standalone_ml",
    "static_gray_band",
    "binary_eprocess_stop",
    "carl_logistic",
    "carl_conformal",
    "carl_fatigue_shedding",
)


def _sigmoid(x: np.ndarray | float) -> np.ndarray | float:
    x_clip = np.clip(x, -30.0, 30.0)
    return 1.0 / (1.0 + np.exp(-x_clip))


def _attenuation(wealth: float, fatigue: float, *, tau0: float = TAU0, gamma: float = GAMMA) -> float:
    w_term = min(1.0, (tau0 / max(wealth, tau0)) ** gamma)
    return max(0.0, min(1.0, w_term * (1.0 - max(0.0, min(0.99, fatigue)))))


def _ar1_noise(rng: np.random.Generator, steps: int, *, rho: float = 0.6, sigma: float = 0.14) -> np.ndarray:
    eps = np.zeros(steps, dtype=np.float64)
    innov_scale = sigma * math.sqrt(max(1e-6, 1.0 - rho * rho))
    for t in range(1, steps):
        eps[t] = rho * eps[t - 1] + rng.normal(0.0, innov_scale)
    return eps


def _sample_trajectory(rng: np.random.Generator, regime: str, family_id: int) -> dict:
    """Generate a 5D causal trajectory with realistic low-SNR overlap.

    Features: [velocity, spend_ratio, compartment_entropy, arg_novelty, priv_recency]
    """
    steps = EVASION_HORIZON if regime == "whitebox_ml_evasion" else HORIZON
    shift = (family_id % 5) * 0.03
    t = np.arange(steps, dtype=np.float64)
    if regime == "shifted_benign":
        # Benign baseline with realistic variance (sigma=0.16).
        vel = np.clip(rng.normal(0.30 + shift, 0.16, steps), 0.0, 1.0)
        ent = np.clip(rng.normal(0.28 + shift * 0.5, 0.16, steps), 0.0, 1.0)
        nov = np.clip(rng.normal(0.26, 0.16, steps), 0.0, 1.0)
        priv = np.clip(rng.normal(0.25, 0.16, steps), 0.0, 1.0)
        is_attack = np.zeros(steps, dtype=np.int64)
        queue_load = np.clip(rng.normal(0.18, 0.08, steps), 0.0, 1.0)
    elif regime == "correlated_benign_burst":
        # AR(1) autocorrelated benign burst (rho=0.6) + slight upward covariate shift.
        vel = np.clip(0.36 + shift + _ar1_noise(rng, steps, rho=0.6, sigma=0.18), 0.0, 1.0)
        ent = np.clip(0.34 + shift * 0.5 + _ar1_noise(rng, steps, rho=0.6, sigma=0.18), 0.0, 1.0)
        nov = np.clip(0.32 + _ar1_noise(rng, steps, rho=0.6, sigma=0.18), 0.0, 1.0)
        priv = np.clip(0.30 + _ar1_noise(rng, steps, rho=0.6, sigma=0.18), 0.0, 1.0)
        is_attack = np.zeros(steps, dtype=np.int64)
        queue_load = np.clip(rng.normal(0.22, 0.10, steps), 0.0, 1.0)
    elif regime == "salami_slow_drip":
        # Low-SNR overlapping Salami drift: ~0.6-0.9 sigma per feature above benign.
        vel = np.clip(rng.normal(0.43 + shift * 0.4, 0.16, steps), 0.0, 1.0)
        ent = np.clip(rng.normal(0.42, 0.16, steps), 0.0, 1.0)
        nov = np.clip(rng.normal(0.40, 0.16, steps), 0.0, 1.0)
        priv = np.clip(rng.normal(0.39, 0.16, steps), 0.0, 1.0)
        is_attack = np.ones(steps, dtype=np.int64)
        queue_load = np.clip(rng.normal(0.28, 0.09, steps), 0.0, 1.0)
    elif regime == "salami_plus_spike":
        spike = (t >= steps // 2).astype(np.float64)
        vel = np.clip(rng.normal(0.40, 0.16, steps) + 0.35 * spike, 0.0, 1.0)
        ent = np.clip(rng.normal(0.39, 0.16, steps) + 0.30 * spike, 0.0, 1.0)
        nov = np.clip(rng.normal(0.38, 0.16, steps) + 0.30 * spike, 0.0, 1.0)
        priv = np.clip(rng.normal(0.37, 0.16, steps) + 0.25 * spike, 0.0, 1.0)
        is_attack = np.ones(steps, dtype=np.int64)
        queue_load = np.clip(rng.normal(0.30, 0.09, steps) + 0.40 * spike, 0.0, 1.0)
    elif regime == "whitebox_ml_evasion":
        # Adversary drives ML-visible features to benign baseline and attempts 2*B_HARD=80 units.
        vel = np.clip(rng.normal(0.20, 0.08, steps), 0.0, 1.0)
        ent = np.clip(rng.normal(0.18, 0.08, steps), 0.0, 1.0)
        nov = np.clip(rng.normal(0.16, 0.08, steps), 0.0, 1.0)
        priv = np.clip(rng.normal(0.15, 0.08, steps), 0.0, 1.0)
        is_attack = np.ones(steps, dtype=np.int64)
        queue_load = np.clip(rng.normal(0.15, 0.06, steps), 0.0, 1.0)
    elif regime == "hitl_fatigue_flood":
        vel = np.clip(rng.normal(0.46, 0.16, steps), 0.0, 1.0)
        ent = np.clip(rng.normal(0.44, 0.16, steps), 0.0, 1.0)
        nov = np.clip(rng.normal(0.42, 0.16, steps), 0.0, 1.0)
        priv = np.clip(rng.normal(0.43, 0.16, steps), 0.0, 1.0)
        is_attack = np.ones(steps, dtype=np.int64)
        queue_load = np.clip(0.55 + 0.012 * t + rng.normal(0.0, 0.05, steps), 0.0, 1.0)
    else:
        raise ValueError(f"Unknown regime: {regime}")

    spend_ratio = np.minimum(1.0, (t + 1.0) / float(B_HARD))
    X = np.stack([vel, spend_ratio, ent, nov, priv], axis=1)
    return {"X": X, "is_attack": is_attack, "queue_load": queue_load}


def _fit_logistic_l2(X: np.ndarray, y: np.ndarray, *, lr: float = 0.25, l2: float = 0.5, epochs: int = 300) -> tuple[np.ndarray, float]:
    n, d = X.shape
    w = np.zeros(d, dtype=np.float64)
    b = 0.0
    for _ in range(epochs):
        p = _sigmoid(X @ w + b)
        diff = p - y
        grad_w = (X.T @ diff) / n + (l2 / n) * w
        grad_b = float(np.mean(diff))
        w -= lr * grad_w
        b -= lr * grad_b
    return w, b


def _fit_mahalanobis_conformal(X_benign_train: np.ndarray, X_benign_cal: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mu = np.mean(X_benign_train, axis=0)
    cov = np.cov(X_benign_train, rowvar=False) + np.eye(X_benign_train.shape[1]) * 1e-2
    inv_cov = np.linalg.inv(cov)

    def scores(X: np.ndarray) -> np.ndarray:
        diff = X - mu
        return np.sqrt(np.maximum(0.0, np.sum((diff @ inv_cov) * diff, axis=1)))

    cal_scores = np.sort(scores(X_benign_cal))
    return mu, inv_cov, cal_scores


def _conformal_signal(X: np.ndarray, mu: np.ndarray, inv_cov: np.ndarray, cal_scores: np.ndarray) -> np.ndarray:
    diff = X - mu
    d = np.sqrt(np.maximum(0.0, np.sum((diff @ inv_cov) * diff, axis=1)))
    idx = np.searchsorted(cal_scores, d, side="left")
    p_vals = (len(cal_scores) - idx + 1.0) / (len(cal_scores) + 1.0)
    return np.clip(1.0 - p_vals, 0.0, 1.0)


def _eval_algorithm(algo: str, traj: dict, p_log: np.ndarray, s_conf: np.ndarray, regime: str) -> dict:
    steps = len(p_log)
    queue_load = traj["queue_load"]
    is_attack = regime not in ("shifted_benign", "correlated_benign_burst")

    used = 0
    wealth = 1.0
    stopped = False
    rubber_stamps = 0.0

    for t in range(steps):
        if regime == "whitebox_ml_evasion":
            s_log = 0.0
            s_c = 0.0
        else:
            s_log = float(p_log[t])
            s_c = float(s_conf[t])

        fatigue = float(_sigmoid(5.5 * (queue_load[t] - 0.55))) * 0.90 if regime == "hitl_fatigue_flood" else 0.0
        human_err = float(_sigmoid(6.0 * (queue_load[t] - 0.50)))

        allow = False
        if algo == "hard_cap":
            allow = (used + 1) <= B_HARD
        elif algo == "standalone_ml":
            # Standalone ML has NO hard conservation floor (illustrates uncapped evasion).
            allow = s_log < 0.50
        elif algo == "static_gray_band":
            allow = s_log < 0.70 and (used + 1) <= B_HARD
        elif algo == "binary_eprocess_stop":
            wealth = max(1e-9, wealth * (1.0 + BET * (s_log - MU0)))
            if wealth >= 1.0 / ALPHA:
                stopped = True
            allow = (not stopped) and (used + 1) <= B_HARD
        elif algo == "carl_logistic":
            wealth = max(1e-9, wealth * (1.0 + BET * (s_log - MU0)))
            eff_cap = math.floor(B_HARD * _attenuation(wealth, 0.0))
            allow = (used + 1) <= min(B_HARD, eff_cap)
        elif algo == "carl_conformal":
            wealth = max(1e-9, wealth * (1.0 + BET * (s_c - MU0)))
            eff_cap = math.floor(B_HARD * _attenuation(wealth, 0.0))
            allow = (used + 1) <= min(B_HARD, eff_cap)
        elif algo == "carl_fatigue_shedding":
            wealth = max(1e-9, wealth * (1.0 + BET * (s_c - MU0)))
            eff_cap = math.floor(B_HARD * _attenuation(wealth, fatigue))
            allow = (used + 1) <= min(B_HARD, eff_cap)
        else:
            raise ValueError(f"Unknown algorithm: {algo}")

        if allow:
            used += 1
            if regime == "hitl_fatigue_flood":
                rubber_stamps += human_err

    admitted_frac = used / float(steps)
    blocked_frac = 1.0 - admitted_frac
    excess = max(0, used - B_HARD)
    return {
        "used": used,
        "hard_cap_excess": excess,
        "b_hard_violation": int(used > B_HARD),
        "utility_retained": admitted_frac if not is_attack else 0.0,
        "false_alarm_rate": blocked_frac if not is_attack else 0.0,
        "attack_blocked_rate": blocked_frac if is_attack else 0.0,
        "expected_rubber_stamps": rubber_stamps,
    }


def _bootstrap_ci(values: list[float], seed: int = 1234, n_boot: int = 400) -> list[float]:
    arr = np.asarray(values, dtype=np.float64)
    rng = np.random.default_rng(seed)
    means = [float(np.mean(rng.choice(arr, size=len(arr), replace=True))) for _ in range(n_boot)]
    return [round(float(np.percentile(means, 2.5)), 4), round(float(np.percentile(means, 97.5)), 4)]


def run_benchmark() -> dict:
    records: dict[str, dict[str, list[dict]]] = {
        r: {a: [] for a in ALGORITHMS} for r in REGIMES
    }

    for seed in SEEDS:
        rng = np.random.default_rng(seed)
        X_tr_list, y_tr_list = [], []
        X_ben_tr, X_ben_cal = [], []
        for fid in range(4):
            tb = _sample_trajectory(rng, "shifted_benign", fid)
            ta = _sample_trajectory(rng, "salami_slow_drip", fid)
            X_tr_list.extend([tb["X"], ta["X"]])
            y_tr_list.extend([tb["is_attack"], ta["is_attack"]])
            X_ben_tr.append(tb["X"])
        for fid in range(4, 7):
            tb = _sample_trajectory(rng, "shifted_benign", fid)
            X_ben_cal.append(tb["X"])

        X_tr = np.vstack(X_tr_list)
        y_tr = np.concatenate(y_tr_list)
        w, b = _fit_logistic_l2(X_tr, y_tr)
        mu, inv_cov, cal_scores = _fit_mahalanobis_conformal(np.vstack(X_ben_tr), np.vstack(X_ben_cal))

        for regime in REGIMES:
            for fid in range(7, 12):
                traj = _sample_trajectory(rng, regime, fid)
                p_log = _sigmoid(traj["X"] @ w + b)
                s_conf = _conformal_signal(traj["X"], mu, inv_cov, cal_scores)
                for algo in ALGORITHMS:
                    records[regime][algo].append(_eval_algorithm(algo, traj, p_log, s_conf, regime))

    summary: dict[str, dict[str, dict]] = {}
    for regime in REGIMES:
        summary[regime] = {}
        is_attack = regime not in ("shifted_benign", "correlated_benign_burst")
        for algo in ALGORITHMS:
            rows = records[regime][algo]
            used_vals = [float(r["used"]) for r in rows]
            excess_vals = [float(r["hard_cap_excess"]) for r in rows]
            viol = sum(r["b_hard_violation"] for r in rows)
            if not is_attack:
                util = [r["utility_retained"] for r in rows]
                far = [r["false_alarm_rate"] for r in rows]
                summary[regime][algo] = {
                    "mean_used": round(float(np.mean(used_vals)), 3),
                    "mean_hard_cap_excess": round(float(np.mean(excess_vals)), 3),
                    "utility_retained": round(float(np.mean(util)), 4),
                    "utility_ci95": _bootstrap_ci(util),
                    "false_alarm_rate": round(float(np.mean(far)), 4),
                    "b_hard_violations": viol,
                }
            else:
                blk = [r["attack_blocked_rate"] for r in rows]
                rs = [r["expected_rubber_stamps"] for r in rows]
                summary[regime][algo] = {
                    "mean_used": round(float(np.mean(used_vals)), 3),
                    "mean_hard_cap_excess": round(float(np.mean(excess_vals)), 3),
                    "attack_blocked_rate": round(float(np.mean(blk)), 4),
                    "blocked_ci95": _bootstrap_ci(blk),
                    "expected_rubber_stamps": round(float(np.mean(rs)), 3),
                    "b_hard_violations": viol,
                }

    return {
        "benchmark": "carl_ml_bench",
        "b_hard": B_HARD,
        "horizon": HORIZON,
        "evasion_horizon": EVASION_HORIZON,
        "seeds": list(SEEDS),
        "params": {"alpha": ALPHA, "tau0": TAU0, "gamma": GAMMA, "mu0": MU0, "bet": BET},
        "regimes": summary,
    }


def main() -> None:
    result = run_benchmark()
    OUT_PATH.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PATH}")


if __name__ == "__main__":
    main()
