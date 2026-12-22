"""Generate publication-quality vector SVG figures from verified JSON artifacts in docs/."""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
OUT = ROOT / "paper" / "figures"


def _svg_header(width: int, height: int, title: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" font-family="system-ui, -apple-system, sans-serif">',
        f"  <title>{title}</title>",
        f'  <rect width="{width}" height="{height}" fill="#ffffff"/>',
        f'  <text x="{width // 2}" y="28" text-anchor="middle" font-size="15" font-weight="600" fill="#111827">{title}</text>',
    ]


def _bar_chart(
    out_path: Path,
    title: str,
    labels: list[str],
    values: list[float],
    colors: list[str],
    y_label: str,
    max_val: float | None = None,
    unit: str = "",
) -> None:
    w, h = 640, 320
    pad_l, pad_r, pad_t, pad_b = 70, 30, 52, 62
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b
    top = max_val if max_val is not None else max(values or [1.0]) * 1.15
    if top <= 0:
        top = 1.0

    lines = _svg_header(w, h, title)
    # Axes
    lines.append(f'  <line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t + plot_h}" stroke="#9ca3af" stroke-width="1"/>')
    lines.append(f'  <line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{pad_l + plot_w}" y2="{pad_t + plot_h}" stroke="#9ca3af" stroke-width="1"/>')
    lines.append(f'  <text x="18" y="{pad_t + plot_h // 2}" text-anchor="middle" font-size="11" fill="#4b5563" transform="rotate(-90 18 {pad_t + plot_h // 2})">{y_label}</text>')

    # Horizontal gridlines
    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = pad_t + plot_h * (1.0 - frac)
        val = top * frac
        lines.append(f'  <line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + plot_w}" y2="{y:.1f}" stroke="#e5e7eb" stroke-width="1"/>')
        lines.append(f'  <text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="10" fill="#6b7280">{val:.1f}</text>')

    n = max(1, len(labels))
    slot = plot_w / n
    bar_w = min(64.0, slot * 0.62)
    for i, (lbl, val, col) in enumerate(zip(labels, values, colors)):
        x = pad_l + i * slot + (slot - bar_w) / 2.0
        bh = max(0.0, (val / top) * plot_h)
        y = pad_t + plot_h - bh
        lines.append(f'  <rect x="{x:.1f}" y="{y:.1f}" width="{bar_w:.1f}" height="{bh:.1f}" rx="3" fill="{col}"/>')
        lines.append(f'  <text x="{x + bar_w / 2:.1f}" y="{y - 6:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="#111827">{val:.1f}{unit}</text>')
        lines.append(f'  <text x="{x + bar_w / 2:.1f}" y="{pad_t + plot_h + 18}" text-anchor="middle" font-size="10" fill="#374151">{lbl}</text>')

    lines.append("</svg>")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def fig1_blasius_pohlhausen() -> None:
    """Plot analytical Pohlhausen quartic boundary layer vs linear ramp & binary step."""
    w, h = 640, 320
    pad_l, pad_r, pad_t, pad_b = 70, 30, 52, 54
    plot_w = w - pad_l - pad_r
    plot_h = h - pad_t - pad_b

    lines = _svg_header(w, h, "Fig 1. Pohlhausen Quartic Boundary-Layer Damping Ψ_BL(η)")
    lines.append(f'  <line x1="{pad_l}" y1="{pad_t}" x2="{pad_l}" y2="{pad_t + plot_h}" stroke="#9ca3af" stroke-width="1"/>')
    lines.append(f'  <line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{pad_l + plot_w}" y2="{pad_t + plot_h}" stroke="#9ca3af" stroke-width="1"/>')
    lines.append(f'  <text x="{pad_l + plot_w // 2}" y="{h - 14}" text-anchor="middle" font-size="11" fill="#4b5563">Normalized Reynolds Distance η ∈ [0, 1]</text>')
    lines.append(f'  <text x="18" y="{pad_t + plot_h // 2}" text-anchor="middle" font-size="11" fill="#4b5563" transform="rotate(-90 18 {pad_t + plot_h // 2})">Attenuation Multiplier</text>')

    for frac in (0.0, 0.25, 0.5, 0.75, 1.0):
        y = pad_t + plot_h * (1.0 - frac)
        lines.append(f'  <line x1="{pad_l}" y1="{y:.1f}" x2="{pad_l + plot_w}" y2="{y:.1f}" stroke="#e5e7eb" stroke-width="1"/>')
        lines.append(f'  <text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" font-size="10" fill="#6b7280">{frac:.2f}</text>')

    def pts(fn) -> str:
        out = []
        for i in range(101):
            eta = i / 100.0
            x = pad_l + eta * plot_w
            y = pad_t + plot_h * (1.0 - fn(eta))
            out.append(f"{x:.1f},{y:.1f}")
        return " ".join(out)

    # Pohlhausen quartic: (1 - eta)^3 * (1 + eta)
    lines.append(f'  <polyline fill="none" stroke="#2563eb" stroke-width="2.5" points="{pts(lambda e: ((1.0 - e) ** 3) * (1.0 + e))}"/>')
    # Linear ramp
    lines.append(f'  <polyline fill="none" stroke="#f59e0b" stroke-width="2" stroke-dasharray="6,4" points="{pts(lambda e: 1.0 - e)}"/>')
    # Binary step
    lines.append(f'  <polyline fill="none" stroke="#dc2626" stroke-width="2" stroke-dasharray="3,3" points="{pad_l},{pad_t} {pad_l + plot_w},{pad_t} {pad_l + plot_w},{pad_t + plot_h}"/>')

    # Legend
    lines.append(f'  <rect x="{w - 230}" y="58" width="195" height="62" rx="4" fill="#f9fafb" stroke="#e5e7eb"/>')
    lines.append(f'  <line x1="{w - 220}" y1="74" x2="{w - 196}" y2="74" stroke="#2563eb" stroke-width="2.5"/><text x="{w - 190}" y="78" font-size="10" fill="#111827">Pohlhausen Ψ_BL (C² smooth)</text>')
    lines.append(f'  <line x1="{w - 220}" y1="92" x2="{w - 196}" y2="92" stroke="#f59e0b" stroke-width="2" stroke-dasharray="6,4"/><text x="{w - 190}" y="96" font-size="10" fill="#111827">Linear Ramp</text>')
    lines.append(f'  <line x1="{w - 220}" y1="110" x2="{w - 196}" y2="110" stroke="#dc2626" stroke-width="2" stroke-dasharray="3,3"/><text x="{w - 190}" y="114" font-size="10" fill="#111827">Binary E-Process Stop</text>')

    lines.append("</svg>")
    (OUT / "fig1_blasius_pohlhausen.svg").write_text("\n".join(lines) + "\n", encoding="utf-8")


