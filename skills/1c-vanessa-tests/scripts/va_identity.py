# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Проверка подбора контрагентов в шагах Vanessa. Входит и в автономный навык, только стандартная библиотека."""
from __future__ import annotations

import re
from collections.abc import Iterator


def code_blocks(text: str) -> list[tuple[int, str, bool]]:
    """Блоки кода в шагах файла .feature: (строка файла с открывающими «\"\"\"», код без общего отступа, клиент ли
    исполняет). Код – текст под шагом «... код встроенного языка ...» или с пометкой «\"\"\"bsl»; клиент – шаг без
    «на сервере»."""
    lines = text.splitlines()
    out: list[tuple[int, str, bool]] = []
    i = 0
    while i < len(lines):
        mark = lines[i].strip()
        if not mark.startswith('"""'):
            i += 1
            continue
        end = next((j for j in range(i + 1, len(lines)) if lines[j].strip().startswith('"""')), len(lines))
        step = next((lines[j].strip() for j in range(i - 1, -1, -1) if lines[j].strip()), "")
        if "встроенного языка" in step.lower() or mark[3:].strip().lower() in ("bsl", "1c"):
            body = lines[i + 1:end]
            indent = min((len(x) - len(x.lstrip()) for x in body if x.strip()), default=0)
            out.append((i + 1, "\n".join(x[indent:] for x in body), "на сервере" not in step.lower()))
        i = end + 1
    return out


# Разбираем только простые проверки в блоке подбора. Текст запроса, сообщения, комментарии
# и введённые пользователем строки не должны сами становиться исполняемыми условиями.
_TOKEN = re.compile(r'//[^\n]*|"(?:[^"]|"")*"|<>|\w+|\n|\S')
_CATALOG = re.compile(r'\bиз\s+справочник\s*\.\s*(контрагенты|партнёры|партнеры|клиенты)\b')
_KEY = re.compile(r'\b(?:инн|кпп|код)\s*=\s*&')
_WRAPPERS = {"сокрлп", "сокрл", "сокрп", "врег", "нрег", "строка"}
_NAMES = {"наименование", "наименованиеполное", "представление"}


def _statements(code: str, line: int) -> Iterator[tuple[int, list[str]]]:
    parts: list[str] = []
    start = line
    for match in _TOKEN.finditer(code.casefold()):
        token = match.group()
        if token == ";":
            if parts:
                yield start, parts
                parts = []
        elif token != "\n" and not token.startswith("//"):
            if not parts:
                start = line
            parts.append(token)
        line += token.count("\n")
    if parts:
        yield start, parts


def _unwrap(parts: list[str]) -> tuple[list[str], bool]:
    """Снять преобразования с любого операнда и отметить явное получение представления."""
    start, end = 0, len(parts)
    to_string = False
    while end - start >= 4 and parts[start] in _WRAPPERS and parts[start + 1] == "(" and parts[end - 1] == ")":
        to_string |= parts[start] == "строка"
        start += 2
        end -= 1
    return parts[start:end], to_string


def _name(parts: list[str], aliases: set[str], selections: set[str]) -> bool:
    """Реквизит имени, Строка(Партнер) или сохранённое ранее имя, в том числе в структуре."""
    parts, to_string = _unwrap(parts)
    path = "".join(parts)
    if path in aliases:
        return True
    owner, _, field = path.rpartition(".")
    if field in _NAMES or (to_string and field == "ссылка"):
        return (owner.split("[")[0] in selections
                or bool(re.search(r"(?:^|\.)(?:партн[её]р|клиент|контрагент)\w*$", owner)))
    return to_string and bool(re.fullmatch(r"(?:\w+\.)*(?:партн[её]р|клиент|контрагент)\w*", path))


def _remember_name(parts: list[str], aliases: set[str], selections: set[str]) -> None:
    # Имя = Выборка.Наименование или Д.Вставить("Клиент", СокрЛП(Партнер.Наименование)).
    if len(parts) >= 7 and parts[1:4] == [".", "вставить", "("] and parts[4].startswith('"') and parts[5] == ",":
        key, value = parts[0] + "." + parts[4][1:-1], parts[6:-1]
    elif "=" in parts:
        pos = parts.index("=")
        key, value = "".join(parts[:pos]), parts[pos + 1:]
    else:
        return
    if not re.fullmatch(r"\w+(?:\.\w+)*", key):
        return
    filtered = (len(value) >= 5 and value[0] in selections and value[1] == "."
                and value[2] in ("найтистроки", "скопировать") and value[3] == "(")
    if filtered or ("выполнить" in value and ("выбрать" in value or "выгрузить" in value)):
        selections.add(key)
    else:
        selections.discard(key)
    if _name(value, aliases, selections):
        aliases.add(key)
    else:
        aliases.discard(key)


def _literal_gate(parts: list[str], aliases: set[str], selections: set[str]) -> bool:
    if parts[0] not in ("если", "иначеесли") or "тогда" not in parts:
        return False
    end = parts.index("тогда")
    if parts[end + 1:end + 2] != ["вызватьисключение"]:
        return False
    condition = parts[1:end]
    operator = "<>"
    if condition[:1] == ["не"]:
        operator, condition = "=", condition[1:]
    if condition[:1] == ["("] and condition[-1:] == [")"]:
        condition = condition[1:-1]
    if operator not in condition:
        return False
    pos = condition.index(operator)
    left, right = condition[:pos], condition[pos + 1:]
    for expr, literal in ((left, right), (right, left)):
        literal, _ = _unwrap(literal)
        if (len(literal) == 1 and literal[0].startswith('"') and literal[0][1:-1].strip()
                and _name(expr, aliases, selections)):
            return True
    return False


def identity_errors(text: str) -> list[str]:
    """После поиска по реквизитам нельзя браковать карточку из-за написания имени в диктовке."""
    errors = []
    for at, code, client in code_blocks(text):
        if client:
            continue
        aliases: set[str] = set()
        selections: set[str] = set()
        lookup = False
        for start, parts in _statements(code, at + 1):
            for token in parts:
                if not token.startswith('"') or not re.match(r'"\s*выбрать\b', token):
                    continue
                query = token.replace("|", " ")
                # Следом за контрагентом часто читают его партнёра по ссылке.
                lookup = bool(_CATALOG.search(query) and
                              (_KEY.search(query) or (lookup and re.search(r"\bссылка\s*=\s*&", query))))
                if not lookup:
                    aliases.clear()
                    selections.clear()
            if not lookup:
                continue
            if _literal_gate(parts, aliases, selections):
                errors.append(
                    f"Строка {start} – после поиска по реквизитам имя сравнивается с заданной строкой. "
                    "Сохрани проверку уникальности и связи, сверяй ссылки. Для ввода возьми значение из базы. "
                    "Точный текст проверяй отдельным шагом формы, только если этого требует пользователь."
                )
            _remember_name(parts, aliases, selections)
    return errors
