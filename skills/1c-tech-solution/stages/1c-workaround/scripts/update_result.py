#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""
Обновляет result-workaround.json в папке задачи.
Использование: python update_result.py <path_to_gap_dir> <solution_count>
Пример:        python update_result.py задача-123 1
"""

import json
import sys
from datetime import datetime
from pathlib import Path


def main():
    if len(sys.argv) != 3:
        print("Использование: python update_result.py <path_to_gap_dir> <solution_count>")
        sys.exit(1)

    gap_dir = Path(sys.argv[1])
    solution_count = int(sys.argv[2])

    if not gap_dir.exists():
        print(f"Ошибка: папка '{gap_dir}' не найдена")
        sys.exit(1)

    result_path = gap_dir / "result-workaround.json"

    existing = {}
    if result_path.exists() and result_path.stat().st_size > 0:
        try:
            existing = json.loads(result_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, KeyError):
            existing = {}

    version = existing.get("version", 0) + 1
    existing.update({
        "version": version,
        "datetime": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
        "solution_count": solution_count,
    })

    result_path.write_text(
        json.dumps(existing, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"result-workaround.json обновлён: version={version}, solution_count={solution_count}, datetime={existing['datetime']}")


if __name__ == "__main__":
    main()
