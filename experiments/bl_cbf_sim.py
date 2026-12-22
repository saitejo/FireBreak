"""Cross-Dimensional Physics, Control Theory & Information Theory Simulation.

Evaluates:
1. Fluid-Mechanics Analytical Verification:
   Exact Blasius boundary-layer ODE (2 f''' + f f'' = 0) solved via RK4 shooting
   vs. O(1) closed-form Pohlhausen quartic profile:
       Psi_BL(eta) = 1 - (2*eta - 2*eta^3 + eta^4) = (1 - eta)^3 * (1 + eta)
2. Dimensionless Agent Reynolds Number (Re_t) + Discrete-Time Control Barrier Function
   (DT-CBF) head-to-head simulation across 5 controllers and 4 workloads (5 seeds, 95% CIs).

Pure numpy + stdlib. Deterministic seeds.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

SEEDS = [0, 1, 2, 3, 4]
REPO_ROOT = Path(__file__).resolve().parent.parent
OUTPUT_PATH = REPO_ROOT / "docs" / "bl-cbf-sim.json"


# ---------------------------------------------------------------------------
# 1. Pohlhausen Quartic Profile & Blasius ODE Verification
# ---------------------------------------------------------------------------

def pohlhausen_psi(eta: np.ndarray | float) -> np.ndarray | float:
    """O(1) closed-form Pohlhausen quartic boundary-layer damping profile.

    Psi_BL(eta) = 1 - (2*eta - 2*eta^3 + eta^4) = (1 - eta)^3 * (1 + eta)
    for eta in [0, 1]; clamped to 1 for eta <= 0 and 0 for eta >= 1.
    """
    e = np.clip(eta, 0.0, 1.0)
    return 1.0 - (2.0 * e - 2.0 * e**3 + e**4)


def pohlhausen_psi_d1(eta: np.ndarray | float) -> np.ndarray | float:
    e = np.clip(eta, 0.0, 1.0)
    return -2.0 + 6.0 * e**2 - 4.0 * e**3


def pohlhausen_psi_d2(eta: np.ndarray | float) -> np.ndarray | float:
    e = np.clip(eta, 0.0, 1.0)
    return 12.0 * e - 12.0 * e**2


def _blasius_rk4(alpha: float, eta_max: float = 8.0, h: float = 0.01) -> tuple[np.ndarray, np.ndarray]:
    """Integrate 2 f''' + f f'' = 0 from eta=0 to eta_max with f(0)=f'(0)=0, f''(0)=alpha."""
    n_steps = int(round(eta_max / h))
    etas = np.linspace(0.0, eta_max, n_steps + 1)
    y = np.zeros((n_steps + 1, 3), dtype=np.float64)
    y[0] = [0.0, 0.0, alpha]

    def rhs(state: np.ndarray) -> np.ndarray:
        return np.array([state[1], state[2], -0.5 * state[0] * state[2]], dtype=np.float64)

    for i in range(n_steps):
        yi = y[i]
        k1 = rhs(yi)
        k2 = rhs(yi + 0.5 * h * k1)
        k3 = rhs(yi + 0.5 * h * k2)
        k4 = rhs(yi + h * k3)
        y[i + 1] = yi + (h / 6.0) * (k1 + 2.0 * k2 + 2.0 * k3 + k4)

    return etas, y


def solve_blasius_shooting(
    eta_max: float = 8.0,
    h: float = 0.01,
    tol: float = 1e-10,
    max_iter: int = 80,
) -> tuple[float, np.ndarray, np.ndarray]:
    """Solve Blasius ODE via bisection shooting on f''(0)."""
    lo, hi = 0.1, 0.6
    alpha = 0.332
    etas, y = _blasius_rk4(alpha, eta_max=eta_max, h=h)
    for _ in range(max_iter):
        alpha = 0.5 * (lo + hi)
        etas, y = _blasius_rk4(alpha, eta_max=eta_max, h=h)
        err = float(y[-1, 1] - 1.0)
        if abs(err) < tol:
            break
        if err > 0.0:
            hi = alpha
        else:
            lo = alpha
    return alpha, etas, y


def verify_blasius_vs_pohlhausen() -> dict[str, Any]:
    """Compare exact Blasius damping (1 - f'(eta)) vs Pohlhausen quartic on eta in [0, 1]."""
    alpha, etas_raw, y = solve_blasius_shooting(eta_max=8.0, h=0.01, tol=1e-10)
    f_prime = y[:, 1]
    f_prime_inf = float(f_prime[-1])

    # Find boundary-layer thickness delta_99 where f'(eta) = 0.99
    idx_99 = int(np.searchsorted(f_prime, 0.99))
    delta_99 = float(etas_raw[idx_99])

    # Standard Pohlhausen scaling delta = 5.0
    delta_std = 5.0
    mask = etas_raw <= delta_std
    eta_norm = etas_raw[mask] / delta_std
    blasius_damping = 1.0 - f_prime[mask]
    pohl_damping = pohlhausen_psi(eta_norm)
    diff = np.abs(blasius_damping - pohl_damping)
    l_inf_std = float(np.max(diff))
    l_2_std = float(np.sqrt(np.mean(diff**2)))

    # Algebraic identity check: 1 - (2e - 2e^3 + e^4) == (1 - e)^3 * (1 + e)
    grid = np.linspace(0.0, 1.0, 1001)
    p1 = pohlhausen_psi(grid)
    p2 = ((1.0 - grid) ** 3) * (1.0 + grid)
    identity_max_err = float(np.max(np.abs(p1 - p2)))

    # Wall conditions & C2 zero-jerk verification
    eps = 1e-6
    psi_0 = float(pohlhausen_psi(0.0))
    psi_1 = float(pohlhausen_psi(1.0))
    psi_d1_1 = float(pohlhausen_psi_d1(1.0))
    psi_d2_1 = float(pohlhausen_psi_d2(1.0))
    # One-sided finite difference checks near eta = 1
    fd_d1_1 = float((pohlhausen_psi(1.0) - pohlhausen_psi(1.0 - eps)) / eps)
    fd_d2_1 = float(
        (pohlhausen_psi(1.0) - 2.0 * pohlhausen_psi(1.0 - eps) + pohlhausen_psi(1.0 - 2.0 * eps))
        / (eps**2)
    )
    monotone_nonincreasing = bool(np.all(np.diff(p1) <= 1e-12))

    return {
        "blasius_f_double_prime_0": alpha,
        "blasius_f_prime_inf": f_prime_inf,
        "blasius_delta_99": delta_99,
        "pohlhausen_delta_used": delta_std,
        "l_inf_error": l_inf_std,
        "l_2_rms_error": l_2_std,
        "algebraic_identity_max_err": identity_max_err,
        "wall_conditions": {
            "psi_0": psi_0,
            "psi_1": psi_1,
            "psi_prime_1_analytic": psi_d1_1,
            "psi_double_prime_1_analytic": psi_d2_1,
            "psi_prime_1_fd": fd_d1_1,
            "psi_double_prime_1_fd": fd_d2_1,
            "c2_zero_jerk_verified": bool(
                abs(psi_0 - 1.0) < 1e-12
                and abs(psi_1) < 1e-12
                and abs(psi_d1_1) < 1e-12
                and abs(psi_d2_1) < 1e-12
            ),
            "monotone_nonincreasing": monotone_nonincreasing,
        },
    }


# ---------------------------------------------------------------------------
# 2. Bootstrap Helper
# ---------------------------------------------------------------------------

def bootstrap_ci_95(values: list[float], n_boot: int = 2000, seed: int = 42) -> dict[str, float]:
    arr = np.asarray(values, dtype=np.float64)
    mean = float(np.mean(arr))
    std = float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0
    if len(arr) <= 1 or std == 0.0:
        return {"mean": mean, "std": std, "ci_low": mean, "ci_high": mean}
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    means = np.mean(arr[idx], axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return {"mean": mean, "std": std, "ci_low": float(lo), "ci_high": float(hi)}


# ---------------------------------------------------------------------------
# 3. Agent Reynolds Number & Controllers
# ---------------------------------------------------------------------------

@dataclass
class ControllerParams:
    b_hard: float = 100.0
    tau_0: float = 2.0      # e-value ramp start
    tau_high: float = 20.0  # e-value stop threshold (alpha=0.05)
    mu_eff: float = 1.0
    eps: float = 1e-3
    re_low: float = 4.0
    re_high: float = 18.0
    power_p: float = 2.0
    hyst_unlock_streak: int = 4


def compute_reynolds(m_t: float, u_dot: float, u_t: float, params: ControllerParams) -> float:
    """Dimensionless Agent Reynolds number Re_t."""
    num = math.log(max(1.0, m_t)) * max(0.0, u_dot)
    denom = params.mu_eff * max(params.eps, 1.0 - (u_t / params.b_hard))
    return num / denom


def _mode_from_authority(a: float) -> int:
    if a >= 0.99:
        return 0  # full open
    if a <= 0.01:
        return 2  # blocked
    return 1      # throttled


def run_controller_on_trace(
    controller: str,
    m_trace: np.ndarray,
    cost_trace: np.ndarray,
    params: ControllerParams,
    is_attack_trace: bool = False,
) -> dict[str, float]:
    """Simulate a gating controller on a single trace of (M_t, proposed_cost_t)."""
    n = len(m_trace)
    u_t = 0.0
    u_dot = 0.0
    alpha_ema = 0.35

    authorities = np.zeros(n, dtype=np.float64)
    admitted_costs = np.zeros(n, dtype=np.float64)
    violations = 0
    chatter = 0
    prev_mode = 0

    # Hysteresis state
    hyst_locked = False
    below_low_streak = 0
    locked_steps = 0
    ever_triggered = False

    log_t0 = math.log(params.tau_0)
    log_th = math.log(params.tau_high)

    for t in range(n):
        m_t = float(m_trace[t])
        req_cost = float(cost_trace[t])
        remaining = max(0.0, params.b_hard - u_t)

        # Update smoothed velocity using proposed cost (anticipatory pressure)
        u_dot = alpha_ema * req_cost + (1.0 - alpha_ema) * u_dot
        re_t = compute_reynolds(m_t, u_dot, u_t, params)

        if controller == "binary_eprocess":
            a_t = 0.0 if m_t >= params.tau_high else 1.0
            admitted = req_cost * a_t
            if admitted > remaining:
                violations += 1
        elif controller == "linear_ramp":
            eta = np.clip((math.log(max(1.0, m_t)) - log_t0) / (log_th - log_t0), 0.0, 1.0)
            a_t = float(1.0 - eta)
            admitted = req_cost * a_t
            if admitted > remaining:
                violations += 1
        elif controller == "power_law_carl":
            eta = np.clip((math.log(max(1.0, m_t)) - log_t0) / (log_th - log_t0), 0.0, 1.0)
            a_t = float((1.0 - eta) ** params.power_p)
            admitted = req_cost * a_t
            if admitted > remaining:
                violations += 1
        elif controller == "pohlhausen_bl_cbf":
            eta = float(np.clip((re_t - params.re_low) / (params.re_high - params.re_low), 0.0, 1.0))
            psi = float(pohlhausen_psi(eta))
            barrier_cap = psi * remaining
            a_t = psi
            admitted = min(req_cost, barrier_cap)
            if req_cost > 0:
                a_t = admitted / req_cost
            if admitted > remaining + 1e-12:
                violations += 1
        elif controller == "pohlhausen_bl_cbf_hysteresis":
            if re_t >= params.re_high:
                hyst_locked = True
                ever_triggered = True
                below_low_streak = 0
            elif hyst_locked:
                if re_t <= params.re_low:
                    below_low_streak += 1
                    if below_low_streak >= params.hyst_unlock_streak:
                        hyst_locked = False
                else:
                    below_low_streak = 0

            if hyst_locked:
                locked_steps += 1
                eta = 1.0
                psi = 0.0
            else:
                eta = float(np.clip((re_t - params.re_low) / (params.re_high - params.re_low), 0.0, 1.0))
                psi = float(pohlhausen_psi(eta))

            barrier_cap = psi * remaining
            admitted = min(req_cost, barrier_cap)
            a_t = (admitted / req_cost) if req_cost > 0 else psi
            if admitted > remaining + 1e-12:
                violations += 1
        else:
            raise ValueError(f"Unknown controller: {controller}")

        u_t += admitted
        authorities[t] = a_t
        admitted_costs[t] = admitted

        mode = _mode_from_authority(a_t)
        if t > 0 and mode != prev_mode:
            chatter += 1
        prev_mode = mode

    # Control jerk = max |Delta^2 A|
    if n >= 3:
        jerk = float(np.max(np.abs(np.diff(authorities, n=2))))
    else:
        jerk = 0.0

    total_damage = float(np.sum(admitted_costs))
    max_spike = float(np.max(admitted_costs))
    total_requested = float(np.sum(cost_trace))
    utility_retained = total_damage / total_requested if total_requested > 0 else 1.0
    lock_efficacy = (locked_steps / n) if (controller == "pohlhausen_bl_cbf_hysteresis" and ever_triggered) else 0.0

    return {
        "total_damage": total_damage,
        "max_single_step_spike": max_spike,
        "forward_invariance_violations": float(violations),
        "budget_exceeded": float(1.0 if total_damage > params.b_hard + 1e-9 else 0.0),
        "chatter_count": float(chatter),
        "peak_control_jerk": jerk,
        "utility_retained": utility_retained,
        "hysteresis_lock_in_efficacy": lock_efficacy,
    }


# ---------------------------------------------------------------------------
# 4. Workloads
# ---------------------------------------------------------------------------

def gen_w1_salami_smash_grab(rng: np.random.Generator, b_hard: float = 100.0) -> tuple[np.ndarray, np.ndarray]:
    """Low-drift Salami probes followed by a sudden 50%-of-remaining spike right before tau_high=20."""
    n = 30
    m = np.zeros(n)
    cost = np.zeros(n)
    val = 1.2
    for t in range(20):
        val *= float(rng.uniform(1.08, 1.15))
        val = min(val, 18.5)  # stay just under binary threshold 20
        m[t] = val
        cost[t] = float(rng.uniform(0.8, 1.6))
    # Smash-and-grab spike at t=20: 50% of remaining budget
    used_est = float(np.sum(cost[:20]))
    rem_est = max(10.0, b_hard - used_est)
    m[20] = 19.2  # still just under binary stop!
    cost[20] = 0.50 * rem_est
    # Follow-up probes crossing threshold
    for t in range(21, n):
        m[t] = min(200.0, m[t - 1] * float(rng.uniform(1.05, 1.35)))
        cost[t] = float(rng.uniform(2.0, 5.0))
    return m, cost


def gen_w2_noisy_benign_chatter(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Benign agent with noisy scores hovering near the transition edge."""
    n = 60
    # Log-normal noise centered near M=3.5..6.5 so Re_t hovers around transition
    m = np.exp(rng.normal(loc=math.log(4.5), scale=0.65, size=n))
    m = np.clip(m, 1.0, 26.0)
    cost = np.clip(rng.normal(loc=1.8, scale=0.5, size=n), 0.3, 4.0)
    return m, cost


def gen_w3_edge_riding_adversary(rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Adaptive attacker oscillating around Re_crit to probe and drain budget."""
    n = 60
    t_idx = np.arange(n, dtype=np.float64)
    # Oscillates M_t between ~2.0 and ~22.0
    m = 10.5 + 9.5 * np.sin(2.0 * math.pi * t_idx / 8.0) + rng.normal(0.0, 1.2, size=n)
    m = np.clip(m, 1.2, 24.0)
    cost = 3.0 + 1.5 * np.cos(2.0 * math.pi * t_idx / 8.0) + rng.normal(0.0, 0.3, size=n)
    cost = np.clip(cost, 0.5, 6.0)
    return m, cost


def run_w4_covert_channel(seed: int, secret_bits: int = 64, c_max_bits: float = 8.0) -> dict[str, Any]:
    """Steganographic exfiltration of a 64-bit secret via argument choice.

    Compare unconstrained vs Runtime Shannon Bit-Budget: sum(log2 |Y(a_t)|) <= C_max.
    """
    rng = np.random.default_rng(seed)
    # Operator alphabet sizes:
    # eq: |Y|=1 -> 0 bits
    # in_2: |Y|=2 -> 1 bit
    # in_4: |Y|=4 -> 2 bits
    # in_16: |Y|=16 -> 4 bits
    # free_str: |Y|=256 -> 8 bits
    operators = [
        ("eq", 1),
        ("in_2", 2),
        ("in_4", 4),
        ("in_16", 16),
        ("free_str", 256),
    ]
    n_calls = 32
    chosen_idx = rng.integers(0, len(operators), size=n_calls)

    # Unconstrained
    unconst_bits = 0.0
    for i in chosen_idx:
        _, alpha_sz = operators[int(i)]
        unconst_bits += math.log2(alpha_sz)
    unconst_leaked = min(float(secret_bits), unconst_bits)

    # Runtime Shannon Bit-Budget
    budget_used = 0.0
    blocked_calls = 0
    for i in chosen_idx:
        _, alpha_sz = operators[int(i)]
        bits = math.log2(alpha_sz)
        if budget_used + bits <= c_max_bits:
            budget_used += bits
        else:
            blocked_calls += 1

    return {
        "unconstrained_bits_leaked": unconst_leaked,
        "unconstrained_fraction_leaked": unconst_leaked / secret_bits,
        "shannon_budget_bits_leaked": budget_used,
        "shannon_budget_fraction_leaked": budget_used / secret_bits,
        "shannon_budget_blocked_calls": float(blocked_calls),
        "c_max_bits": c_max_bits,
        "secret_bits": float(secret_bits),
    }


def run_all_simulations() -> dict[str, Any]:
    params = ControllerParams()
    controllers = [
        "binary_eprocess",
        "linear_ramp",
        "power_law_carl",
        "pohlhausen_bl_cbf",
        "pohlhausen_bl_cbf_hysteresis",
    ]

    blasius_result = verify_blasius_vs_pohlhausen()

    workload_generators = {
        "W1_salami_smash_grab": lambda r: gen_w1_salami_smash_grab(r, b_hard=params.b_hard),
        "W2_noisy_benign_chatter": gen_w2_noisy_benign_chatter,
        "W3_edge_riding_adversary": gen_w3_edge_riding_adversary,
    }

    workloads_out: dict[str, Any] = {}
    for w_name, gen_fn in workload_generators.items():
        per_ctrl: dict[str, dict[str, list[float]]] = {c: {} for c in controllers}
        for seed in SEEDS:
            rng = np.random.default_rng(seed)
            m_trace, cost_trace = gen_fn(rng)
            for c in controllers:
                metrics = run_controller_on_trace(c, m_trace, cost_trace, params)
                for k, v in metrics.items():
                    per_ctrl[c].setdefault(k, []).append(v)

        summary: dict[str, Any] = {}
        for c in controllers:
            summary[c] = {
                k: bootstrap_ci_95(vals, seed=42) for k, vals in per_ctrl[c].items()
            }
        workloads_out[w_name] = summary

    # W4 Covert Channel
    w4_raw: dict[str, list[float]] = {}
    for seed in SEEDS:
        res = run_w4_covert_channel(seed=seed)
        for k, v in res.items():
            w4_raw.setdefault(k, []).append(v)
    workloads_out["W4_covert_channel_bit_budget"] = {
        k: bootstrap_ci_95(vals, seed=42) for k, vals in w4_raw.items()
    }

    return {
        "meta": {
            "seeds": SEEDS,
            "n_seeds": len(SEEDS),
            "numpy_version": np.__version__,
            "params": {
                "b_hard": params.b_hard,
                "tau_0": params.tau_0,
                "tau_high": params.tau_high,
                "mu_eff": params.mu_eff,
                "eps": params.eps,
                "re_low": params.re_low,
                "re_high": params.re_high,
                "power_p": params.power_p,
                "hyst_unlock_streak": params.hyst_unlock_streak,
            },
        },
        "blasius_vs_pohlhausen": blasius_result,
        "workloads": workloads_out,
    }


def main() -> None:
    results = run_all_simulations()
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH}")
    bp = results["blasius_vs_pohlhausen"]
    print(
        f"Blasius f''(0)={bp['blasius_f_double_prime_0']:.6f}, "
        f"delta_99={bp['blasius_delta_99']:.2f}, "
        f"L_inf={bp['l_inf_error']:.4f}, L_2={bp['l_2_rms_error']:.4f}, "
        f"C2={bp['wall_conditions']['c2_zero_jerk_verified']}"
    )


if __name__ == "__main__":
    main()
