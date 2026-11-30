#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""
Дописывает короткое статус-сообщение в progress.json по бизнес-требованию 1С.

Файл живёт по пути <base>/clarification/progress.json, формат — массив
объектов {ts, phase, message}. Используется UI во время пулинга /status,
чтобы показывать пользователю что агент сейчас делает.

Использование:
    update_progress.py <base> <phase> "<сообщение>"

Пример:
    update_progress.py задача-123 1 "Читаю требование и собираю контекст"

Сообщение должно быть короткой фразой — 1–2 предложения максимум,
понятной бизнес-пользователю. Не вываливай в него технические детали.
"""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path


def _progress_path(base: Path) -> Path:
    return base / "clarification" / "progress.json"


def _read(path: Path) -> list:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return data
    except Exception:
        pass
    return []


def _write(path: Path, items: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(items, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main() -> None:
    if len(sys.argv) != 4:
        sys.exit('Использование: update_progress.py <base> <phase> "<сообщение>"')
    base = Path(sys.argv[1])
    phase = sys.argv[2].strip()
    message = sys.argv[3].strip()

    if not phase:
        sys.exit("Ошибка: phase пустой")
    if not message:
        sys.exit("Ошибка: message пустой")

    path = _progress_path(base)
    items = _read(path)
    items.append({
        "ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "phase": phase,
        "message": message,
    })
    _write(path, items)
    print(f"progress[{phase}]: {message}")


if __name__ == "__main__":
    main()
