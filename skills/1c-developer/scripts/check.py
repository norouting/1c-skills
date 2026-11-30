# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Проверка правки выгрузки конфигурации 1С без платформы: то, на чём 1С не загрузит конфигурацию или расширение,
не скомпилирует модуль или молча потеряет обработчик.

python3 check.py <корень выгрузки> --git <база>          правка ветки: файлы, изменённые от <база> (main, develop,
                                                        коммит), вместе с незакоммиченными
python3 check.py <корень выгрузки> <файл> [<файл> ...]   указанные файлы (пути от корня выгрузки или рабочей папки)
    [--main <корень основной конфигурации>]             у расширения: где искать заимствованные объекты

Проверяет: XML читается; уникальные имена реквизитов и uuid; новые объекты есть в Configuration.xml, а записи
Configuration.xml – файлами; типы, движения, ввод на основании и состав ссылаются на существующие объекты;
обработчики событий и команд формы и подписок есть в модулях; парность Процедура/КонецПроцедуры, #Область,
#Если, #Вставка, #Удаление; аннотации расширения – только &Перед, &После, &Вместо, &ИзменениеИКонтроль, и &Перед и
&После – не над функцией. В изменённых строках кода: вызов ОбщийМодуль.Метод( – метод есть и экспортный; менеджер
Справочники.Имя, Документы.Имя, РегистрыСведений.Имя... – объект есть; Перечисления.Имя.Значение,
ПредопределенноеЗначение("...") и ЗНАЧЕНИЕ(...) в запросах – значение перечисления или предопределённый элемент есть.
Это не компиляция платформой: что проверка не видит (типы выражений, запросы целиком, логика), проверяется в базе.
Нужен Python 3.9+ и git для --git.
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cfg import DIRS, MD, PROC, PROC_END, REF_KIND, XR, Dump, DumpError, text  # noqa: E402

LF = "{http://v8.1c.ru/8.3/xcf/logform}"
DIR_KIND = {v: k for k, v in DIRS.items()}
DIRECTIVES = {"насервере", "наклиенте", "насерверебезконтекста", "наклиентенасервере", "наклиентенасерверебезконтекста",
              "atserver", "atclient", "atservernocontext", "atclientatserver", "atclientatservernocontext"}
HOOKS = {"перед", "после", "вместо", "изменениеиконтроль", "before", "after", "around", "changeandvalidate"}
PAIRS = (("#область", "#конецобласти"), ("#если", "#конецесли"), ("#вставка", "#конецвставки"),
         ("#удаление", "#конецудаления"), ("#region", "#endregion"), ("#if", "#endif"))
CALL = re.compile(r"(?<![\wА-Яа-яЁё.])([\wА-Яа-яЁё]+)\.([\wА-Яа-яЁё]+)\s*\(")
W = r"[\wА-Яа-яЁё]"
# менеджеры объектов в коде: Справочники.Имя -> Catalog
MANAGERS = {
    "Справочники": "Catalog", "Документы": "Document", "Перечисления": "Enum", "РегистрыСведений": "InformationRegister",
    "РегистрыНакопления": "AccumulationRegister", "РегистрыБухгалтерии": "AccountingRegister",
    "РегистрыРасчета": "CalculationRegister", "ПланыВидовХарактеристик": "ChartOfCharacteristicTypes",
    "ПланыСчетов": "ChartOfAccounts", "ПланыВидовРасчета": "ChartOfCalculationTypes", "ПланыОбмена": "ExchangePlan",
    "БизнесПроцессы": "BusinessProcess", "Задачи": "Task", "Обработки": "DataProcessor", "Отчеты": "Report",
    "Константы": "Constant", "ЖурналыДокументов": "DocumentJournal", "ХранилищаНастроек": "SettingsStorage",
    "Catalogs": "Catalog", "Documents": "Document", "Enums": "Enum", "InformationRegisters": "InformationRegister",
    "AccumulationRegisters": "AccumulationRegister", "AccountingRegisters": "AccountingRegister",
    "ChartsOfCharacteristicTypes": "ChartOfCharacteristicTypes", "ChartsOfAccounts": "ChartOfAccounts",
    "ExchangePlans": "ExchangePlan", "BusinessProcesses": "BusinessProcess", "Tasks": "Task",
    "DataProcessors": "DataProcessor", "Reports": "Report", "Constants": "Constant",
}
MANAGER_REF = re.compile(rf"(?<!{W}|\.)({'|'.join(MANAGERS)})\.({W}+)(?:\.({W}+))?(\s*\()?")
# ПредопределенноеЗначение("Перечисление.Имя.Значение") и ЗНАЧЕНИЕ(Справочник.Имя.Элемент) в тексте запроса
PREDEFINED_REF = re.compile(rf"(?:ПредопределенноеЗначение|PredefinedValue)\(\s*\"({W}+)\.({W}+)\.({W}+)\"\s*\)"
                            rf"|(?<!{W})(?:ЗНАЧЕНИЕ|VALUE)\(\s*({W}+)\.({W}+)\.({W}+)\s*\)", re.I)
# виды с предопределёнными: ед. число в запросах и ПредопределенноеЗначение -> вид
PREDEFINED_KINDS = {"перечисление": "Enum", "справочник": "Catalog", "планвидовхарактеристик": "ChartOfCharacteristicTypes",
                    "плансчетов": "ChartOfAccounts", "планвидоврасчета": "ChartOfCalculationTypes",
                    "enum": "Enum", "catalog": "Catalog", "chartofcharacteristictypes": "ChartOfCharacteristicTypes",
                    "chartofaccounts": "ChartOfAccounts", "chartofcalculationtypes": "ChartOfCalculationTypes"}
EMPTY_REF = {"пустаяссылка", "emptyref"}


class Checker:
    def __init__(self, dump: Dump, main: Dump | None) -> None:
        self.d, self.main = dump, main
        self.problems: list[str] = []
        self.names = {f"{k}.{n}" for k, n in dump.children()}
        if main:
            self.names |= {f"{k}.{n}" for k, n in main.children()}
        self.lower = {n.lower(): n for n in self.names}  # 1С не различает регистр имён
        self._procs: dict[Path, dict[str, bool]] = {}
        self._values: dict[str, set[str] | None] = {}

    def say(self, path: Path | str, message: str) -> None:
        where = self.d.rel(path) if isinstance(path, Path) else path
        self.problems.append(f"{where}: {message}")

    def exists(self, full: str) -> bool:
        kind = full.split(".", 1)[0]
        return full in self.names or full.lower() in self.lower or kind not in DIRS

    def procs(self, module: Path) -> dict[str, bool]:
        """Процедуры модуля: имя (в нижнем регистре) -> экспортная."""
        if module not in self._procs:
            out: dict[str, bool] = {}
            if module.is_file():
                lines = module.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                for number, line in enumerate(lines):
                    m = PROC.match(line)
                    if m:
                        # параметры на нескольких строках: «Экспорт» – после закрывающей скобки
                        tail, k = line[line.find("(") + 1:], number
                        while ")" not in tail.split("//", 1)[0] and k + 1 < len(lines) and k - number < 40:
                            k += 1
                            tail = lines[k]
                        after = tail.split("//", 1)[0].rsplit(")", 1)[-1]
                        out[m.group(2).lower()] = bool(re.search(r"\bЭкспорт\b|\bExport\b", after, re.I))
            self._procs[module] = out
        return self._procs[module]

    def common_module(self, name: str) -> Path | None:
        """Модуль общего модуля; нет объекта – None, объект без файла модуля (не выгружен) – тоже None:
        проверить нечем, это не ошибка правки."""
        for d in (self.d, self.main):
            if d is None:
                continue
            p = d.root / "CommonModules" / name / "Ext" / "Module.bsl"
            if p.is_file():
                return p
        return None

    def module_declared(self, name: str) -> bool:
        return any(d is not None and (d.root / "CommonModules" / f"{name}.xml").is_file() for d in (self.d, self.main))

    def values(self, kind: str, name: str) -> set[str] | None:
        """Значения перечисления или имена предопределённых элементов (в нижнем регистре); None – проверить нечем
        (объекта в выгрузке нет: заимствованный без основной конфигурации, выгрузка неполная)."""
        key = self.lower.get(f"{kind}.{name}".lower(), f"{kind}.{name}")
        name = key.split(".", 1)[1]
        if key not in self._values:
            found: set[str] | None = None
            for d in (self.d, self.main):
                if d is None:
                    continue
                xml = d.root / DIRS[kind] / f"{name}.xml"
                if not xml.is_file():
                    continue
                raw = xml.read_text(encoding="utf-8-sig", errors="replace")
                if "<ObjectBelonging>Adopted</ObjectBelonging>" in raw and d is self.d and self.main is None:
                    continue  # заимствованный в расширение: состав – в основной конфигурации
                names: set[str] = set()
                if kind == "Enum":
                    names = {n.lower() for n in re.findall(r"<EnumValue[^>]*>\s*<Properties>\s*<Name>([^<]+)</Name>",
                                                           raw)}
                else:
                    # нет Predefined.xml – проверить нечем: выгрузка бывает неполной, без каталогов Ext
                    pre = d.root / DIRS[kind] / name / "Ext" / "Predefined.xml"
                    if not pre.is_file():
                        continue
                    names = {n.lower() for n in re.findall(r"<Name>([^<]+)</Name>",
                                                           pre.read_text(encoding="utf-8-sig", errors="replace"))}
                found = (found or set()) | names
            self._values[key] = found
        return self._values[key]

    def check_value(self, path: Path, number: int, kind: str, name: str, value: str, shown: str) -> None:
        if not self.exists(f"{kind}.{name}"):
            self.say(path, f"строка {number}: {shown} – объекта {kind}.{name} нет в конфигурации")
            return
        if value.lower() in EMPTY_REF:
            return
        known = self.values(kind, name)
        if known is not None and value.lower() not in known:
            what = "значения" if kind == "Enum" else "предопределённого элемента"
            self.say(path, f"строка {number}: {shown} – {what} {value} у {kind}.{name} нет")

    def check_refs(self, path: Path, number: int, code: str, local: set[str]) -> None:
        """Менеджеры объектов, значения перечислений и предопределённые элементы в строке кода."""
        if not code.lstrip().startswith("|"):  # текст запроса в строке – только ЗНАЧЕНИЕ() ниже
            bare = re.sub(r'"[^"\n]*"?', '""', code)
            for manager, name, value, call in MANAGER_REF.findall(bare):
                if manager.lower() in local:
                    continue  # переменная модуля с тем же именем
                kind = MANAGERS[manager]
                if call and not value:
                    continue  # метод коллекции менеджеров: Документы.ТипВсеСсылки()
                if not self.exists(f"{kind}.{name}"):
                    self.say(path, f"строка {number}: {manager}.{name} – объекта {kind}.{name} нет в конфигурации")
                elif kind == "Enum" and value and not call:
                    self.check_value(path, number, kind, name, value, f"{manager}.{name}.{value}")
        for m in PREDEFINED_REF.finditer(code):
            kind_word, name, value = (m.group(1), m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5),
                                                                                                m.group(6))
            kind = PREDEFINED_KINDS.get(kind_word.lower())
            if kind:
                self.check_value(path, number, kind, name, value, m.group(0).strip())

    # --- XML
    def check_xml(self, path: Path) -> None:
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError as exc:
            self.say(path, f"XML не читается: {exc}")
            return
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        uuids = re.findall(r'uuid="([0-9a-fA-F-]{36})"', raw)
        dup = sorted({u for u in uuids if uuids.count(u) > 1})
        if dup:
            self.say(path, f"uuid повторяется в файле: {', '.join(dup[:5])} – у каждого объекта, реквизита и "
                           "табличной части свой новый uuid")
        if path.name == "Form.xml":
            self.check_form(path, root)
            return
        if path.name == "Configuration.xml" and path.parent == self.d.root:
            self.check_configuration(root)
            return
        if path.name == "Rights.xml":
            for name in re.findall(r"<object>\s*<name>([^<]+)</name>", raw):
                top = ".".join(name.split(".")[:2])
                if not self.exists(top):
                    self.say(path, f"права на {name}: объекта {top} нет")
            return
        node = next(iter(root), None)
        if node is None or root.tag != f"{MD}MetaDataObject":
            return
        kind = node.tag.split("}")[-1]
        props = node.find(f"{MD}Properties")
        name = text(props.find(f"{MD}Name")) if props is not None else ""
        if kind in DIRS and path.parent.name == DIRS[kind] and path.parent.parent == self.d.root:
            if name != path.stem:
                self.say(path, f"имя в файле «{name}» не совпадает с именем файла «{path.stem}»")
            if f"{kind}.{path.stem}" not in {f"{k}.{n}" for k, n in self.d.children()}:
                self.say(path, f"объекта {kind}.{path.stem} нет в <ChildObjects> Configuration.xml – 1С его не "
                               "загрузит")
        for t in re.findall(r"cfg:([A-Za-z]+)\.([\wА-Яа-яЁё]+)", raw):
            kind_ref = REF_KIND.get(t[0]) or (t[0][:-6] if t[0].endswith("Object") else None)
            if kind_ref and not self.exists(f"{kind_ref}.{t[1]}"):
                self.say(path, f"тип {t[0]}.{t[1]}: объекта {kind_ref}.{t[1]} нет в конфигурации")
        for item in node.iter(f"{XR}Item"):
            ref = text(item)
            top = ".".join(ref.split(".")[:2])
            if "." in ref and ref.split(".")[0] in DIRS and not self.exists(top):
                self.say(path, f"ссылка на {ref}: объекта {top} нет в конфигурации")
        children = node.find(f"{MD}ChildObjects")
        if children is not None:
            self.unique_names(path, children, "")
            for ts in children.findall(f"{MD}TabularSection"):
                tsp = ts.find(f"{MD}Properties")
                self.unique_names(path, ts.find(f"{MD}ChildObjects"), f"табличная часть {text(tsp.find(f'{MD}Name'))}: "
                                  if tsp is not None else "")
            folder = path.parent / path.stem
            for f in children.findall(f"{MD}Form"):
                form = folder / "Forms" / text(f) / "Ext" / "Form.xml"
                if not form.is_file() and not (folder / "Forms" / f"{text(f)}.xml").is_file():
                    self.say(path, f"форма {text(f)} объявлена, а файла {self.d.rel(form)} нет")
        if kind == "EventSubscription" and props is not None:
            self.check_handler(path, text(props.find(f"{MD}Handler")), "обработчик подписки")
        if kind == "ScheduledJob" and props is not None:
            self.check_handler(path, text(props.find(f"{MD}MethodName")), "метод регламентного задания")

    def unique_names(self, path: Path, container: ET.Element | None, prefix: str) -> None:
        if container is None:
            return
        seen: dict[str, int] = {}
        for el in container:
            p = el.find(f"{MD}Properties")
            n = text(p.find(f"{MD}Name")) if p is not None else ""
            if n:
                seen[n.lower()] = seen.get(n.lower(), 0) + 1
        dup = [n for n, c in seen.items() if c > 1]
        if dup:
            self.say(path, f"{prefix}имя повторяется: {', '.join(dup)}")

    def check_handler(self, path: Path, handler: str, what: str) -> None:
        parts = handler.split(".")
        if len(parts) != 3 or parts[0] != "CommonModule":
            return
        module = self.common_module(parts[1])
        if module is None:
            if not self.module_declared(parts[1]):
                self.say(path, f"{what} {handler}: общего модуля {parts[1]} нет")
            return
        found = self.procs(module).get(parts[2].lower())
        if found is None:
            self.say(path, f"{what} {handler}: процедуры {parts[2]} в модуле нет")
        elif not found:
            self.say(path, f"{what} {handler}: процедура {parts[2]} не экспортная")

    def check_configuration(self, root: ET.Element) -> None:
        children = root.find(f"{MD}Configuration/{MD}ChildObjects")
        for child in children if children is not None else []:
            kind = child.tag.split("}")[-1]
            if kind in DIRS and kind not in ("Language",):
                file = self.d.root / DIRS[kind] / f"{text(child)}.xml"
                if not file.is_file():
                    self.say("Configuration.xml", f"{kind}.{text(child)} в составе, а файла {self.d.rel(file)} нет")

    def check_form(self, path: Path, root: ET.Element) -> None:
        module = path.parent / "Form" / "Module.bsl"
        known = self.procs(module)
        handlers: list[tuple[str, str]] = []
        for e in root.iter(f"{LF}Event"):
            handlers.append((text(e), f"событие {e.get('name')}"))
        for c in root.iter(f"{LF}Command"):
            action = text(c.find(f"{LF}Action"))
            if action:
                handlers.append((action, f"команда {c.get('name')}"))
        for name, what in handlers:
            if name and name.lower() not in known:
                self.say(path, f"{what}: обработчика {name} нет в модуле формы – событие не сработает, "
                               "форма не откроется")
        ids: dict[str, int] = {}
        for el in root.iter():
            i = el.get("id")
            if i is not None and el.get("name") is not None and el.tag.split("}")[-1] not in ("Attribute", "Command",
                                                                                               "Column", "Parameter"):
                ids[i] = ids.get(i, 0) + 1
        dup = sorted(i for i, c in ids.items() if c > 1)
        if dup:
            self.say(path, f"id элементов формы повторяются: {', '.join(dup[:8])}")

    # --- BSL
    def check_bsl(self, path: Path, changed_lines: set[int] | None) -> None:
        source = path.read_text(encoding="utf-8-sig", errors="replace")
        lines = source.splitlines()
        stack: list[tuple[str, int]] = []
        open_proc = 0
        hook = 0  # строка аннотации &Перед/&После, ждущей своё объявление
        # имена менеджеров, занятые переменными и параметрами модуля: «Документы = ...», «Перем Задачи»
        local = {w.lower() for w in MANAGERS
                 if re.search(rf"(?<!{W}|\.){w}\s*=(?!=)|\bПерем\b[^;]*(?<!{W}){w}(?!{W})|"
                              rf"(?:Процедура|Функция|Procedure|Function)\s+{W}+\s*\([^)]*(?<!{W}){w}(?!{W})",
                              source, re.I)}
        for number, raw in enumerate(lines, 1):
            line = raw.split("//", 1)[0].strip() if '"' not in raw else raw.strip()
            low = line.lower()
            if PROC.match(raw):
                if hook and PROC.match(raw).group(1).lower() in ("функция", "function"):
                    self.say(path, f"строка {hook}: &Перед и &После – только над процедурой; функцию расширения "
                                   "перехватывают &Вместо (с ПродолжитьВызов) или &ИзменениеИКонтроль")
                hook = 0
                if open_proc:
                    self.say(path, f"строка {number}: новая процедура, а процедура со строки {open_proc} не закрыта")
                open_proc = number
            elif PROC_END.match(raw):
                if not open_proc:
                    self.say(path, f"строка {number}: конец процедуры без начала")
                open_proc = 0
            for start, end in PAIRS:
                if low.startswith(start) and not low.startswith(end) and (len(low) == len(start)
                                                                          or not low[len(start)].isalpha()):
                    stack.append((start, number))
                elif low.startswith(end):
                    if stack and stack[-1][0] == start:
                        stack.pop()
                    else:
                        self.say(path, f"строка {number}: {line.split()[0]} без пары")
            if low.startswith("&"):
                word = re.sub(r"[^\wа-яё]", "", low.split("(")[0])
                if word in ("перед", "после", "before", "after"):
                    hook = number
                if "(" in low and word not in HOOKS:
                    self.say(path, f"строка {number}: аннотации {line.split('(')[0]} нет в платформе – только "
                                   "&Перед, &После, &Вместо (обернуть вызов – &Вместо с ПродолжитьВызов), "
                                   "&ИзменениеИКонтроль")
                elif "(" not in low and word not in DIRECTIVES:
                    self.say(path, f"строка {number}: директивы {line} нет в платформе")
            if changed_lines is None or number in changed_lines:
                code = raw.split("//", 1)[0] if '"' not in raw else re.sub(r'//[^"]*$', "", raw)
                self.check_refs(path, number, code, local)
                # вызовы – вне строк: текст для Выполнить() и запросы не компилируются
                bare = "" if code.lstrip().startswith("|") else re.sub(r'"[^"\n]*"?', '""', code)
                for module, method in CALL.findall(bare):
                    target = self.common_module(module)
                    if target is None or target == path:
                        continue
                    found = self.procs(target).get(method.lower())
                    if found is None:
                        self.say(path, f"строка {number}: {module}.{method}( – метода {method} в общем модуле "
                                       f"{module} нет")
                    elif not found:
                        self.say(path, f"строка {number}: {module}.{method}( – метод не экспортный, снаружи модуля "
                                       "его не вызвать")
        if open_proc:
            self.say(path, f"процедура со строки {open_proc} не закрыта")
        for start, number in stack:
            self.say(path, f"строка {number}: {start} не закрыт")


