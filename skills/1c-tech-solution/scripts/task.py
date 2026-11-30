# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Папка задачи технического решения 1С: завести, собрать задание этапа, выбрать вариант решения, собрать документы.

python3 task.py init <папка> --sources <каталог выгрузки конфигурации> --title <название> --requirement <файл|->
                     [--mode simple]
python3 task.py prompt <папка> <этап>      задание этапа и путь его инструкции (stages/<имя>/SKILL.md)
python3 task.py select <папка> <номер>     оставить один вариант решения (с 1)
python3 task.py render <папка>             SOLUTION.md – решение для человека из DRAFT.json
python3 task.py selfcheck <папка> [--zones N]  самопроверка решения: зоны и задания разведчиков в selfcheck/
python3 task.py findings <папка>           замечания разведчиков → selfcheck/FINDINGS.json для правки
python3 task.py verify <папка>             после правки: опровергнутое ушло из решения, SOLUTION.md пересобран
python3 task.py public <файл> [--out <файл>]   документ без маркеров оснований [[src: ...]]

Только стандартная библиотека Python 3.9+.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evidence_markup import extract, humanize_text, publish, strip  # noqa: E402

SKILL_DIR = Path(__file__).resolve().parent.parent
MODES = ("current", "simple", "transfer", "upgrade", "integration", "integration_side")
STAGES = {
    "clarify": ("1c-clarify-requirement", "Подготовь уточняющие вопросы по требованию."),
    "solve": ("1c-tech-solution", "Подготовь техническое решение."),
    "refine": ("1c-tech-solution-refine", "Доработай техническое решение по комментариям."),
    "hints": ("1c-solution-hints", "Подбери подсказки к техническому решению."),
    "nogap": ("1c-no-gap-description", "Подготовь описание настройки стандартного функционала."),
    "workaround": ("1c-workaround", "Найди обходной путь без доработки или с минимальной."),
}
MODE_FILE = {"refine": "solve"}
# Сборка без инструментов конфигурации: конфигурация задачи – только
# выгрузка на диске (--sources обязателен, --repository не нужен), метаданные – скриптом scripts/cfg.py рядом.
LOCAL = True
LOCAL_STAGES = ("solve", "refine", "clarify", "hints", "workaround", "nogap")
LISTING_LIMIT = 120
PART_MARKERS = {"gap": "**[gap]**", "standard": "**[standard]**"}


def meta(folder: Path) -> dict:
    return json.loads((folder / "meta.json").read_text(encoding="utf-8"))


