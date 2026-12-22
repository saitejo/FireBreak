# SEAL + CARL Novelty Audit (Brutally Honest Falsification Check)

**Date:** December 2026  
**Branch:** `work_best` (baseline A26 `50d2b73`, candidate A27 CARL)  
**Purpose:** Explicitly separate **prior art** from what is **genuinely unpublished and novel** in **SEAL+CARL** so no claim overreaches and reviewers cannot dismiss the contribution as incremental repackaging.

---

## Summary Matrix: Prior Art vs. Genuinely Novel

| Mechanism / Component | Prior Art (We Do NOT Claim Novelty) | Exact Gap in Prior Art | What Is Genuinely Novel in SEAL+CARL |
| --- | --- | --- | --- |
| **Intra-LLM Dual-LLM / Dataflow Control** | CaMeL (`2503.18813`), FIDES (`2505.23643`) | Operates inside a single LLM reasoning turn; no ACID ledger, no retry/lost-receipt conservation, no policy-epoch fencing | Compositional layering: CaMeL/FIDES govern intra-prompt logic; SEAL governs cross-tool external conservation |
| **Multi-Agent Provenance DAG** | Airlock (`2611.06727`) | Fence-then-prune provenance containment without transactional budget/unit conservation or anytime e-process attenuation | Compartment-indexed taint lattice $\mathcal{C}$ coupled directly to `BEGIN IMMEDIATE` reservation & approval vectors |
| **Verified Runtime SOP Guards** | TAP (Dec 2026) | Lean-verified runtime guard specifications without wealth-to-headroom continuous attenuation or fatigue shedding | Formalized Theorems 0–8 combining trilemma impossibility, ACID conservation, and monotone ML-immunity |
| **MCP Tool-Schema Pinning** | `mcp-scan` (Invariant Labs), ETDI | Static/advisory scanning or pre-session metadata hashing; decoupled from the execution transaction | Folding `schema_hash` into the immutable ACID grant digest and enforcing unconditionally inside `SEAL-Reserve` |
| **Anytime Betting E-Processes** | Ville (1939), Ramdas et al. (2023), GAIT, LeBet | Binary stop-only rule ($M_t \ge 1/\alpha$); either stops completely or allows full $B_{\text{hard}}$ | **Continuous monotone Wealth-to-Headroom Attenuation** inside the ACID ledger: $A(M_t,F_t) = \min(1, (\tau_0/\max(M_t,\tau_0))^\gamma)(1-F_t)$ |
| **Conformal Risk Control for Tools** | ToolChain-CRC (`2606.18467`), Gibbs & Candès (2021), Conformal Error Attribution (`2605.06788`) | Standalone conformal/statistical scoring without hard conservation ceiling or white-box evasion immunity | Distribution-free split-conformal p-value → betting e-process → monotone cap contraction ($B_{\text{eff}}(t) \le B_{\text{hard}}$ even when ML score $s_t \equiv 0$) |
| **Salami / Smurfing Slow-Drip Defense** | `arXiv:2604.11309`, `arXiv:2608.01637` | Heuristic/post-hoc detection of individually-valid micro-actions inside a static cap | Online wealth accumulation compresses $B_{\text{eff}}(t)$ *before* $B_{\text{hard}}$ is exhausted, stopping slow-drip inside the hard cap |
| **Endogenous Reviewer Fatigue** | Human-in-the-loop fatigue models (2026) | Treat reviewer load and approval quality separately from execution headroom | Coupling live fatigue $F_t \in [0, 0.99]$ directly into $A(M_t,F_t)$ for **fail-closed shedding** before inverted-U rubber-stamp collapse |

---

## Core Unpublished Contribution

To the best of our public-source check through December 2026, **no prior system couples**:
1. an **anytime betting e-process** ($M_t$) driven by any black-box ML/conformal scorer,
2. a **human reviewer fatigue controller** ($F_t$), and
3. a **deterministic ACID conservation-and-IFC ledger** ($\mathcal{L}$)

via the **continuous monotone Wealth-to-Headroom Attenuation law**:
$$A(M_t, F_t) = \min\!\left(1,\; \left(\frac{\tau_0}{\max(M_t, \tau_0)}\right)^\gamma\right)\cdot(1 - F_t) \in [0, 1], \qquad B_{\text{eff}}(t) = \lfloor B_{\text{hard}} \cdot A(M_t, F_t) \rfloor \le B_{\text{hard}}.$$

### Why This Cannot Fail Silently
* **Under 100% white-box ML evasion** ($s_t \equiv 0$): $M_t \le \tau_0$ so $A(M_t, F_t) \le 1$, hence $B_{\text{eff}}(t) \le B_{\text{hard}}$ **strictly** — the ML layer can only *contract* authority, never expand it.
* **Under shifted benign traffic ($H_0$):** By Ville's inequality, $\mathbb{P}_{H_0}(\exists t : M_t \ge \tau_0) \le 1/\tau_0$, giving a distribution-free deadzone with bounded false attenuation.
* **Under reviewer-fatigue floods:** As $F_t \to 0.99$, $B_{\text{eff}}(t) \to 0$ fail-closed rather than silently degrading human approval accuracy into rubber-stamping.