def git_changes(root: Path, base: str) -> dict[Path, set[int] | None]:
    """Изменённые от base файлы (с незакоммиченными) и их новые строки; новый файл – все строки (None)."""
    top = Path(subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"], capture_output=True,
                              text=True, check=True).stdout.strip())
    merge_base = subprocess.run(["git", "-C", str(top), "merge-base", base, "HEAD"], capture_output=True, text=True,
                                check=True).stdout.strip()
    diff = subprocess.run(["git", "-C", str(top), "-c", "core.quotepath=off", "diff", "-U0", "--no-renames",
                           merge_base, "--", str(root)], capture_output=True, text=True, check=True,
                          encoding="utf-8").stdout
    out: dict[Path, set[int] | None] = {}
    current: Path | None = None
    for line in diff.splitlines():
        if line.startswith("+++ "):
            name = line[4:].strip()
            current = None if name == "/dev/null" else top / name[2:]
            if current is not None:
                out.setdefault(current, set())
        elif line.startswith("@@") and current is not None:
            m = re.search(r"\+(\d+)(?:,(\d+))?", line)
            if m:
                start, count = int(m.group(1)), int(m.group(2) or "1")
                lines = out[current]
                if lines is not None:
                    lines.update(range(start, start + count))
    untracked = subprocess.run(["git", "-C", str(top), "-c", "core.quotepath=off", "ls-files", "--others",
                                "--exclude-standard", "--", str(root)], capture_output=True, text=True, check=True,
                               encoding="utf-8").stdout
    for name in untracked.splitlines():
        out[top / name] = None
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", type=Path)
    p.add_argument("files", nargs="*", type=Path)
    p.add_argument("--git", metavar="БАЗА")
    p.add_argument("--main", type=Path)
    a = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    try:
        dump = Dump(a.root)
        main_dump = Dump(a.main) if a.main else None
    except DumpError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 2
    if a.git:
        try:
            changes = git_changes(dump.root, a.git)
        except subprocess.CalledProcessError as exc:
            print(f"Ошибка git: {(exc.stderr or '').strip() or exc}", file=sys.stderr)
            return 2
    else:
        changes = {}
        for f in a.files:
            path = f if f.is_absolute() else (dump.root / f if (dump.root / f).exists() else Path.cwd() / f)
            changes[path.resolve()] = None
    if not changes:
        print("Изменённых файлов нет.")
        return 0
    checker = Checker(dump, main_dump)
    checked = 0
    for path, lines in sorted(changes.items()):
        if not path.is_file():
            continue
        try:
            path.resolve().relative_to(dump.root)
        except ValueError:
            continue
        checked += 1
        if path.suffix.lower() == ".xml":
            checker.check_xml(path)
        elif path.suffix.lower() == ".bsl":
            checker.check_bsl(path, lines)
    checker.check_configuration(ET.parse(dump.root / "Configuration.xml").getroot())
    print(f"Проверено файлов: {checked}")
    if checker.problems:
        print(f"Найдено {len(checker.problems)} – исправь и проверь снова:")
        print("\n".join(f"- {x}" for x in checker.problems))
        return 1
    print("Замечаний нет. Это не компиляция платформой: проверь правку в базе (конфигуратор – «Проверка модулей», "
          "загрузка расширения) и сценарием тестирования.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
