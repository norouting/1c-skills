#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-12-18. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""
Накапливает CONTEXT_MAP.json по бизнес-требованию 1С.

Файл живёт по пути <base>/clarification/CONTEXT_MAP.json,
где <base> = {папка задачи}.

Поддерживает три операции, чтобы можно было заполнять файл за несколько вызовов:

  init       создаёт пустой CONTEXT_MAP.json с метаданными
  patch      объединяет JSON-патч (читается из stdin) с текущим состоянием
  finalize   проставляет generated_at, пересчитывает calls.total и печатает отчёт

Семантика merge для patch (стdin = JSON-объект):
  summary, coverage_notes                 — replace
  config_name                           — replace
  extracted_entities                      — replace целиком
  candidate_objects                       — append с дедупом по (name, type), last-write wins
  objects                                 — append с дедупом по (name, type), last-write wins
  data_samples                            — replace (сводки выборок)
  open_questions_seeds                    — append с дедупом по строке
  calls.by_tool.<tool>                — increment

Примеры:

  python3 update_context_map.py <base> init <client> <area> <task_id> <config_name>

  cat <<'EOF' | python3 update_context_map.py <base> patch
  {
    "summary": "...",
    "extracted_entities": { ... },
    "candidate_objects": [ ... ],
    "calls": { "by_tool": { "objects": 1 } }
  }
  EOF

  python3 update_context_map.py <base> finalize
