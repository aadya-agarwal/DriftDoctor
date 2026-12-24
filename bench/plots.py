"""Pure-SVG publication-clean charts for Phase 5 (zero extra plotting dependencies)."""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any


def _svg_header(width: int, height: int, title: str) -> list[str]:
    return [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="Inter, Segoe UI, Arial, sans-serif">',
        f'<rect width="{width}" height="{height}" fill="#ffffff" rx="8"/>',
        f'<text x="{width // 2}" y="28" text-anchor="middle" font-size="16" '
        f'font-weight="700" fill="#111827">{html.escape(title)}</text>',
    ]


def plot_bar_chart(
    out_path: Path,
    *,
    title: str,
    labels: list[str],
    series: list[tuple[str, list[float], str]],
    y_max: float | None = None,
    y_label: str = "%",
    width: int = 860,
    height: int = 380,
) -> Path:
    """Render a clean grouped SVG bar chart."""
    pad_l, pad_r, pad_t, pad_b = 70, 30, 62, 86
    cw = width - pad_l - pad_r
    ch = height - pad_t - pad_b
    max_val = y_max if y_max is not None else max([1.0, *(v for _, vs, _ in series for v in vs)])
    max_val = max(max_val, 1e-6)

    lines = _svg_header(width, height, title)
    # Horizontal gridlines
    for step in range(5):
        frac = step / 4.0
        yv = max_val * frac
        y = pad_t + ch * (1.0 - frac)
        lines.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" '
            'stroke="#e5e7eb" stroke-width="1"/>'
        )
        lines.append(
            f'<text x="{pad_l - 8}" y="{y + 4:.1f}" text-anchor="end" '
            f'font-size="11" fill="#6b7280">{yv:.0f}{html.escape(y_label)}</text>'
        )

    n_groups = max(1, len(labels))
    n_ser = max(1, len(series))
    group_w = cw / n_groups
    bar_w = min(38.0, (group_w * 0.72) / n_ser)
    total_bars_w = bar_w * n_ser

    for gi, lbl in enumerate(labels):
        gx = pad_l + gi * group_w + (group_w - total_bars_w) / 2.0
        for si, (_sname, vals, color) in enumerate(series):
            val = float(vals[gi]) if gi < len(vals) else 0.0
            bh = max(0.0, min(ch, (val / max_val) * ch))
            bx = gx + si * bar_w
            by = pad_t + ch - bh
            lines.append(
                f'<rect x="{bx:.1f}" y="{by:.1f}" width="{bar_w - 2:.1f}" '
                f'height="{bh:.1f}" fill="{color}" rx="2"/>'
            )
            lines.append(
                f'<text x="{bx + (bar_w - 2) / 2:.1f}" y="{by - 4:.1f}" '
                f'text-anchor="middle" font-size="9" fill="#374151">{val:.1f}</text>'
            )
        cx = pad_l + (gi + 0.5) * group_w
        lines.append(
            f'<text x="{cx:.1f}" y="{pad_t + ch + 20}" text-anchor="middle" '
            f'font-size="11" fill="#374151">{html.escape(lbl)}</text>'
        )

    # Legend
    lx = pad_l
    for sname, _vals, color in series:
        lines.append(
            f'<rect x="{lx}" y="{height - 28}" width="12" height="12" fill="{color}" rx="2"/>'
        )
        lines.append(
            f'<text x="{lx + 16}" y="{height - 18}" font-size="11" fill="#374151">'
            f"{html.escape(sname)}</text>"
        )
        lx += max(120, len(sname) * 7 + 36)

    lines.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def plot_reliability_diagram(
    out_path: Path,
    *,
    title: str,
    bins_raw: list[dict[str, float]],
    bins_cal: list[dict[str, float]],
    ece_raw: float,
    ece_cal: float,
    size: int = 440,
) -> Path:
    """Render SVG calibration reliability diagram (raw vs isotonic-calibrated)."""
    pad = 56
    cs = size - 2 * pad
    lines = _svg_header(size, size, title)
    # Axes + diagonal perfect-calibration line
    lines.append(
        f'<rect x="{pad}" y="{pad}" width="{cs}" height="{cs}" fill="#f9fafb" stroke="#d1d5db"/>'
    )
    lines.append(
        f'<line x1="{pad}" y1="{pad + cs}" x2="{pad + cs}" y2="{pad}" '
        'stroke="#9ca3af" stroke-dasharray="4 4" stroke-width="1.5"/>'
    )
    for step in range(5):
        f = step / 4.0
        px = pad + f * cs
        py = pad + cs * (1.0 - f)
        lines.append(
            f'<text x="{px:.1f}" y="{pad + cs + 18}" text-anchor="middle" '
            f'font-size="10" fill="#6b7280">{f:.2f}</text>'
        )
        lines.append(
            f'<text x="{pad - 8}" y="{py + 4:.1f}" text-anchor="end" '
            f'font-size="10" fill="#6b7280">{f:.2f}</text>'
        )

    def _polyline(bins: list[dict[str, float]], color: str) -> None:
        pts = []
        for b in bins:
            if b.get("n", 0) <= 0:
                continue
            x = pad + float(b["conf"]) * cs
            y = pad + cs * (1.0 - float(b["acc"]))
            pts.append(f"{x:.1f},{y:.1f}")
            lines.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{color}"/>')
        if len(pts) >= 2:
            lines.append(
                f'<polyline points="{" ".join(pts)}" fill="none" '
                f'stroke="{color}" stroke-width="2"/>'
            )

    _polyline(bins_raw, "#ef4444")
    _polyline(bins_cal, "#2563eb")
    lines.append(
        f'<text x="{pad + 10}" y="{pad + 20}" font-size="11" fill="#ef4444">'
        f"Raw (ECE={ece_raw:.3f})</text>"
    )
    lines.append(
        f'<text x="{pad + 10}" y="{pad + 36}" font-size="11" fill="#2563eb">'
        f"Isotonic (ECE={ece_cal:.3f})</text>"
    )
    lines.append(
        f'<text x="{size // 2}" y="{size - 10}" text-anchor="middle" font-size="11" fill="#374151">'
        "Predicted Confidence</text>"
    )
    lines.append("</svg>")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path


def plot_window_sweep(
    out_path: Path,
    rows: list[dict[str, Any]],
) -> Path:
    """Render SVG window-size tradeoff chart (R9)."""
    labels = [str(r["window_records"]) for r in rows]
    return plot_bar_chart(
        out_path,
        title="R9 Window-Size Sweep (Dev Scenarios)",
        labels=labels,
        series=[
            ("Family+Theta %", [r["param_acc"] * 100.0 for r in rows], "#2563eb"),
            ("Leaked %", [r["leaked_rate"] * 100.0 for r in rows], "#ef4444"),
            ("False-Hold %", [r["false_hold_rate"] * 100.0 for r in rows], "#f59e0b"),
        ],
        y_max=100.0,
        y_label="%",
    )