def init(folder: Path, repository: str, title: str, requirement: str, mode: str, source: str | None,
         sources: Path | None) -> None:
    if (folder / "meta.json").exists():
        sys.exit(f"{folder}: задача уже заведена")
    if sources is not None and not dump_roots(sources):
        sys.exit(f"{sources}: нет выгрузки конфигурации (Configuration.xml)")
    if LOCAL:
        if sources is None:
            sys.exit("нужна выгрузка конфигурации на диске: --sources <каталог>")
        if mode not in ("current", "simple"):
            sys.exit(f"режим {mode} в этой сборке не поддерживается: только simple")
        root = sources / dump_roots(sources)[0] / "Configuration.xml"
        found = re.search(r"<Name>([^<]+)</Name>", root.read_text(encoding="utf-8-sig", errors="replace"))
        repository = found.group(1) if found else sources.name
    if mode != "current" and not source and mode != "simple":
        sys.exit(f"режиму {mode} нужна вторая конфигурация: --source-repository")
    text = sys.stdin.read() if requirement == "-" else Path(requirement).read_text(encoding="utf-8")
    (folder / "clarification").mkdir(parents=True, exist_ok=True)
    (folder / "attachments").mkdir(exist_ok=True)
    data = {"config_name": repository, "title": title, "mode": mode}
    if source:
        data["source_config"] = source
    if sources is not None:
        data["sources"] = str(sources)
    (folder / "meta.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (folder / "GAP.md").write_text(f"# {title}\n\n{text.strip()}\n", encoding="utf-8")
    (folder / "clarification" / "BUSINESS_REQUIREMENT.md").write_text(text.strip() + "\n", encoding="utf-8")
    print(f"задача заведена: {folder}")


def config_lines(data: dict) -> str:
    if LOCAL:
        return ""
    lines = (
        f"Конфигурация задачи: `{data['config_name']}`. Используй его как config_name во всех вызовах "
        f"инструментов конфигурации и не подставляй другое, даже если иное значение встретится в файлах задачи.\n\n"
    )
    source = data.get("source_config")
    if not source:
        return lines
    if data.get("mode") in ("integration", "integration_side"):
        return lines + (
            f"Вторая конфигурация интеграции: `{source}` – другая сторона обмена. Обе конфигурации – места "
            f"проектирования. Используй ровно эти два config_name, каждый – для объектов своей конфигурации, "
            f"и в тексте решения всегда называй, к какой конфигурации относится объект.\n\n"
        )
    return lines + (
        f"Исходная конфигурация клиента: `{source}` – откуда переносится или обновляется доработка. "
        f"Её объекты смотри с этим config_name, проектируй – в конфигурации задачи.\n\n"
    )


def dump_roots(tree: Path) -> list[str]:
    """Каталоги выгрузок конфигуратора в дереве (где лежит Configuration.xml), от корня дерева; первый – основная."""
    if not tree.is_dir():
        return []
    found = [p.parent for depth in ("", "*/", "*/*/", "*/*/*/")
             for p in sorted(tree.glob(f"{depth}Configuration.xml"), key=lambda p: ("cf" not in p.parent.parts, str(p)))]
    return [("" if p == tree else p.relative_to(tree).as_posix() + "/") for p in found]


DUMP_LAYOUT = (
    "- метаданные объекта – `{m}<Тип>s/<Имя>.xml` (реквизиты, табличные части, типы, синонимы, `RegisterRecords` – "
    "состав движений, `BasedOn`, команды);\n"
    "- модули – `{m}<Тип>s/<Имя>/Ext/ObjectModule.bsl`, `ManagerModule.bsl`, `RecordSetModule.bsl`, общие модули – "
    "`{m}CommonModules/<Имя>/Ext/Module.bsl`;\n"
    "- формы – `{m}<Тип>s/<Имя>/Forms/<Форма>/Ext/Form.xml` и `.../Ext/Form/Module.bsl`;\n"
    "- права и ограничения доступа – `{m}Roles/<Роль>/Ext/Rights.xml`; справка объекта – `{m}<Тип>s/<Имя>/Ext/Help/ru.html`;\n"
    "- подсистемы – `{m}Subsystems/...`, функциональные опции – `{m}FunctionalOptions/<Имя>.xml`.\n"
)
CODE_RULES = (
    "Объект по имени – поиск файлов `*/<Имя>*.xml`, по синониму – поиск текста синонима в `*.xml`; код процедуры – "
    "поиск `Процедура <Имя>(` или `Функция <Имя>(` по модулю, затем чтение с найденной строки; кто вызывает процедуру – "
    "поиск её имени по `*.bsl`. Ищи узко (каталог объекта, тип файла): выгрузка большая.\n"
)


def sources_lines(data: dict) -> str:
    """Где код и XML конфигурации: каталог на диске или инструменты конфигурации glob, grep, read."""
    tree = Path(data["sources"]) if data.get("sources") else None
    roots = dump_roots(tree) if tree else []
    second = data.get("source_config")
    if roots and LOCAL:
        main_dir = roots[0]
        extensions = "".join(f"- расширение – `{r}`, внутри та же раскладка;\n" for r in roots[1:])
        script = f"python3 {SKILL_DIR / 'scripts' / 'cfg.py'} {tree / main_dir if main_dir else tree}"
        facts = f"python3 {SKILL_DIR / 'scripts' / 'executor.py'} run facts --repo {tree}"
        return (
            f"Конфигурация задачи – выгрузка конфигуратора на диске в каталоге `{tree}`, корень `{main_dir or './'}`:\n"
            f"{DUMP_LAYOUT.format(m=main_dir)}{extensions}"
            f"Инструментов конфигурации у тебя нет – всё по выгрузке. Метаданные – скриптом навыка `{script} <команда>` "
            f"(команды – в инструкции этапа, раздел 3.4), код и XML – встроенными Glob, Grep и Read. "
            f"Факты кода объекта (`object_facts`, если в `{tree}` подключён исполнитель): `{facts} --object <Тип.Имя> [--refresh]` "
            f"— за один кешируемый вызов отдаёт 6 видов фактов (`required`, `register`, `read`, `write`, `validation`, `movement` "
            f"с `path:line`, `procedure`, `field`, `value`, `conditions`, включая расширения); код выхода 4 = исполнитель не подключён, "
            f"работай по выгрузке без него. {CODE_RULES}"
            f"Адрес кода в тексте – путь от корня выгрузки без `{tree}/` и строки: "
            f"`{main_dir}Documents/<Имя>/Ext/ObjectModule.bsl:120-140`. Каталог на диске в тексте не упоминай.\n\n"
        )
    if roots:
        main_dir = roots[0]
        extensions = "".join(f"- расширение – `{r}`, внутри та же раскладка;\n" for r in roots[1:])
        text = (
            f"Исходники конфигурации `{data['config_name']}` лежат на диске в каталоге `{tree}` – выгрузка "
            f"конфигуратора, корень `{main_dir or './'}`:\n{DUMP_LAYOUT.format(m=main_dir)}{extensions}"
            f"Читай их встроенными Glob, Grep и Read. {CODE_RULES}"
            f"Адрес кода в тексте – путь от корня выгрузки без `{tree}/` и строки: "
            f"`{main_dir}Documents/<Имя>/Ext/ObjectModule.bsl:120-140`. Каталог на диске в тексте не упоминай.\n"
        )
        if second:
            text += (f"Конфигурации `{second}` на диске нет: её код и XML – инструментами конфигурации `glob`, `grep`, "
                     f"`read` с её config_name.\n")
        return text + "\n"
    return (
        "Исходников конфигурации на диске нет: код и XML выгрузки конфигуратора читай инструментами конфигурации "
        "`glob` (файлы по шаблону пути), `grep` (поиск по содержимому) и `read` (файл с нужных строк) с config_name "
        "задачи" + (f", а второй конфигурации – с `{second}`" if second else "") + ". Где навык пишет `Glob`, `Grep`, "
        "`Read` по исходникам на диске, – это они. Раскладка выгрузки (`<корень>` – как в путях выдачи, обычно `src/cf/`):\n"
        f"{DUMP_LAYOUT.format(m='<корень>')}{CODE_RULES}"
        "Адрес кода в тексте – путь файла, как его выдают эти инструменты, и строки: "
        "`src/cf/Documents/<Имя>/Ext/ObjectModule.bsl:120-140`.\n\n"
    )


def mode_lines(folder: Path, data: dict, stage: str) -> str:
    mode = data.get("mode") or "current"
    parts = []
    delta = SKILL_DIR / "modes" / mode / f"{MODE_FILE.get(stage, stage)}.md"
    if mode != "current" and delta.exists() and delta.read_text(encoding="utf-8").strip():
        parts.append(
            f"Режим требования: {mode}. Ниже инструкции этого режима для текущей задачи – они уточняют общий "
            f"навык, при расхождении верь им.\n\n=== НАЧАЛО ИНСТРУКЦИЙ РЕЖИМА ===\n"
            f"{delta.read_text(encoding='utf-8').strip()}\n=== КОНЕЦ ИНСТРУКЦИЙ РЕЖИМА ===\n\n"
        )
    config_map = folder / "CONFIG_MAP.md"
    if stage != "compare" and config_map.exists() and config_map.read_text(encoding="utf-8").strip():
        parts.append(
            f"Карта соответствия конфигураций: прочитай `{config_map}` – там по объектам требования записано, что "
            f"из этого есть в исходной конфигурации клиента, что там доработка, а чего нет вовсе.\n\n"
        )
    return "".join(parts)


def listing(folder: Path) -> str:
    names = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")
                   if p.is_file() and not p.relative_to(folder).as_posix().startswith("attachments/"))
    if not names:
        return ""
    shown = "\n".join(f"- {folder / name}" for name in names[:LISTING_LIMIT])
    tail = "" if len(names) <= LISTING_LIMIT else f"\n... и ещё {len(names) - LISTING_LIMIT} файлов"
    return f"Файлы задачи (папка `{folder}`, читай по прямому пути):\n{shown}{tail}\n\n"


