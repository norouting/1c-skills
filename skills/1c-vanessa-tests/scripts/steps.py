# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-12-18. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Шаги библиотеки Vanessa Automation: поиск формулировок и проверка файла .feature.

python3 steps.py find                       основные шаги теста документа – начни с них
python3 steps.py find "контекстное меню"    поиск по словам действия
python3 steps.py check <файл.feature>       структура и шаги, проверка имён после подбора по реквизитам,
                                            дополнительные требования к стенду

Библиотека – va_steps.json рядом со скриптом: шаги Vanessa Automation (BSD 3-Clause, см. NOTICE.md навыка) – как
шаг пишется, что делает, раздел и выпуск, в котором шага ещё нет. Шаг, которого нет в библиотеке, у тестировщика
падает «не найдена процедура для выполнения шага». Нужен Python 3.9+, только стандартная библиотека.
"""
from __future__ import annotations

import difflib
import json
import re
import sys
from functools import lru_cache
from pathlib import Path

FOUND = 12  # шагов в ответе поиска
NEAR = 3  # похожих шагов к несовпавшей строке
EXTENSION = "(расширение)"  # шаг работает только с расширением Vanessa Automation в базе

# основные шаги теста документа – первой строкой, как в библиотеке
CORE: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Клиент тестирования и окна", (
        "Дано я запускаю сценарий открытия TestClient или подключаю уже существующий",
        "И я закрываю все окна клиентского приложения",
        "И я закрываю текущее окно",
        'И я жду закрытия окна "Заголовок окна" в течение 10 секунд',
        'Тогда открылось окно "Заголовок окна"',
        "Тогда открылась форма с именем 'Справочник.Справочник1.Форма.ФормаЭлемента'",
    )),
    ("Открытие форм", (
        'Дано я открываю основную форму документа "ИмяДокумента"',
        'Дано я открываю основную форму списка документа "Документ1"',
        'Дано я открываю основную форму справочника "ИмяСправочника"',
        'Дано я открываю навигационную ссылку "e1cib/data/Справочник.Справочник1?ref=ad018df0619b11d5458a440b8c472f30"',
        'И В командном интерфейсе я выбираю "ИмяКомандыПанелиРазделов" "ИмяКомандыПанелиФункций"',
    )),
    ("Поля формы", (
        "И в поле с именем 'ИмяПоля' я ввожу текст \"ЗначениеПоля\"",
        "И в поле с именем 'ИмяПоля' я ввожу текущую дату",
        "И в поле с именем 'ИмяПоля' я ввожу значение переменной \"ИмяПеременной\"",
        "И из выпадающего списка с именем 'ИмяПоля' я выбираю по строке \"ЧастьСтроки\"",
        "И из выпадающего списка с именем 'ИмяПоля' я выбираю точное значение \"ЗначениеПоля\"",
        "И я нажимаю кнопку выбора у поля с именем 'ИмяПоля'",
        "И я устанавливаю флаг с именем 'ИмяФлага'",
        "И я снимаю флаг с именем 'ИмяФлага'",
        "И я меняю значение переключателя с именем 'РеквизитПереключатель' на \"Значение переключателя\"",
        "И В открытой форме я перехожу к закладке с именем 'ИмяЗакладки'",
    )),
    ("Кнопки и команды", (
        "И я нажимаю на кнопку с именем 'ИмяКнопки'",
        'И я нажимаю на кнопку с заголовком "Заголовок кнопки" и именем "ИмяКнопки"',
        "И я нажимаю на гиперссылку с именем 'Гиперссылка'",
        "Затем Если появилось окно диалога я нажимаю на кнопку с именем 'ИмяКнопки'",
        "И Пауза 1",
    )),
    ("Таблицы формы", (
        'И в таблице "ИмяТаблицы" я добавляю строку',
        "И в таблице \"ИмяТаблицы\" в поле с именем 'ИмяПоля' я ввожу текст \"ЗначениеПоля\"",
        "И в таблице \"ИмяТаблицы\" из выпадающего списка с именем 'ИмяПоля' я выбираю по строке \"ЗначениеПоля\"",
        'И В таблице "ИмяТаблицы" я завершаю редактирование строки',
        'И в таблице "ИмяТаблицы" я перехожу к строке',
        'И в таблице "ИмяТаблицы" я выбираю текущую строку',
        "И в таблице \"ИмяТаблицы\" поле с именем 'ИмяПоля' имеет значение \"ЗначениеПоля\"",
        'И таблица "ИмяТаблицы" содержит строки:',
    )),
    ("Проверки", (
        "Тогда элемент формы с именем 'ИмяПоля' стал равен \"ЗначениеПоля\"",
        "И поле с именем 'ИмяПоля' заполнено",
        "И элемент формы с именем 'ИмяЭлемента' доступен",
        "И элемент формы с именем 'ИмяЭлемента' не доступен",
        "И элемент формы с именем 'ИмяПоля' присутствует на форме",
        "И я очищаю окно сообщений пользователю",
        "Тогда в окне сообщений пользователю нет сообщений",
        'Тогда в логе сообщений TestClient есть строка "Нужное сообщение пользователю"',
        'Тогда в логе сообщений TestClient нет строки "Нужное сообщение пользователю"',
        "Если в текущем окне есть сообщения пользователю Тогда",
        "И я вызываю исключение с текстом сообщения",
        "Тогда не появилось окно предупреждения системы",
        "И выражение внутреннего языка 'Выражение' Истинно",
    )),
    ("Переменные и код", (
        "И я запоминаю значение поля с именем 'ИмяПоля' как \"ИмяПеременной\"",
        "И я запоминаю значение выражения 'ВыражениеВстроенногоЯзыка' в переменную \"ИмяПеременной\"",
        'И я сохраняю навигационную ссылку текущего окна в переменную "ИмяПеременной"',
        "И я выполняю код встроенного языка на сервере",
        "И я выполняю код встроенного языка",
    )),
)

KEYWORDS = ("к тому же", "иначеесли", "допустим", "также", "затем", "тогда", "когда", "пусть", "дано", "если", "но",
            "то", "и", "а")
BLOCKS = ("попытка", "исключение", "иначе", "конецесли")  # слова блоков Vanessa Automation: строка без шага
HEADERS = ("функционал:", "функциональность:", "функция:", "свойство:", "контекст:", "предыстория:", "сценарий:",
           "структура сценария:", "примеры:", "переменные:")
PARAM = re.compile(r'"[^"\n]*"|\'[^\'\n]*\'|<[^<>\n]+>|(?<![\wа-яё])\d+(?:[.,]\d+)?(?![\wа-яё])', re.IGNORECASE)


@lru_cache(maxsize=1)
def library() -> list[dict[str, str]]:
    return json.loads(Path(__file__).with_name("va_steps.json").read_text(encoding="utf-8"))


def shape(step: str) -> str:
    """Шаг без ключевого слова и значений – то, по чему Vanessa Automation находит его в библиотеке."""
    line = step.strip().splitlines()[0].strip() if step.strip() else ""
    low = line.lower()
    for word in KEYWORDS:
        if low.startswith(word) and (len(low) == len(word) or not low[len(word)].isalpha()):
            line = line[len(word):]
            break
    line = PARAM.sub(" § ", line).lower().replace("ё", "е")
    return "".join(ch for ch in line if ch.isalnum() or ch == "§")


@lru_cache(maxsize=1)
def by_shape() -> dict[str, dict[str, str]]:
    out: dict[str, dict[str, str]] = {}
    for step in library():
        out.setdefault(shape(step["text"]), step)
    return out


def needs(step: dict[str, str]) -> str:
    """Что шагу нужно на стенде сверх самой Vanessa Automation; ничего – пусто."""
    parts = []
    if EXTENSION in step["text"].splitlines()[0].lower():
        parts.append("расширение Vanessa Automation в базе")
    if step.get("after"):
        parts.append(f"Vanessa Automation новее {step['after']}")
    return " и ".join(parts)


def is_step(line: str) -> bool:
    low = line.lower()
    return any(low.startswith(w) and (len(low) == len(w) or not low[len(w)].isalpha()) for w in KEYWORDS)


def scan(text: str) -> tuple[list[str], list[dict[str, str]]]:
    """Что в файле не так и шаги библиотеки, которыми он написан."""
    errors: list[str] = []
    used: list[dict[str, str]] = []
    known = by_shape()
    lines = text.splitlines()
    if not any(line.strip().lower().replace(" ", "").startswith("#language:ru") for line in lines[:5]):
        errors.append("В начале файла нет строки «#language: ru».")
    in_text, section = False, ""
    scenario_steps = {}
    scenario_line = None
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if line.startswith('"""'):
            in_text = not in_text
            continue
        if in_text or not line or line.startswith(("#", "//", "@", "|", "*")):
            continue
        low = line.lower()
        if low.rstrip(":") in BLOCKS:
            continue
        header = next((h for h in HEADERS if low.startswith(h)), "")
        if header:
            section = header
            scenario_line = number if header in ("сценарий:", "структура сценария:") else None
            if scenario_line is not None:
                scenario_steps[number] = 0
            continue
        if section in ("", "функционал:", "функциональность:", "функция:", "свойство:", "переменные:", "примеры:"):
            continue
        if not is_step(line):
            errors.append(f"Строка {number} «{line}» – не шаг: шаг начинается с «И», «Когда», «Тогда», «Дано», "
                          "«Если»; пояснение пиши комментарием (#).")
            continue
        if scenario_line is not None:
            scenario_steps[scenario_line] += 1
        form = shape(line)
        follows = next((x.strip() for x in lines[number:] if x.strip()), "")
        step = known.get(form) or (known.get(f"{form}§") if follows.startswith('"""') else None)
        if step:
            used.append(step)
            continue
        near = difflib.get_close_matches(form, list(known), n=NEAR, cutoff=0.6)
        hint = ("; похожие шаги: " + " / ".join(f"«{known[n]['text'].splitlines()[0].strip()}»" for n in near)
                if near else "; найди формулировку: steps.py find \"<слова действия>\"")
        errors.append(f"Строка {number} «{line}» – такого шага в библиотеке Vanessa Automation нет{hint}.")
    if in_text:
        errors.append('Многострочный текст («"""») не закрыт.')
    if not scenario_steps:
        errors.append("В файле нет ни одного блока «Сценарий:».")
    for number, count in scenario_steps.items():
        if count == 0:
            errors.append(f"Строка {number} «{lines[number-1].strip()}» – в сценарии нет шагов.")
    return errors, used


