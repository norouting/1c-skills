#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""
Накапливает QUESTIONS.json по бизнес-требованию 1С (фазы 2 и 3 навыка clarify).

Файл живёт по пути <base>/clarification/QUESTIONS.json,
где <base> = {папка задачи}.

Поддерживает четыре операции:

  init        создаёт пустой QUESTIONS.json. Метаданные client/area/
              task_id берутся из соседнего CONTEXT_MAP.json.
              Аргумент <subsystem_mode> = "treasury" | "accounting".

  patch       объединяет JSON-патч (stdin) с текущим состоянием. Семантика:
                 selected_classes        — replace
                 selected_exceptions     — replace
                 uncovered_aspects       — replace
                 stated_facts            — replace
                 questions               — replace (полная замена массива)
                 design_forks            — replace
                 rejected                — replace
                 subsystem_mode          — replace

  set-answers (Фаза 3) добавляет/обновляет answers у существующих вопросов,
              не трогая остальные поля. Вход (stdin) — массив:
                [
                  { "index": 0, "answers": [
                      { "short": "...", "description": "...", "is_standard": true,
                        "extra_work": "нет" }
                  ]}
                ]
              Если вопрос с указанным index отсутствует — ошибка.

  finalize    проставляет generated_at, валидирует целостность файла,
              печатает отчёт. Если хотя бы у одного вопроса заполнены answers,
              валидация проверяет полный контракт (≥2 ответа, непустые поля,
              is_standard – bool, extra_work – непустая строка).

Примеры:

  python3 update_questions.py <base> init treasury

  cat <<'EOF' | python3 update_questions.py <base> patch
  { "questions": [ { "index": 0, "question": "...", ...} ] }
  EOF

  cat <<'EOF' | python3 update_questions.py <base> set-answers
  [ { "index": 0, "answers": [
      { "short": "Не включать", "description": "...", "is_standard": true, "extra_work": "нет" },
      { "short": "Включить", "description": "...", "is_standard": true, "extra_work": "..." }
  ]}]
  EOF

  python3 update_questions.py <base> finalize