def attachments(folder: Path) -> str:
    files = sorted(p for p in (folder / "attachments").glob("*") if p.is_file()) if (folder / "attachments").is_dir() else []
    if not files:
        return ""
    shown = "\n".join(f"- {p}" for p in files)
    return (
        "Вложения пользователя к требованию (транскрибация встречи, письмо, Excel, схема, скриншот формы) – "
        f"прочитай их до вызовов инструментов:\n{shown}\n\n"
    )


def memory(folder: Path) -> str:
    path = folder / "PROJECT_MEMORY.md"
    if path.exists() and path.read_text(encoding="utf-8").strip():
        return f"Учитывай принципы проекта: прочитай `{path}` и примени те, что относятся к этой задаче.\n\n"
    return ""


def prompt(folder: Path, stage: str) -> str:
    if stage not in STAGES or (LOCAL and stage not in LOCAL_STAGES):
        sys.exit(f"нет этапа {stage}: {', '.join(LOCAL_STAGES if LOCAL else STAGES)}")
    data = meta(folder)
    skill, ask = STAGES[stage]
    return (
        config_lines(data) + sources_lines(data) + mode_lines(folder, data, stage) + listing(folder) + attachments(folder) + memory(folder)
        + f"Папка задачи: `{folder}` – везде, где навык пишет `{{папка задачи}}`. Id задачи – `{folder.name}`.\n\n"
        + f"Инструкция этапа: `{SKILL_DIR / 'stages' / skill / 'SKILL.md'}` – прочитай её целиком и выполни. {ask}\n"
        + f"`<папка навыка 1c-tech-solution>` в инструкциях – `{SKILL_DIR}`; скилл `1c-...`, на который ссылается "
        + f"инструкция, – `{SKILL_DIR / 'stages'}/<имя>/SKILL.md`.\n"
    )


def render_variant(variant: dict) -> list[str]:
    blocks = [f"## {(variant.get('title') or '').strip()}"]
    parts = [part for part in (variant.get("parts") or []) if isinstance(part, dict)]
    if parts:
        bullets = [f"- {PART_MARKERS.get(str(part.get('type')), '')} {(part.get('text') or '').strip()}".strip()
                   for part in parts]
        blocks.append("### Части решения\n" + "\n".join(bullets))
    for heading, key in (("", "body_md"), ("### Плюсы", "pros_md"), ("### Минусы", "cons_md")):
        text = (variant.get(key) or "").strip()
        if text:
            blocks.append(f"{heading}\n{text}" if heading else text)
    return blocks


def render_draft(draft: dict) -> str:
    blocks = []
    if (title := (draft.get("title") or "").strip()):
        blocks.append(f"# Техническое решение: {title}")
    if (context := (draft.get("context_md") or "").strip()):
        blocks.append("## Контекст\n" + context)
    for variant in draft.get("variants") or []:
        if isinstance(variant, dict):
            blocks.extend(render_variant(variant))
    if (table := (draft.get("comparison_table") or "").strip()):
        blocks.append("## Сравнительная таблица\n" + table)
    return "\n\n".join(blocks).strip() + "\n"


def draft_of(folder: Path) -> dict:
    path = folder / "DRAFT.json"
    if not path.exists():
        sys.exit(f"{path}: решения ещё нет – сначала этап solve")
    return json.loads(path.read_text(encoding="utf-8"))


def render(folder: Path) -> None:
    content = render_draft(draft_of(folder))
    (folder / "SOLUTION.md").write_text(publish(content), encoding="utf-8")
    print(folder / "SOLUTION.md")