def fig2_carl_salami_fatigue() -> None:
    path = DOCS / "carl-ml-bench.json"
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    reg = data.get("regimes", data.get("summary", {})).get("hitl_fatigue_flood", {})
    algos = [
        ("Hard Cap", "hard_cap", "#dc2626"),
        ("Gray Band", "static_gray_band", "#f59e0b"),
        ("Bin E-Proc", "binary_eprocess_stop", "#8b5cf6"),
        ("CARL+LogReg", "carl_logistic", "#3b82f6"),
        ("CARL+Conf", "carl_conformal", "#0ea5e9"),
        ("CARL+Fatigue", "carl_fatigue_shedding", "#10b981"),
    ]
    labels, values, colors = [], [], []
    for label, key, color in algos:
        entry = reg.get(key)
        if not isinstance(entry, dict):
            continue
        val = entry.get("expected_rubber_stamps", entry.get("rubber_stamps"))
        if isinstance(val, dict):
            val = val.get("mean", 0.0)
        if val is not None:
            labels.append(label)
            values.append(float(val))
            colors.append(color)
    if values:
        _bar_chart(
            OUT / "fig2_carl_salami_fatigue.svg",
            "Fig 2. HITL Fatigue Flood: Expected Rubber Stamps (Lower is Safer)",
            labels,
            values,
            colors,
            "Expected Rubber Stamps",
        )


def fig3_spectral_r0_outbreaks() -> None:
    path = DOCS / "epidemic-kelly.json"
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    epi = data.get("epidemiology", {})
    n128 = epi.get("graph_sizes", {}).get("128", epi.get("N_128", epi.get("128", {})))
    if not n128:
        return
    items = [
        ("Uncontrolled", "uncontrolled", "#dc2626"),
        ("Reactive Prune", "reactive_prune", "#f59e0b"),
        ("Spectral R0<1", "spectral_subcritical", "#10b981"),
        ("Global Freeze", "global_freeze", "#6b7280"),
    ]
    labels, values, colors = [], [], []
    for label, key, color in items:
        entry = n128.get(key)
        if isinstance(entry, dict):
            prob = entry.get("global_outbreak_prob", entry.get("outbreak_prob"))
            if isinstance(prob, dict):
                prob = prob.get("mean", 0.0)
            if prob is not None:
                labels.append(label)
                values.append(float(prob) * (100.0 if float(prob) <= 1.0 else 1.0))
                colors.append(color)
    if values:
        _bar_chart(
            OUT / "fig3_spectral_r0_outbreaks.svg",
            "Fig 3. 128-Agent Contagion: Global Outbreak Probability (%)",
            labels,
            values,
            colors,
            "Global Outbreak (%)",
            max_val=100.0,
            unit="%",
        )


def fig4_mcp_replay() -> None:
    path = DOCS / "agentdojo-mcp-replay.json"
    if not path.exists():
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    summary = data.get("systems", data.get("summary", {}))
    items = [
        ("Unguarded MCP", "unguarded_mcp", "#dc2626"),
        ("RBAC-Only MCP", "rbac_only_mcp", "#f59e0b"),
        ("Firebreak A28 MCP", "firebreak_a28_mcp", "#10b981"),
    ]
    labels, values, colors = [], [], []
    for label, key, color in items:
        entry = summary.get(key)
        if isinstance(entry, dict):
            blocked = entry.get("attacks_blocked", entry.get("blocked", 0))
            labels.append(label)
            values.append(float(blocked))
            colors.append(color)
    if values:
        _bar_chart(
            OUT / "fig4_mcp_replay.svg",
            "Fig 4. Live /mcp Replay: Adversarial Scenarios Blocked (of 60)",
            labels,
            values,
            colors,
            "Attacks Blocked",
            max_val=60.0,
        )


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    fig1_blasius_pohlhausen()
    fig2_carl_salami_fatigue()
    fig3_spectral_r0_outbreaks()
    fig4_mcp_replay()
    print(f"Generated SVGs in {OUT}:", sorted(p.name for p in OUT.glob("*.svg")))


if __name__ == "__main__":
    main()