"""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1


def _empty_state() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": None,
        "client": None,
        "area": None,
        "task_id": None,
        "config_name": None,
        "summary": "",
        "extracted_entities": {
            "objects_mentioned": [],
            "operations": [],
            "artifact_types_in_focus": [],
        },
        "candidate_objects": [],
        "objects": [],
        "open_questions_seeds": [],
        "coverage_notes": "",
        "data_samples": [],
        "calls": {
            "total": 0,
            "by_tool": {},
        },
    }


def _map_path(base: Path) -> Path:
    return base / "clarification" / "CONTEXT_MAP.json"


def _read_state(base: Path) -> dict[str, Any]:
    path = _map_path(base)
    if not path.exists():
        sys.exit(f"Ошибка: {path} не найден. Сначала выполни init.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"Ошибка: {path} содержит некорректный JSON: {e}")


def _write_state(base: Path, state: dict[str, Any]) -> None:
    path = _map_path(base)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _dedup_by_key(items: list[dict[str, Any]], key_fields: tuple[str, ...]) -> list[dict[str, Any]]:
    """Last-write wins дедуп с сохранением порядка появления первых ключей."""
    order: list[tuple] = []
    by_key: dict[tuple, dict[str, Any]] = {}
    for item in items:
        key = tuple(item.get(f) for f in key_fields)
        if key not in by_key:
            order.append(key)
        by_key[key] = item
    return [by_key[k] for k in order]


def _merge_patch(state: dict[str, Any], patch: dict[str, Any]) -> None:
    if "summary" in patch:
        state["summary"] = patch["summary"]
    if "data_samples" in patch:
        samples = patch["data_samples"]
        fields = ("source", "selection", "result")
        if not isinstance(samples, list):
            sys.exit("Ошибка: data_samples должен быть списком сводок")
        summaries = []
        for sample in samples:
            if not isinstance(sample, dict) or not all(isinstance(sample.get(k), str) and sample[k].strip() for k in fields):
                sys.exit("Ошибка: для сводки нужны source, selection и result")
            summaries.append({key: sample[key].strip() for key in fields})
        state["data_samples"] = summaries
    if "coverage_notes" in patch:
        state["coverage_notes"] = patch["coverage_notes"]
    if "config_name" in patch:
        state["config_name"] = patch["config_name"]

    if "extracted_entities" in patch:
        ent = patch["extracted_entities"] or {}
        state["extracted_entities"] = {
            "objects_mentioned": list(ent.get("objects_mentioned") or []),
            "operations": list(ent.get("operations") or []),
            "artifact_types_in_focus": list(ent.get("artifact_types_in_focus") or []),
        }

    if "candidate_objects" in patch:
        merged = list(state.get("candidate_objects") or []) + list(patch["candidate_objects"] or [])
        state["candidate_objects"] = _dedup_by_key(merged, ("name", "type"))

    if "objects" in patch:
        merged = list(state.get("objects") or []) + list(patch["objects"] or [])
        state["objects"] = _dedup_by_key(merged, ("name", "type"))
        # отметим в candidate_objects studied=true для тех, что попали в objects
        studied_keys = {(o.get("name"), o.get("type")) for o in state["objects"]}
        for cand in state.get("candidate_objects") or []:
            if (cand.get("name"), cand.get("type")) in studied_keys:
                cand["studied"] = True

    if "open_questions_seeds" in patch:
        seen = set(state.get("open_questions_seeds") or [])
        result = list(state.get("open_questions_seeds") or [])
        for seed in patch["open_questions_seeds"] or []:
            if seed and seed not in seen:
                seen.add(seed)
                result.append(seed)
        state["open_questions_seeds"] = result

    if "calls" in patch:
        by_tool_patch = (patch["calls"] or {}).get("by_tool") or {}
        by_tool = dict(state["calls"].get("by_tool") or {})
        for tool, count in by_tool_patch.items():
            by_tool[tool] = by_tool.get(tool, 0) + int(count)
        state["calls"]["by_tool"] = by_tool
        state["calls"]["total"] = sum(by_tool.values())


def cmd_init(base: Path, args: list[str]) -> None:
    if len(args) != 4:
        sys.exit(
            "Использование: update_context_map.py <base> init <client> <area> <task_id> <config_name>"
        )
    client, area, task_id, config_name = args
    state = _empty_state()
    state["client"] = client
    state["area"] = area
    state["task_id"] = task_id
    state["config_name"] = config_name
    _write_state(base, state)
    print(f"CONTEXT_MAP.json создан: {_map_path(base)}")


def cmd_patch(base: Path) -> None:
    raw = sys.stdin.read()
    if not raw.strip():
        sys.exit("Ошибка: patch ожидает JSON через stdin")
    try:
        patch = json.loads(raw)
    except json.JSONDecodeError as e:
        sys.exit(f"Ошибка: stdin не валидный JSON: {e}")
    if not isinstance(patch, dict):
        sys.exit("Ошибка: patch ожидает JSON-объект на верхнем уровне")
    state = _read_state(base)
    _merge_patch(state, patch)
    _write_state(base, state)

    summary_parts = []
    if "summary" in patch:
        summary_parts.append("summary")
    if "extracted_entities" in patch:
        summary_parts.append("entities")
    if patch.get("candidate_objects"):
        summary_parts.append(f"candidates+{len(patch['candidate_objects'])}")
    if patch.get("objects"):
        summary_parts.append(f"objects+{len(patch['objects'])}")
    if patch.get("open_questions_seeds"):
        summary_parts.append(f"seeds+{len(patch['open_questions_seeds'])}")
    if patch.get("calls"):
        summary_parts.append("calls")
    if "coverage_notes" in patch:
        summary_parts.append("coverage")
    print(f"patch применён: {', '.join(summary_parts) or '(пусто)'}")


def cmd_finalize(base: Path) -> None:
    state = _read_state(base)
    state["generated_at"] = (
        datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    )
    by_tool = state["calls"].get("by_tool") or {}
    state["calls"]["total"] = sum(by_tool.values())
    _write_state(base, state)

    studied = [
        f"{o.get('name')}:{o.get('type')}" for o in state.get("objects") or []
    ]
    print(
        "CONTEXT_MAP финализирован: "
        f"кандидатов={len(state.get('candidate_objects') or [])}, "
        f"изучено={len(studied)} ({', '.join(studied) or '—'}), "
        f"семян={len(state.get('open_questions_seeds') or [])}, "
        f"обращений={state['calls']['total']}, "
        f"пробелы={'есть' if state.get('coverage_notes') else 'нет'}, "
        f"путь={_map_path(base)}"
    )


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(
            "Использование: update_context_map.py <base> {init|patch|finalize} [args]"
        )
    base = Path(sys.argv[1])
    op = sys.argv[2]
    args = sys.argv[3:]

    if op == "init":
        cmd_init(base, args)
    elif op == "patch":
        cmd_patch(base)
    elif op == "finalize":
        cmd_finalize(base)
    else:
        sys.exit(f"Неизвестная операция: {op}")


if __name__ == "__main__":
    main()