def select(folder: Path, number: int) -> None:
    draft = draft_of(folder)
    variants = draft.get("variants") or []
    if not 1 <= number <= len(variants):
        sys.exit(f"вариантов {len(variants)}: номер от 1 до {len(variants)}")
    draft["variants"] = [variants[number - 1]]
    draft["comparison_table"] = None
    draft["content"] = render_draft(draft)
    (folder / "DRAFT.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    hints_path = folder / "HINTS.json"
    if hints_path.exists():
        hints = json.loads(hints_path.read_text(encoding="utf-8"))
        if isinstance(hints, dict) and isinstance(hints.get("hints"), list):
            hints["hints"] = [{**hint, "variant_index": 0} for hint in hints["hints"]
                              if isinstance(hint, dict) and hint.get("variant_index") == number - 1]
            hints_path.write_text(json.dumps(hints, ensure_ascii=False, indent=2), encoding="utf-8")
    render(folder)


# Описание для бизнеса: проверка полей и сборка markdown – markdown, без Word и PDF.
BUSINESS_SECTIONS = (
    "Кратко", "Зачем это нужно", "Что изменится", "Как будет работать процесс", "Формы", "Что будет сделано",
    "Ограничения и риски", "Что нужно решить бизнесу", "Что не входит",
)
STEP_KINDS = ("start", "task", "decision", "end")
CHANGE_LABELS = {"new": "новое", "changed": "изменено", "same": "как раньше"}
MAX_FIELD = 2000
_KINDS = (
    r"Документ|Справочник|Регистр(?:Накопления|Сведений|Бухгалтерии|Расч[её]та)|Перечисление|Обработка|"
    r"Отч[её]т|ОбщийМодуль|ОбщаяФорма|ОбщийМакет|ПланВидовХарактеристик|ПланСч[её]тов|ПланОбмена|"
    r"БизнесПроцесс|Задача|Константа|ЖурналДокументов|ФункциональнаяОпция|ПодпискаНаСобытие|"
    r"РегламентноеЗадание|Роль|ХранилищеНастроек|Документы|Справочники|РегистрыСведений|РегистрыНакопления"
)
_CODE_NAME = r"[«\"`]?[A-Za-zА-ЯЁа-яё]*[a-zа-яё][A-ZА-ЯЁ]\w*"
JARGON = tuple(re.compile(pattern, re.IGNORECASE if ignore_case else 0) for pattern, ignore_case in (
    (rf"\b(?:{_KINDS})\.\w+", False),
    (r"\b[А-ЯЁ][а-яё]+(?:[А-ЯЁ][а-яё]+)+\b", False),
    (r"\bреквизит\w*", True),
    (r"\bтабличн\w*\s+част\w*", True),
    (r"\bрегистр\w*\s+(?:накоплени|сведени|бухгалтери|расч[её]т)\w*", True),
    (r"\bмодул[ьяюеи]\w*", True),
    (rf"\b(?:процедур|функци|запрос)\w*\s+{_CODE_NAME}", False),
    (r"\bрасширени\w*\s+конфигураци\w*", True),
    (r"\bфункциональн\w*\s+опци\w*", True),
    (r"\bподписк\w*\s+на\s+событи\w*", True),
    (r"\bрегламентн\w*\s+задани\w*", True),
    (r"\bметаданн\w*", True),
    (r"\bобработчик\w*", True),
    (r"\bформ\w*\s+элемента\b", True),
    (r"\b(?:РЛС|BSL|ВЫБРАТЬ)\b", False),
    (r"\b[\w-]+/[\w./-]+\.(?:bsl|xml|mdo|epf|erf)\b", True),
    (r"\b(?:gap|standard)\b", True),
    (r"\bgap-\d+", True),
    (r"\bРешени[ея]\s+\d\b", False),
    (r"\bверси[яиюей]\s+решения\b", True),
    (r"\bтрудо[её]мк\w*[^.\n]{0,40}?\d", True),
    (r"\b\d+(?:[.,]\d+)?\s*(?:час(?:а|ов)?|дн(?:я|ей)|день)\s+(?:работ|разработк|доработк|настройк)\w*", True),
    (r"\bчеловеко-?(?:час|дн|день)\w*", True),
))


def clean(value: object) -> str:
    if value is None:
        return ""
    text = humanize_text(strip(str(value))).strip()
    return text[:MAX_FIELD].rstrip() + "..." if len(text) > MAX_FIELD else text


def items(value: object) -> list:
    return [] if value is None else value if isinstance(value, list) else [value]


def strings(value: object) -> list[str]:
    texts = (clean(item.get("text") if isinstance(item, dict) else item) for item in items(value))
    return [text for text in texts if text]


def md(text: str) -> str:
    text = text.replace("\\", "\\\\").replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|")
    return re.sub(r"(?m)^(\s*)#", r"\1\\#", text.replace("![", "!\\["))


def md_line(text: str) -> str:
    return re.sub(r"\s*\n\s*", " ", md(text))


def plain(text: str) -> str:
    return text.replace("**", "")


def forms_index(folder: Path) -> list[dict]:
    try:
        data = json.loads((folder / "business_doc" / "input" / "forms" / "index.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and e.get("file") and e.get("form_id")] if isinstance(data, list) else []


def business_errors(doc: object) -> list[str]:
    if not isinstance(doc, dict):
        return ["ожидается объект"]
    errors = [f"поле {key} пустое" for key in ("title", "summary", "goal")
              if not isinstance(doc.get(key), str) or not clean(doc.get(key))]
    steps = doc.get("process", {}).get("steps") if isinstance(doc.get("process"), dict) else None
    if not isinstance(steps, list) or not steps:
        return errors + ["process.steps пуст"]
    seen: set[str] = set()
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            errors.append(f"process.steps[{i}]: ожидается объект")
            continue
        sid = step.get("id")
        if not isinstance(sid, str) or not sid.strip():
            errors.append(f"process.steps[{i}]: нет id")
        elif sid in seen:
            errors.append(f"process.steps: id {sid!r} повторяется")
        else:
            seen.add(sid)
        if step.get("kind") not in STEP_KINDS:
            errors.append(f"process.steps[{i}].kind: {step.get('kind')!r} не из {list(STEP_KINDS)}")
        if step.get("change") not in CHANGE_LABELS:
            errors.append(f"process.steps[{i}].change: {step.get('change')!r} не из {list(CHANGE_LABELS)}")
        if not clean(step.get("text")):
            errors.append(f"process.steps[{i}]: пустой text")
    return errors


def table(header: list[str], rows: list[list[str]]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    return "\n".join(lines + ["| " + " | ".join(md_line(cell) or " " for cell in row) + " |" for row in rows])


def business_md(doc: dict, index: list[dict], process_image: str | None) -> tuple[str, list[str]]:
    """Документ для согласования и все его тексты (для проверки слов, запрещённых навыком)."""
    texts: list[str] = []

    def say(text: str) -> str:
        texts.append(text)
        return text

    out = [f"# {md_line(say(plain(clean(doc['title']))))}",
           f"## {BUSINESS_SECTIONS[0]}", md(say(clean(doc["summary"]))),
           f"## {BUSINESS_SECTIONS[1]}", md(say(clean(doc["goal"]))), f"## {BUSINESS_SECTIONS[2]}"]
    rows = [[say(clean(change.get(key))) for key in ("area", "before", "after", "who")]
            for change in items(doc.get("changes")) if isinstance(change, dict)]
    rows = [row for row in rows if any(row)]
    out.append(table(["Где", "Было", "Станет", "Кого касается"], rows) if rows
               else "Заметных изменений в работе сотрудников нет.")

    process = doc["process"]
    titles = {}
    for entry in index:
        titles.setdefault(entry["form_id"], clean(entry.get("title")))
    out.append(f"## {BUSINESS_SECTIONS[3]}")
    if (process_title := plain(clean(process.get("title")))):
        out.append(f"### {md_line(say(process_title))}")
    out.append(f"![Схема процесса «как будет»]({process_image})" if process_image
               else "Схема процесса в требовании отсутствует.")
    steps = []
    for number, step in enumerate(process["steps"], start=1):
        text = say(clean(step.get("text")))
        text = {"start": f"Начало: {text}", "end": f"Итог: {text}"}.get(step["kind"], text)
        if isinstance(step.get("form_id"), str) and titles.get(step["form_id"]):
            text = f"{text} (форма «{plain(titles[step['form_id']])}»)"
        steps.append([str(number), say(clean(step.get("role"))), text, CHANGE_LABELS[step["change"]],
                      say(clean(step.get("note")))])
    out.append(table(["№", "Кто", "Что происходит", "Что меняется", "Примечание"], steps))
    if (notes := say(clean(process.get("notes")))):
        out.append(md(notes))

    if index:
        described = {form["form_id"]: form for form in items(doc.get("forms"))
                     if isinstance(form, dict) and isinstance(form.get("form_id"), str)}
        out.append(f"## {BUSINESS_SECTIONS[4]}")
        for form_id in dict.fromkeys(entry["form_id"] for entry in index):
            entries = [entry for entry in index if entry["form_id"] == form_id]
            desc = described.get(form_id) or {}
            title = say(clean(desc.get("title"))) or clean(entries[0].get("title")) or "Форма"
            out.append(f"### Форма «{md_line(plain(title))}»")
            for label, key in (("Где открывается", "where"), ("Зачем", "purpose")):
                if (text := say(clean(desc.get(key)))):
                    out.append(md(f"**{label}:** {text}"))
            for entry in entries:
                tab = clean(entry.get("tab_title"))
                caption = f"Форма «{plain(title)}», вкладка «{plain(tab)}»" if tab else f"Форма «{plain(title)}»"
                out.append(f"![{caption}](business_doc/input/{entry['file']})")
            elements = [[say(clean(e.get("name"))), clean(e.get("tab")), say(clean(e.get("what"))),
                         CHANGE_LABELS.get(e.get("change"), "")]
                        for e in items(desc.get("elements")) if isinstance(e, dict)]
            elements = [row for row in elements if row[0] or row[2]]
            if elements:
                out.append(table(["Элемент", "Вкладка", "Что это и как заполнять", "Что меняется"], elements))
            if (notes := say(clean(desc.get("notes")))):
                out.append(md(notes))

    scope = doc.get("scope") if isinstance(doc.get("scope"), dict) else {}
    setup, development = strings(scope.get("setup")), strings(scope.get("development"))
    texts += setup + development
    out.append(f"## {BUSINESS_SECTIONS[5]}")
    if setup:
        out += ["**Настройка без доработки**", "\n".join(f"- {md_line(item)}" for item in setup)]
    if development:
        out += ["**Доработка системы**", "\n".join(f"- {md_line(item)}" for item in development)]
    if not setup and not development:
        out.append("Состав работ в решении не указан.")

    limitations = strings(doc.get("limitations"))
    texts += limitations
    out.append(f"## {BUSINESS_SECTIONS[6]}")
    out.append("\n".join(f"- {md_line(item)}" for item in limitations) if limitations
               else "Существенных ограничений не выявлено.")

    decisions = []
    for item in items(doc.get("decisions_needed")):
        question, why = (clean(item.get("question")), clean(item.get("why"))) if isinstance(item, dict) else (clean(item), "")
        if question:
            texts += [question, why]
            decisions.append(f"**{question}** – {why}" if why else f"**{question}**")
    out.append(f"## {BUSINESS_SECTIONS[7]}")
    out.append("\n".join(f"{n}. {md_line(item)}" for n, item in enumerate(decisions, start=1)) if decisions
               else "Открытых вопросов нет.")

    out_of_scope = strings(doc.get("out_of_scope"))
    texts += out_of_scope
    out.append(f"## {BUSINESS_SECTIONS[8]}")
    out.append("\n".join(f"- {md_line(item)}" for item in out_of_scope) if out_of_scope
               else "Все пункты требования входят в решение.")
    return "\n\n".join(out) + "\n", texts


def jargon(texts: list[str]) -> list[str]:
    found: list[str] = []
    for text in texts:
        for rule in JARGON:
            for match in rule.finditer(text):
                sample = match.group(0).strip()[:60]
                if sample and sample not in found:
                    found.append(sample)
    return found


def business(folder: Path) -> None:
    source = folder / "business_doc" / "work" / "BUSINESS_DOC.json"
    if not source.exists():
        sys.exit(f"{source}: описания ещё нет – сначала этап business_doc")
    try:
        doc = json.loads(source.read_text(encoding="utf-8"))
    except ValueError as exc:
        sys.exit(f"{source}: не JSON – {exc}")
    if (errors := business_errors(doc)):
        sys.exit(f"{source}: этап не сделан –\n" + "\n".join(f"- {e}" for e in errors))
    index = forms_index(folder)
    known = {entry["form_id"] for entry in index}
    described = {form.get("form_id") for form in items(doc.get("forms")) if isinstance(form, dict)}
    warnings = [f"форма {form_id} описана, но её нет во входе" for form_id in described - known if form_id]
    warnings += [f"форма {form_id} из входа не описана" for form_id in dict.fromkeys(e["form_id"] for e in index)
                 if form_id not in described]
    image = folder / "business_doc" / "input" / "process.png"
    text, texts = business_md(doc, index, image.relative_to(folder).as_posix() if image.exists() else None)
    target = folder / "BUSINESS_DOC.md"
    target.write_text(text, encoding="utf-8")
    print(target)
    if (words := jargon(texts)):
        warnings.append("технические слова, которых навык не разрешает (перепиши языком бизнеса): " + "; ".join(words[:10]))
    for warning in warnings:
        print(f"! {warning}")


# Самопроверка решения: разведчики проверяют утверждения по зонам, правка – по их замечаниям, опровергнутое уходит.
CHECK_DIR = "selfcheck"
ZONE_MIN_CHARS = 6000
ZONE_TARGET_WEIGHT = 150
ZONE_MAX = 6
CLAIM_WEIGHT = 2.3
CHAR_WEIGHT = 39.5 / 1000
MAX_GAPS = 8
FIELD_TITLES = {"context_md": "Контекст", "body_md": "текст решения", "pros_md": "плюсы", "cons_md": "минусы",
                "comparison_table": "Сравнительная таблица"}
FENCE = re.compile(r"^[ \t]*(```|~~~)", re.M)
BLOCK_BREAK = re.compile(r"\n{2,}|\n(?=#{1,6} )")
CODE_ADDRESS = re.compile(r"\.bsl:\d+", re.I)


def normalized(text: str | None) -> str:
    return " ".join(strip(text or "").replace("**", "").replace("`", "").split())


def claims_of(content: str) -> list[dict]:
    """Закрытый список: предложение перед маркером [[src: ...]] со всеми его адресами, id A1, A2, ..."""
    claims: list[dict] = []
    for item in extract(content):
        if not item["claim"]:
            continue
        if claims and claims[-1]["text"] == item["claim"]:
            if item["address"] not in claims[-1]["addresses"]:
                claims[-1]["addresses"].append(item["address"])
            continue
        claims.append({"id": f"A{len(claims) + 1}", "text": item["claim"], "addresses": [item["address"]]})
    return claims


def draft_fields(draft: dict) -> list[tuple[str, str]]:
    fields = [(FIELD_TITLES["context_md"], draft.get("context_md") or "")]
    for n, variant in enumerate(v for v in draft.get("variants") or [] if isinstance(v, dict)):
        head = f"Вариант {n + 1}"
        for i, part in enumerate(p for p in variant.get("parts") or [] if isinstance(p, dict)):
            fields.append((f"{head}: часть решения {i + 1}", part.get("text") or ""))
        fields += [(f"{head}: {FIELD_TITLES[key]}", variant.get(key) or "") for key in ("body_md", "pros_md", "cons_md")]
    fields.append((FIELD_TITLES["comparison_table"], draft.get("comparison_table") or ""))
    return [(title, text) for title, text in fields if text.strip()]


def draft_blocks(draft: dict) -> list[tuple[str, str]]:
    """Поля решения по порядку; длинное поле – кусками по абзацам вне кода (текст решения – обычно одно поле)."""
    out: list[tuple[str, str]] = []
    for title, text in draft_fields(draft):
        if len(text) <= ZONE_MIN_CHARS:
            out.append((title, text))
            continue
        fences = [m.start() for m in FENCE.finditer(text)]
        start = 0
        for m in BLOCK_BREAK.finditer(text):
            inside = sum(1 for f in fences if f < m.start()) % 2 == 1
            if m.end() - start >= ZONE_MIN_CHARS // 4 and not inside:
                out.append((title, text[start:m.end()]))
                start = m.end()
        out.append((title, text[start:]))
    return out


def partition(weights: list[float], count: int) -> list[int]:
    """Границы count непрерывных групп с наименьшим весом самой тяжёлой."""
    def fits(cap: float) -> list[int] | None:
        bounds, acc, groups = [], 0.0, 1
        for i, w in enumerate(weights):
            if acc + w > cap and acc > 0:
                groups += 1
                if groups > count:
                    return None
                bounds.append(i)
                acc = 0.0
            acc += w
        return bounds
    lo, hi = max(weights, default=0.0), sum(weights)
    for _ in range(40):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if fits(mid) is None else (lo, mid)
    return fits(hi) or []


def zones_of(claims: list[dict], draft: dict, cap: int) -> list[dict]:
    """Зоны разведчиков: куски решения по порядку так, чтобы сравнять работу – утверждения плюс текст."""
    blocks = draft_blocks(draft)
    texts = [normalized(text) for _, text in blocks]
    home = [next((i for i, text in enumerate(texts) if normalized(c["text"]) and normalized(c["text"]) in text), 0)
            for c in claims]
    weights = [CLAIM_WEIGHT * home.count(i) + CHAR_WEIGHT * max(1, len(text)) for i, (_, text) in enumerate(blocks)]
    total = sum(len(text) for _, text in blocks)
    count = 1 if total < ZONE_MIN_CHARS else max(1, min(cap, ZONE_MAX, round(sum(weights) / ZONE_TARGET_WEIGHT) or 1))
    bounds = partition(weights, count) if count > 1 else []
    index = [sum(1 for b in bounds if b <= i) for i in range(len(blocks))]
    zones = [{"zone": i + 1, "blocks": [], "claims": []} for i in range(len(bounds) + 1)]
    for i, block in enumerate(blocks):
        zones[index[i]]["blocks"].append(block)
    for claim, block in zip(claims, home):
        zones[index[block] if blocks else 0]["claims"].append(claim)
    return [zone for zone in zones if zone["blocks"] or zone["claims"]]


def zone_text(zone: dict) -> str:
    out: list[str] = []
    previous = None
    for title, text in zone["blocks"]:
        if title == previous:
            out[-1] += "\n\n" + text.strip()
        else:
            out.append(f"### {title}\n{text.strip()}")
            previous = title
    return "\n\n".join(out)


def check_mode_lines(folder: Path, data: dict) -> str:
    mode = data.get("mode") or "current"
    delta = SKILL_DIR / "modes" / mode / "selfcheck.md"
    text = ""
    if mode != "current" and delta.exists() and delta.read_text(encoding="utf-8").strip():
        text += (f"Режим требования: {mode}. Инструкции режима для самопроверки уточняют общие, при расхождении верь им."
                 f"\n\n=== НАЧАЛО ИНСТРУКЦИЙ РЕЖИМА ===\n{delta.read_text(encoding='utf-8').strip()}\n"
                 f"=== КОНЕЦ ИНСТРУКЦИЙ РЕЖИМА ===\n\n")
    config_map = folder / "CONFIG_MAP.md"
    if config_map.exists() and config_map.read_text(encoding="utf-8").strip():
        text += f"Карта соответствия конфигураций – `{config_map}`.\n\n"
    return text


def selfcheck(folder: Path, cap: int) -> None:
    draft = draft_of(folder)
    if not draft.get("variants"):
        sys.exit(f"{folder / 'DRAFT.json'}: вариантов нет – проверять нечего")
    content = render_draft(draft)
    claims = claims_of(content)
    check = folder / CHECK_DIR
    if check.exists():
        for old in check.glob("*"):
            if old.is_file():
                old.unlink()
    check.mkdir(exist_ok=True)
    (check / "DRAFT_BEFORE.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    data = meta(folder)
    template = (SKILL_DIR / "selfcheck" / "scout.md").read_text(encoding="utf-8")
    zones = zones_of(claims, draft, cap)
    for zone in zones:
        scout_file = f"{CHECK_DIR}/SCOUT-{zone['zone']}.json"
        body = (template.replace("{папка задачи}", str(folder)).replace("{id задачи}", folder.name)
                .replace("{scout_file}", scout_file).rstrip())
        listed = [{k: v for k, v in c.items() if k in ("id", "text", "addresses")} for c in zone["claims"]]
        prompt_text = (
            config_lines(data) + sources_lines(data) + check_mode_lines(folder, data) + body
            + "\n\n=== СПИСОК УТВЕРЖДЕНИЙ (закрытый) ===\n"
            + json.dumps({"claims": listed}, ensure_ascii=False, indent=1)
            + "\n=== ТВОЯ ЗОНА (разделы решения, по которым ты ищешь утверждения без адреса) ===\n" + zone_text(zone)
            + "\n=== ПОЛНЫЙ ТЕКСТ РЕШЕНИЯ (для контекста и противоречий) ===\n" + content.strip()
            + "\n=== КОНЕЦ ТЕКСТА РЕШЕНИЯ ===\n"
        )
        (check / f"scout-{zone['zone']}.md").write_text(prompt_text, encoding="utf-8")
    (check / "ZONES.json").write_text(json.dumps(
        {"claims": claims, "zones": [{"zone": z["zone"], "claims": [c["id"] for c in z["claims"]]} for z in zones]},
        ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"утверждений с адресом {len(claims)}, зон {len(zones)}")
    for zone in zones:
        number = zone["zone"]
        print(f"- разведчик {number}: задание {check / f'scout-{number}.md'} → {check / f'SCOUT-{number}.json'}")


def quote_ok(data: dict, evidence: list) -> bool | None:
    """Цитаты разведчика есть в файлах выгрузки на диске; без выгрузки – не проверить (None)."""
    if not data.get("sources"):
        return None
    tree = Path(data["sources"])
    for item in evidence:
        address, quote = str(item.get("address") or ""), normalized(str(item.get("quote") or ""))
        path = tree / re.sub(r":[\d\-,]+$", "", address)
        if not quote or not path.is_file():
            continue
        if quote not in normalized(path.read_text(encoding="utf-8-sig", errors="replace")):
            return False
    return True


def evidence_list(raw: object) -> list[dict]:
    return [e for e in raw if isinstance(e, dict) and e.get("address")] if isinstance(raw, list) else []


def findings(folder: Path) -> None:
    check = folder / CHECK_DIR
    try:
        plan = json.loads((check / "ZONES.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        sys.exit(f"{check / 'ZONES.json'}: самопроверка не начата – сначала task.py selfcheck")
    data = meta(folder)
    claims = {c["id"]: c for c in plan["claims"]}
    items: list[dict] = []
    unchecked: list[str] = []
    missing_zones: list[int] = []
    gaps: list[dict] = []

    def add(action: str, **fields: object) -> None:
        items.append({"id": f"F{len(items) + 1}", "action": action,
                      **{k: v for k, v in fields.items() if v not in (None, "", [])}})

    for zone in plan["zones"]:
        path = check / f"SCOUT-{zone['zone']}.json"
        try:
            scout = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            missing_zones.append(zone["zone"])
            continue
        verdicts = {v.get("id"): v for v in scout.get("verdicts") or [] if isinstance(v, dict)}
        for cid in zone["claims"]:
            verdict, claim = verdicts.get(cid), claims[cid]
            if verdict is None:
                unchecked.append(cid)
                continue
            status, evidence = verdict.get("status"), evidence_list(verdict.get("evidence"))
            common = {"text": claim["text"], "addresses": claim["addresses"], "problem": verdict.get("problem"),
                      "correction": verdict.get("correction"), "evidence": evidence}
            if status == "refuted":
                add("rewrite_or_drop", **common)
            elif status == "source_refuted":
                add("rewrite_by_map", **common)
            elif verdict.get("address_resolves") is False and status in ("confirmed", "unverifiable"):
                add("fix_address", **common)
            elif status == "confirmed" and verdict.get("kind") == "behavior" and not (
                    any(CODE_ADDRESS.search(a) for a in claim["addresses"])
                    or any(CODE_ADDRESS.search(str(e["address"])) for e in evidence)):
                add("ground_behavior", **common)
        for item in scout.get("unaddressed") or []:
            if not isinstance(item, dict) or not item.get("text"):
                continue
            status, evidence = item.get("status"), evidence_list(item.get("evidence"))
            common = {"text": item["text"], "problem": item.get("problem"), "correction": item.get("correction"),
                      "evidence": evidence}
            if status == "refuted":
                add("rewrite_or_drop", **common)
            elif status == "source_refuted":
                add("rewrite_by_map", **common)
            elif status == "unverifiable":
                add("mark_assumption", **common)
            elif status == "confirmed" and evidence and quote_ok(data, evidence) is not False:
                add("add_marker", **common)
        gaps += [g for g in scout.get("gaps") or [] if isinstance(g, dict) and g.get("missing") and g.get("after")
                 and evidence_list(g.get("evidence")) and quote_ok(data, evidence_list(g["evidence"])) is not False]
    for gap in gaps[:MAX_GAPS]:
        after = str(gap["after"])
        add("add_fact", text=claims[after]["text"] if after in claims else after, missing=gap["missing"],
            evidence=evidence_list(gap["evidence"]))
    (check / "FINDINGS.json").write_text(json.dumps({"findings": items}, ensure_ascii=False, indent=2), encoding="utf-8")
    counts: dict[str, int] = {}
    for item in items:
        counts[item["action"]] = counts.get(item["action"], 0) + 1
    print(f"{check / 'FINDINGS.json'}: замечаний {len(items)}" + (f" ({', '.join(f'{k} {v}' for k, v in counts.items())})" if counts else ""))
    if missing_zones:
        print(f"! зоны без результата разведчика: {', '.join(map(str, missing_zones))} – запусти их снова")
    if unchecked:
        print(f"! без вердикта: {', '.join(unchecked)} – разведчик пропустил пункты закрытого списка")


def verify(folder: Path) -> None:
    check = folder / CHECK_DIR
    try:
        items = json.loads((check / "FINDINGS.json").read_text(encoding="utf-8"))["findings"]
    except (OSError, ValueError, KeyError):
        sys.exit(f"{check / 'FINDINGS.json'}: замечаний нет – сначала task.py findings")
    draft = draft_of(folder)
    content = normalized(render_draft(draft))
    remaining = [item for item in items if item["action"] in ("rewrite_or_drop", "rewrite_by_map")
                 and normalized(item["text"]) and normalized(item["text"]) in content]
    if "content" in draft:
        draft["content"] = render_draft(draft)
        (folder / "DRAFT.json").write_text(json.dumps(draft, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {"findings": len(items), "refuted": sum(item["action"] in ("rewrite_or_drop", "rewrite_by_map") for item in items),
              "refuted_left": [item["id"] for item in remaining]}
    (check / "REPORT.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if remaining:
        sys.exit("опровергнутое осталось в решении – исправь или убери в каждом месте:\n"
                 + "\n".join(f"- {item['id']}: {item['text']}" for item in remaining))
    render(folder)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init")
    p.add_argument("folder", type=Path)
    hide = {"help": argparse.SUPPRESS} if LOCAL else {}
    p.add_argument("--repository", required=not LOCAL, **hide)
    p.add_argument("--title", required=True)
    p.add_argument("--requirement", required=True)
    p.add_argument("--mode", choices=("current", "simple") if LOCAL else MODES, default="current")
    p.add_argument("--source-repository", **hide)
    p.add_argument("--sources", type=Path)
    p = sub.add_parser("prompt")
    p.add_argument("folder", type=Path)
    p.add_argument("stage")
    p = sub.add_parser("select")
    p.add_argument("folder", type=Path)
    p.add_argument("number", type=int)
    p = sub.add_parser("render")
    p.add_argument("folder", type=Path)
    if not LOCAL:
        p = sub.add_parser("business")
        p.add_argument("folder", type=Path)
    p = sub.add_parser("selfcheck")
    p.add_argument("folder", type=Path)
    p.add_argument("--zones", type=int, default=ZONE_MAX)
    for name in ("findings", "verify"):
        p = sub.add_parser(name)
        p.add_argument("folder", type=Path)
    p = sub.add_parser("public")
    p.add_argument("file", type=Path)
    p.add_argument("--out", type=Path)
    args = parser.parse_args()
    if args.command == "init":
        init(args.folder.resolve(), args.repository, args.title, args.requirement, args.mode, args.source_repository,
             args.sources.resolve() if args.sources else None)
    elif args.command == "prompt":
        print(prompt(args.folder.resolve(), args.stage), end="")
    elif args.command == "select":
        select(args.folder.resolve(), args.number)
    elif args.command == "render":
        render(args.folder.resolve())
    elif args.command == "business":
        business(args.folder.resolve())
    elif args.command == "selfcheck":
        selfcheck(args.folder.resolve(), args.zones)
    elif args.command == "findings":
        findings(args.folder.resolve())
    elif args.command == "verify":
        verify(args.folder.resolve())
    else:
        text = publish(args.file.read_text(encoding="utf-8"))
        if args.out:
            args.out.write_text(text, encoding="utf-8")
        else:
            print(text, end="")


if __name__ == "__main__":
    main()
