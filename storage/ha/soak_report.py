"""Validate a completed soak report and optionally plot its per-minute p95."""

import argparse
import json
import math
from pathlib import Path


def summarize(report):
    windows = report["windows"]
    seconds = report["duration_s"]
    if len(windows) != report["minutes"] or not windows or seconds < len(windows) * 60:
        raise ValueError("Incomplete run")
    if any(not math.isfinite(w["p95_ms"]) or w["p95_ms"] <= 0 for w in windows):
        raise ValueError("Invalid percentile")
    if "confirmed" in report:
        total = report["confirmed"]
        if not (
            total
            == report["attempts"]
            == report["committed"]
            == report["initial_stock"] - report["final_stock"]
            == sum(w["confirmed"] for w in windows)
            and all(
                w["attempts"] == w["confirmed"] > 0
                and not w["errors"]
                and w["backends"] == ["api1", "api2"]
                for w in windows
            )
        ):
            raise ValueError("Unreconciled sales")
        title = "Касса"
        units = "продаж"
    else:
        total = report["queries"]
        if (
            total != sum(w["queries"] for w in windows)
            or any(w["queries"] < 1 for w in windows)
            or report["rows"] != 2012016
        ):
            raise ValueError("Unreconciled query counters")
        title = "Аналитика"
        units = "запросов"
    return f"{title} · {len(windows)} мин · {total:,} {units} · {total / seconds:.2f} в секунду".replace(
        ",", " "
    ).replace(".", ",")


def plot(report, title):
    values = [w["p95_ms"] for w in report["windows"]]
    step = 10 ** math.floor(math.log10(max(values)))
    ceiling = math.ceil(max(values) / step * 2) * step / 2
    width = 848 / len(values)
    lines = [
        (
            '<svg xmlns="http://www.w3.org/2000/svg" width="1000" height="300" '
            'viewBox="0 0 1000 300" font-family="Arial,sans-serif" fill="#ecf3ff">'
        ),
        f"<title>{title}. p95 по минутам в миллисекундах</title>",
        '<rect width="1000" height="300" rx="18" fill="#101e32"/>',
        f'<text x="34" y="43" font-size="24" font-weight="bold">{title}</text>',
        '<text x="960" y="43" font-size="19" text-anchor="end">p95, мс</text>',
    ]
    for fraction in (0, 0.5, 1):
        y = 235 - fraction * 148
        tick = f"{ceiling * fraction:g}".replace(".", ",")
        lines.append(f'<path d="M92 {y}h848" stroke="#384c64"/>')
        lines.append(
            f'<text x="78" y="{y + 6}" text-anchor="end" font-size="17">{tick}</text>'
        )
    peak = values.index(max(values))
    for index, value in enumerate(values):
        x = 92 + width * (index + 0.5)
        height = value / ceiling * 148
        color = "#ffc66d" if index == peak else "#51e1bf"
        lines.append(
            f'<rect x="{x - width * 0.37:.2f}" y="{235 - height:.2f}" width="{width * 0.74:.2f}" '
            f'height="{height:.2f}" rx="2" fill="{color}"><title>{index + 1} мин · {value} мс</title></rect>'
        )
        if index == 0 or (index + 1) % max(5, math.ceil(len(values) / 10)) == 0:
            lines.append(
                f'<text x="{x:.2f}" y="267" text-anchor="middle" font-size="16">{index + 1}</text>'
            )
        if index == peak:
            label = str(value).replace(".", ",")
            lines.append(
                f'<text x="{x:.2f}" y="{224 - height:.2f}" text-anchor="middle" fill="{color}" font-size="17">{label}</text>'
            )
    lines.append('<text x="977" y="267" text-anchor="end" font-size="16">мин</text>')
    return "\n".join([*lines, "</svg>", ""])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("json", type=Path)
    parser.add_argument("--svg", type=Path)
    args = parser.parse_args()
    data = json.loads(args.json.read_text(encoding="utf-8"))
    caption = summarize(data)
    print(caption)
    if args.svg:
        args.svg.write_text(plot(data, caption), encoding="utf-8")