def told(step: dict[str, str]) -> str:
    note = f"\n  # {' '.join(step['about'].split())}" if step["about"] else ""
    need = f"\n  # нужно: {needs(step)}" if needs(step) else ""
    return f"{step['text']}{note}{need}"


def core_steps() -> str:
    known = by_shape()
    parts = ["Основные шаги – слово в слово, меняются только значения в кавычках и числа; работают без расширения в "
             "базе и в старых выпусках Vanessa Automation. Чего здесь нет (другое действие, условие, цикл, "
             "ожидание) – ищи запросом: steps.py find \"<слова действия>\"."]
    for title, steps in CORE:
        found = [known[shape(line)] for line in steps if shape(line) in known and not needs(known[shape(line)])]
        parts.append(f"## {title}\n\n" + "\n\n".join(told(step) for step in found))
    return "\n\n".join(parts)


def stems(text: str) -> set[str]:
    words = re.findall(r"[a-zа-яё]{3,}", text.lower().replace("ё", "е"))
    return {w[:5] if len(w) > 5 else w for w in words}


def find(query: str) -> str:
    want = stems(query)
    if not want:
        return core_steps()
    scored = []
    for step in library():
        hay = f"{step['text']} {step['group']} {step['about']}".lower().replace("ё", "е")
        title = step["text"].splitlines()[0].lower().replace("ё", "е")
        hits = sum(1 for w in want if w in hay)
        if hits:
            score = hits + sum(0.5 for w in want if w in title) + (0.25 if step["about"] else 0)
            scored.append((score - (1 if needs(step) else 0), step))
    scored.sort(key=lambda pair: -pair[0])
    if not scored:
        return "Шагов с такими словами в библиотеке нет – назови действие другими словами."
    more = f"\n\n... ещё {len(scored) - FOUND}: уточни запрос" if len(scored) > FOUND else ""
    return "\n\n".join(told(step) for _, step in scored[:FOUND]) + more


def check(path: Path) -> int:
    from va_identity import identity_errors

    text = path.read_text(encoding="utf-8-sig")
    errors, used = scan(text)
    errors.extend(identity_errors(text))
    if errors:
        print("Файл не готов – исправь:")
        print("\n".join(f"- {e}" for e in errors))
    else:
        print("Статическая проверка пройдена. Для проверки на данных нужен прогон в Vanessa Automation.")
    stand: dict[str, str] = {}
    for step in used:
        need = needs(step)
        if need:
            stand.setdefault(step["text"].splitlines()[0].strip(), need)
    if stand:
        print("Шаги, которым на стенде нужно больше, чем сама Vanessa Automation (скажи тестировщику или замени):")
        print("\n".join(f"- «{line}» – {need}" for line, need in stand.items()))
    return 1 if errors else 0


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    if len(argv) >= 1 and argv[0] == "find":
        print(find(" ".join(argv[1:])))
        return 0
    if len(argv) == 2 and argv[0] == "check":
        return check(Path(argv[1]))
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