"""

from __future__ import annotations

import datetime
import json
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
ALLOWED_MODES = {"treasury", "accounting"}


def _empty_state() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": None,
        "client": None,
        "area": None,
        "task_id": None,
        "subsystem_mode": None,
        "selected_classes": [],
        "selected_exceptions": [],
        "uncovered_aspects": [],
        "stated_facts": [],
        "questions": [],
        "design_forks": [],
        "rejected": [],
        "answer_checks": [],
    }


def _questions_path(base: Path) -> Path:
    return base / "clarification" / "QUESTIONS.json"


def _context_map_path(base: Path) -> Path:
    return base / "clarification" / "CONTEXT_MAP.json"


def _read_state(base: Path) -> dict[str, Any]:
    path = _questions_path(base)
    if not path.exists():
        sys.exit(f"Ошибка: {path} не найден. Сначала выполни init.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"Ошибка: {path} содержит некорректный JSON: {e}")


def _write_state(base: Path, state: dict[str, Any]) -> None:
    path = _questions_path(base)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(state, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _merge_patch(state: dict[str, Any], patch: dict[str, Any]) -> None:
    if "subsystem_mode" in patch:
        mode = patch["subsystem_mode"]
        if mode not in ALLOWED_MODES:
            sys.exit(f"Ошибка: subsystem_mode должен быть одним из {sorted(ALLOWED_MODES)}")
        state["subsystem_mode"] = mode
    for field in ("selected_classes", "selected_exceptions", "uncovered_aspects", "stated_facts",
                  "questions", "design_forks", "rejected", "answer_checks"):
        if field in patch:
            value = patch[field]
            if not isinstance(value, list):
                sys.exit(f"Ошибка: поле {field} должно быть массивом")
            state[field] = value


def cmd_init(base: Path, args: list[str]) -> None:
    if len(args) != 1:
        sys.exit("Использование: update_questions.py <base> init <subsystem_mode>")
    mode = args[0]
    if mode not in ALLOWED_MODES:
        sys.exit(f"Ошибка: subsystem_mode должен быть одним из {sorted(ALLOWED_MODES)}")

    cmap_path = _context_map_path(base)
    if not cmap_path.exists():
        sys.exit(f"Ошибка: {cmap_path} не найден. Сначала выполни Фазу 1.")
    try:
        cmap = json.loads(cmap_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        sys.exit(f"Ошибка: {cmap_path} содержит некорректный JSON: {e}")

    state = _empty_state()
    state["client"] = cmap.get("client")
    state["area"] = cmap.get("area")
    state["task_id"] = cmap.get("task_id")
    state["subsystem_mode"] = mode
    _write_state(base, state)
    print(f"QUESTIONS.json создан: {_questions_path(base)} (mode={mode})")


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
    for field in ("subsystem_mode", "selected_classes", "selected_exceptions",
                  "uncovered_aspects", "stated_facts", "questions", "design_forks", "rejected", "answer_checks"):
        if field not in patch:
            continue
        if isinstance(patch[field], list):
            summary_parts.append(f"{field}={len(patch[field])}")
        else:
            summary_parts.append(field)
    print(f"patch применён: {', '.join(summary_parts) or '(пусто)'}")


def _validate_questions(state: dict[str, Any]) -> list[str]:
    """Валидация QUESTIONS.json. Если ни у одного вопроса нет answers — это Фаза 2,
    проверяем только базовый контракт. Если хотя бы у одного есть — это Фаза 3,
    проверяем answers у всех вопросов.
    """
    errors = []
    questions = state.get("questions") or []
    for i, q in enumerate(questions):
        if q.get("index") != i:
            errors.append(f"questions[{i}].index должен быть {i}, а не {q.get('index')}")
        if not q.get("question"):
            errors.append(f"questions[{i}].question пустой")

    has_any_answers = any(q.get("answers") for q in questions)
    if has_any_answers:
        for i, q in enumerate(questions):
            answers = q.get("answers") or []
            if len(answers) < 2:
                errors.append(
                    f"questions[{i}].answers должен содержать минимум 2 варианта (сейчас {len(answers)})"
                )
            for j, a in enumerate(answers):
                if not a.get("short"):
                    errors.append(f"questions[{i}].answers[{j}].short пустой")
                if not a.get("description"):
                    errors.append(f"questions[{i}].answers[{j}].description пустой")
                if not isinstance(a.get("is_standard"), bool):
                    errors.append(
                        f"questions[{i}].answers[{j}].is_standard должен быть true/false"
                    )
                if not isinstance(a.get("extra_work"), str) or not a["extra_work"].strip():
                    errors.append(
                        f"questions[{i}].answers[{j}].extra_work пустой: «нет» или что добавится к доработке"
                    )
    return errors


def cmd_set_answers(base: Path) -> None:
    raw = sys.stdin.read()
    if not raw.strip():
        sys.exit("Ошибка: set-answers ожидает JSON через stdin")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as e:
        sys.exit(f"Ошибка: stdin не валидный JSON: {e}")
    if not isinstance(payload, list):
        sys.exit("Ошибка: set-answers ожидает JSON-массив на верхнем уровне")

    state = _read_state(base)
    questions = state.get("questions") or []
    by_index = {q.get("index"): q for q in questions if isinstance(q.get("index"), int)}

    updated = 0
    for item in payload:
        if not isinstance(item, dict):
            sys.exit("Ошибка: каждый элемент должен быть объектом {index, answers}")
        idx = item.get("index")
        answers = item.get("answers")
        if not isinstance(idx, int):
            sys.exit(f"Ошибка: некорректный index: {idx}")
        if not isinstance(answers, list):
            sys.exit(f"Ошибка: questions[{idx}].answers должен быть массивом")
        target = by_index.get(idx)
        if target is None:
            sys.exit(f"Ошибка: вопрос с index={idx} не найден — нечего обновлять")
        target["answers"] = answers
        updated += 1

    state["questions"] = questions
    _write_state(base, state)
    print(f"set-answers применён: обновлено {updated} вопрос(ов)")


def cmd_finalize(base: Path) -> None:
    state = _read_state(base)
    errors = _validate_questions(state)
    if errors:
        print("QUESTIONS.json НЕ финализирован — найдены ошибки:")
        for e in errors:
            print(f"  - {e}")
        sys.exit(1)

    state["generated_at"] = (
        datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    )
    _write_state(base, state)

    questions = state.get("questions") or []
    n_questions = len(questions)
    n_classes = len(state.get("selected_classes") or [])
    n_exceptions = len(state.get("selected_exceptions") or [])
    n_uncovered = len(state.get("uncovered_aspects") or [])
    has_any_answers = any(q.get("answers") for q in questions)
    answers_part = ""
    if has_any_answers:
        total_answers = sum(len(q.get("answers") or []) for q in questions)
        n_standard = sum(
            1
            for q in questions
            for a in (q.get("answers") or [])
            if a.get("is_standard") is True
        )
        answers_part = (
            f", ответов={total_answers} (из них штатных={n_standard})"
        )
    print(
        "QUESTIONS финализирован: "
        f"режим={state.get('subsystem_mode')}, "
        f"классов={n_classes}, "
        f"исключений={n_exceptions}, "
        f"нераскрытых аспектов={n_uncovered}, "
        f"вопросов={n_questions}"
        f"{answers_part}, "
        f"путь={_questions_path(base)}"
    )


def main() -> None:
    if len(sys.argv) < 3:
        sys.exit(
            "Использование: update_questions.py <base> {init|patch|finalize} [args]"
        )
    base = Path(sys.argv[1])
    op = sys.argv[2]
    args = sys.argv[3:]

    if op == "init":
        cmd_init(base, args)
    elif op == "patch":
        cmd_patch(base)
    elif op == "set-answers":
        cmd_set_answers(base)
    elif op == "finalize":
        cmd_finalize(base)
    else:
        sys.exit(f"Неизвестная операция: {op}")


if __name__ == "__main__":
    main()
