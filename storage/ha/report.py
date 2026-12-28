"""Render a saved CI result as a Markdown table, also usable offline."""

import json
import sys
from pathlib import Path


def render(data):
    lines = [
        (
            f"Ведущий PostgreSQL сменился с `{data['primary_before']}` на "
            f"`{data['primary_after']}`."
        ),
        "",
        "| Этап | Попытки | Подтверждения | Ошибки | Продаж/с | p95, мс | Пауза, с |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    total = 0
    for key, label in [
        ("baseline", "Оба API"),
        ("api_loss", "Остановка API 1"),
        ("primary_loss", "Остановка ведущего БД"),
        ("recovered", "После возврата узлов"),
    ]:
        phase = data[key]
        errors = sum(phase["errors"].values())
        if phase["attempts"] != phase["confirmed"] + errors:
            raise ValueError(f"Inconsistent counters for {key}")
        total += phase["confirmed"]
        lines.append(
            f"| {label} | {phase['attempts']} | {phase['confirmed']} | {errors} | "
            f"{phase['confirmed_per_s']} | {phase['p95_ms']} | {phase.get('gap_s', '—')} |"
        )
    if (
        total != data["acknowledged"]
        or total + data["uncertain_commits"] != data["committed"]
    ):
        raise ValueError("Receipt count mismatch")
    lines.extend(
        [
            "",
            (
                f"Подтверждено **{total}** продаж. Из них потеряно **{data['missing']}**. "
                f"Ещё **{data['uncertain_commits']}** операций записаны без ответа клиенту. "
                f"Остаток после проверки — **{data['stock']}** единиц."
            ),
            "",
            "p95 учитывает успешные запросы. Пауза включает остановку контейнера и ожидание следующего успешного запроса.",
        ]
    )
    return "\n".join(lines)


if __name__ == "__main__":
    print(render(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))))
