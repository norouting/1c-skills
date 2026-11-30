# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Чтение выгрузки конфигурации 1С в файлы (формат конфигуратора: Configuration.xml в корне) без базы и без сети.

python3 cfg.py <корень выгрузки> objects [--type Document] [--name часть,часть] [--subsystem Продажи]
python3 cfg.py <корень выгрузки> object Document.ЗаказКлиента
python3 cfg.py <корень выгрузки> relations Document.ЗаказКлиента
python3 cfg.py <корень выгрузки> form Document.ЗаказКлиента [ФормаДокумента] [--all]
python3 cfg.py <корень выгрузки> rights Document.ЗаказКлиента [--role часть имени] [--conditions]
python3 cfg.py <корень выгрузки> procs <файл .bsl или Тип.Имя> [--module object|manager|recordset|form:<Форма>|command:<Команда>]

Тип объекта – по-английски, как в выгрузке (Document, Catalog, AccumulationRegister...), или по-русски (Документ,
Справочник, РегистрНакопления...). Корень выгрузки – каталог с Configuration.xml; у расширения – свой корень.
Адреса в выводе – пути от корня выгрузки: их можно открыть чтением файла и ставить в основания.
Нужен Python 3.9+, только стандартная библиотека.
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Iterator

MD = "{http://v8.1c.ru/8.3/MDClasses}"
V8 = "{http://v8.1c.ru/8.1/data/core}"
XR = "{http://v8.1c.ru/8.3/xcf/readable}"
LF = "{http://v8.1c.ru/8.3/xcf/logform}"
XSI = "{http://www.w3.org/2001/XMLSchema-instance}"
ROLES_NS = "{http://v8.1c.ru/8.2/roles}"

# тип объекта -> каталог выгрузки; русские имена – для запросов агента словами 1С
DIRS = {
    "Document": "Documents", "Catalog": "Catalogs", "AccumulationRegister": "AccumulationRegisters",
    "InformationRegister": "InformationRegisters", "AccountingRegister": "AccountingRegisters",
    "CalculationRegister": "CalculationRegisters", "Enum": "Enums", "Report": "Reports",
    "DataProcessor": "DataProcessors", "CommonModule": "CommonModules", "Constant": "Constants",
    "ChartOfCharacteristicTypes": "ChartsOfCharacteristicTypes", "ChartOfAccounts": "ChartsOfAccounts",
    "ChartOfCalculationTypes": "ChartsOfCalculationTypes", "BusinessProcess": "BusinessProcesses", "Task": "Tasks",
    "ExchangePlan": "ExchangePlans", "DocumentJournal": "DocumentJournals", "FunctionalOption": "FunctionalOptions",
    "FunctionalOptionsParameter": "FunctionalOptionsParameters", "ScheduledJob": "ScheduledJobs",
    "EventSubscription": "EventSubscriptions", "Role": "Roles", "Subsystem": "Subsystems", "CommonForm": "CommonForms",
    "CommonCommand": "CommonCommands", "CommandGroup": "CommandGroups", "CommonTemplate": "CommonTemplates",
    "CommonAttribute": "CommonAttributes", "CommonPicture": "CommonPictures", "SessionParameter": "SessionParameters",
    "DefinedType": "DefinedTypes", "FilterCriterion": "FilterCriteria", "SettingsStorage": "SettingsStorages",
    "Sequence": "Sequences", "DocumentNumerator": "DocumentNumerators", "HTTPService": "HTTPServices",
    "WebService": "WebServices", "XDTOPackage": "XDTOPackages", "WSReference": "WSReferences",
    "IntegrationService": "IntegrationServices", "Style": "Styles", "StyleItem": "StyleItems",
    "ExternalDataSource": "ExternalDataSources", "Language": "Languages", "Bot": "Bots",
}
RU = {
    "Документ": "Document", "Справочник": "Catalog", "РегистрНакопления": "AccumulationRegister",
    "РегистрСведений": "InformationRegister", "РегистрБухгалтерии": "AccountingRegister",
    "РегистрРасчета": "CalculationRegister", "Перечисление": "Enum", "Отчет": "Report", "Обработка": "DataProcessor",
    "ОбщийМодуль": "CommonModule", "Константа": "Constant", "ПланВидовХарактеристик": "ChartOfCharacteristicTypes",
    "ПланСчетов": "ChartOfAccounts", "ПланВидовРасчета": "ChartOfCalculationTypes", "БизнесПроцесс": "BusinessProcess",
    "Задача": "Task", "ПланОбмена": "ExchangePlan", "ЖурналДокументов": "DocumentJournal",
    "ФункциональнаяОпция": "FunctionalOption", "РегламентноеЗадание": "ScheduledJob",
    "ПодпискаНаСобытие": "EventSubscription", "Роль": "Role", "Подсистема": "Subsystem", "ОбщаяФорма": "CommonForm",
    "ОбщаяКоманда": "CommonCommand", "ОбщийМакет": "CommonTemplate", "ОбщийРеквизит": "CommonAttribute",
    "ПараметрСеанса": "SessionParameter", "ОпределяемыйТип": "DefinedType", "КритерийОтбора": "FilterCriterion",
    "HTTPСервис": "HTTPService", "WebСервис": "WebService",
}
# виды ссылок в типах реквизитов: CatalogRef.X -> Catalog.X
REF_KIND = {
    "CatalogRef": "Catalog", "DocumentRef": "Document", "EnumRef": "Enum", "ChartOfAccountsRef": "ChartOfAccounts",
    "ChartOfCharacteristicTypesRef": "ChartOfCharacteristicTypes", "ChartOfCalculationTypesRef":
    "ChartOfCalculationTypes", "BusinessProcessRef": "BusinessProcess", "TaskRef": "Task",
    "ExchangePlanRef": "ExchangePlan", "DefinedType": "DefinedType",
}
REF_BY_KIND = {v: k for k, v in REF_KIND.items()}
OBJECT_MODULES = {"object": "ObjectModule.bsl", "manager": "ManagerModule.bsl", "recordset": "RecordSetModule.bsl",
                  "module": "Module.bsl", "value": "ValueManagerModule.bsl", "command": "CommandModule.bsl"}
PROC = re.compile(r"^\s*(?:Асинх\s+)?(Процедура|Функция|Procedure|Function)\s+([\wА-Яа-яЁё]+)\s*\(([^)]*)\)?(.*)$",
                  re.IGNORECASE)
PROC_END = re.compile(r"^\s*(КонецПроцедуры|КонецФункции|EndProcedure|EndFunction)\b", re.IGNORECASE)


class DumpError(Exception):
    """Не та выгрузка или нет объекта – сообщение для агента."""


def text(node: ET.Element | None) -> str:
    return (node.text or "").strip() if node is not None else ""


def synonym(props: ET.Element | None) -> str:
    """Синоним на русском (или первый), пусто – нет."""
    if props is None:
        return ""
    syn = props.find(f"{MD}Synonym")
    if syn is None:
        return ""
    items = [(text(i.find(f"{V8}lang")), text(i.find(f"{V8}content"))) for i in syn.findall(f"{V8}item")]
    for lang, content in items:
        if lang == "ru":
            return content
    return items[0][1] if items else ""


def title_of(node: ET.Element | None) -> str:
    """Заголовок элемента формы (ru) – тот же формат, что синоним, но в пространстве формы."""
    if node is None:
        return ""
    for item in node.iter(f"{V8}item"):
        if text(item.find(f"{V8}lang")) == "ru":
            return text(item.find(f"{V8}content"))
    first = node.find(f".//{V8}content")
    return text(first)


def type_str(type_node: ET.Element | None) -> str:
    """Тип реквизита одной строкой: «Строка(500)», «CatalogRef.Склады | DocumentRef.X», «Число(15,2)»."""
    if type_node is None:
        return ""
    parts: list[str] = []
    for t in list(type_node):
        tag = t.tag.split("}")[-1]
        value = (t.text or "").strip()
        if tag in ("Type", "TypeSet"):
            name = value.split(":", 1)[-1]
            parts.append({"string": "Строка", "decimal": "Число", "boolean": "Булево", "dateTime": "Дата",
                          "base64Binary": "ДвоичныеДанные"}.get(name, name))
    q = type_node.find(f"{V8}StringQualifiers")
    if q is not None and "Строка" in parts:
        length = text(q.find(f"{V8}Length")) or "0"
        parts[parts.index("Строка")] = f"Строка({'неогр.' if length == '0' else length})"
    q = type_node.find(f"{V8}NumberQualifiers")
    if q is not None and "Число" in parts:
        parts[parts.index("Число")] = (f"Число({text(q.find(f'{V8}Digits'))},{text(q.find(f'{V8}FractionDigits'))}"
                                       f"{',неотр.' if text(q.find(f'{V8}AllowedSign')) == 'Nonnegative' else ''})")
    q = type_node.find(f"{V8}DateQualifiers")
    if q is not None and "Дата" in parts:
        parts[parts.index("Дата")] = f"Дата({text(q.find(f'{V8}DateFractions'))})"
    return " | ".join(parts)


class Dump:
    """Выгрузка конфигуратора на диске."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        cfg = self.root / "Configuration.xml"
        if not cfg.is_file():
            if any(self.root.glob("**/Configuration/Configuration.mdo")):
                raise DumpError(f"{root}: это проект EDT, а нужна выгрузка конфигуратора (Configuration.xml в корне). "
                                "Выгрузи конфигурацию в файлы из конфигуратора или командой EDT export.")
            found = sorted(self.root.glob("**/Configuration.xml"))[:5]
            hint = ("; корни выгрузки рядом: " + ", ".join(str(p.parent) for p in found)) if found else ""
            raise DumpError(f"{root}: нет Configuration.xml – это не корень выгрузки конфигурации{hint}")
        self._cfg = ET.parse(cfg).getroot()

    # --- адреса и разбор имён
    def rel(self, path: Path) -> str:
        return str(path.resolve().relative_to(self.root))

    @staticmethod
    def split(full: str) -> tuple[str, str]:
        if "." not in full:
            raise DumpError(f"{full}: нужно «Тип.Имя», например Document.ЗаказКлиента или Документ.ЗаказКлиента")
        kind, name = full.split(".", 1)
        kind = RU.get(kind, kind)
        if kind not in DIRS:
            raise DumpError(f"{kind}: неизвестный тип объекта; известные – {', '.join(sorted(DIRS))}")
        return kind, name

    def object_xml(self, kind: str, name: str) -> Path:
        path = self.root / DIRS[kind] / f"{name}.xml"
        if path.is_file():
            return path
        if kind == "Subsystem":
            found = [p for p in (self.root / "Subsystems").rglob(f"{name}.xml") if p.parent.name == "Subsystems"]
            if found:
                return found[0]
        near = [n for k, n in self.children() if k == kind and name.lower() in n.lower()][:10]
        hint = f"; похожие: {', '.join(near)}" if near else ""
        raise DumpError(f"{kind}.{name}: объекта нет в выгрузке{hint}")

    def children(self) -> list[tuple[str, str]]:
        """Все объекты верхнего уровня из Configuration.xml: (тип, имя)."""
        props = self._cfg.find(f"{MD}Configuration/{MD}ChildObjects")
        out = []
        for child in props if props is not None else []:
            kind = child.tag.split("}")[-1]
            if kind in DIRS and child.text:
                out.append((kind, child.text.strip()))
        return out

    def header(self, kind: str, name: str) -> str:
        """Синоним без разбора всего файла: первые килобайты XML."""
        path = self.root / DIRS[kind] / f"{name}.xml"
        try:
            with path.open("rb") as f:
                head = f.read(16384).decode("utf-8", "replace")
        except OSError:
            return ""
        m = re.search(r"<Synonym>\s*<v8:item>\s*<v8:lang>ru</v8:lang>\s*<v8:content>([^<]*)</v8:content>", head)
        return m.group(1) if m else ""

    def parse(self, kind: str, name: str) -> tuple[ET.Element, ET.Element, Path]:
        path = self.object_xml(kind, name)
        node = ET.parse(path).getroot().find(f"{MD}{kind}")
        if node is None:
            raise DumpError(f"{self.rel(path)}: в файле нет описания {kind}")
        props = node.find(f"{MD}Properties")
        return node, props if props is not None else ET.Element("x"), path

    # --- подсистемы
    def subsystems(self) -> Iterator[tuple[str, Path]]:
        base = self.root / "Subsystems"
        if base.is_dir():
            for p in base.rglob("*.xml"):
                if p.parent.name == "Subsystems":
                    yield p.stem, p

    def subsystem_content(self, path: Path, deep: bool = True) -> list[str]:
        node = ET.parse(path).getroot().find(f"{MD}Subsystem")
        items = [text(i) for i in node.findall(f"{MD}Properties/{MD}Content/{XR}Item")] if node is not None else []
        if deep:
            sub = path.parent / path.stem / "Subsystems"
            if sub.is_dir():
                for p in sub.glob("*.xml"):
                    items += self.subsystem_content(p)
        return items


def cmd_objects(d: Dump, kind: str | None, names: list[str], subsystem: str | None) -> None:
    allowed: set[str] | None = None
    if subsystem:
        hits = [p for n, p in d.subsystems() if n.lower() == subsystem.lower()]
        if not hits:
            near = sorted({n for n, _ in d.subsystems() if subsystem.lower() in n.lower()})[:15]
            raise DumpError(f"подсистемы {subsystem} нет" + (f"; похожие: {', '.join(near)}" if near else ""))
        allowed = set()
        for p in hits:
            allowed.update(d.subsystem_content(p))
    if kind:
        kind = RU.get(kind, kind)
        if kind not in DIRS:
            raise DumpError(f"{kind}: неизвестный тип объекта")
    rows = []
    for k, n in d.children():
        if kind and k != kind:
            continue
        full = f"{k}.{n}"
        if allowed is not None and full not in allowed:
            continue
        syn = d.header(k, n) if (names or kind or allowed is not None) else ""
        if names and not any(s.lower() in n.lower() or s.lower() in syn.lower() for s in names):
            continue
        rows.append(f"{full}" + (f" – {syn}" if syn else ""))
    print(f"Объектов: {len(rows)}")
    print("\n".join(rows))


def attribute_rows(container: ET.Element | None, indent: str = "  ") -> list[str]:
    rows = []
    for a in container.findall(f"{MD}Attribute") if container is not None else []:
        p = a.find(f"{MD}Properties")
        flags = []
        if text(p.find(f"{MD}FillChecking")) == "ShowError":
            flags.append("обязательный")
        idx = text(p.find(f"{MD}Indexing"))
        if idx and idx != "DontIndex":
            flags.append("индекс")
        syn = synonym(p)
        rows.append(f"{indent}{text(p.find(f'{MD}Name'))}" + (f" «{syn}»" if syn else "")
                    + f": {type_str(p.find(f'{MD}Type'))}" + (f" [{', '.join(flags)}]" if flags else ""))
    return rows


def refs(props: ET.Element, tag: str) -> list[str]:
    node = props.find(f"{MD}{tag}")
    return [text(i) for i in node] if node is not None else []


def modules_of(d: Dump, kind: str, name: str) -> list[str]:
    base = d.root / DIRS[kind] / name / "Ext"
    rows = []
    for title, file in OBJECT_MODULES.items():
        p = base / file
        if p.is_file():
            procs = sum(1 for line in p.read_text(encoding="utf-8-sig", errors="replace").splitlines()
                        if PROC.match(line))
            rows.append(f"  {title}: {d.rel(p)} ({procs} процедур и функций)")
    return rows


def cmd_object(d: Dump, full: str) -> None:
    kind, name = d.split(full)
    node, props, path = d.parse(kind, name)
    print(f"{kind}.{name} – {synonym(props) or 'без синонима'}")
    print(f"Файл: {d.rel(path)}")
    comment = text(props.find(f"{MD}Comment"))
    if comment:
        print(f"Комментарий: {comment}")
    simple = {"Posting": "Проведение", "RegisterType": "Вид регистра", "InformationRegisterPeriodicity":
              "Периодичность", "WriteMode": "Запись", "Hierarchical": "Иерархический", "HierarchyType": "Вид иерархии",
              "CodeLength": "Длина кода", "DescriptionLength": "Длина наименования", "NumberLength": "Длина номера",
              "Global": "Глобальный", "Server": "Сервер", "ClientManagedApplication": "Клиент",
              "ServerCall": "Вызов сервера", "Privileged": "Привилегированный", "ReturnValuesReuse":
              "Повторное использование", "Location": "Хранение", "Handler": "Обработчик", "Event": "Событие",
              "MethodName": "Метод", "Use": "Использование", "Predefined": "Предопределённое"}
    for tag, title in simple.items():
        value = text(props.find(f"{MD}{tag}"))
        if value:
            print(f"{title}: {value}")
    owners = refs(props, "Owners")
    if owners:
        print("Владельцы: " + ", ".join(owners))
    based = refs(props, "BasedOn")
    if based:
        print("Вводится на основании: " + ", ".join(based))
    by_string = [f.split(".")[-1] for f in refs(props, "InputByString")]
    if by_string:
        print("Ввод по строке (поля поиска): " + ", ".join(by_string))
    for tag, title in (("DefaultObjectForm", "Форма объекта"), ("DefaultListForm", "Форма списка"),
                       ("DefaultRecordForm", "Форма записи"), ("DefaultForm", "Основная форма")):
        value = text(props.find(f"{MD}{tag}"))
        if value:
            print(f"{title}: {value.split('.')[-1]}")
    records = refs(props, "RegisterRecords")
    if records:
        print(f"Движения (RegisterRecords, {len(records)}):")
        print("\n".join(f"  {r}" for r in sorted(records)))
    source = props.find(f"{MD}Source")
    if source is not None and len(source):
        print("Источники: " + ", ".join((t.text or "").split(":", 1)[-1] for t in source))
    content = props.find(f"{MD}Content")
    if content is not None and len(content):
        items = [text(i) for i in content]
        print(f"Состав ({len(items)}):")
        print("\n".join(f"  {i}" for i in items[:200]) + (f"\n  ... ещё {len(items) - 200}" if len(items) > 200 else ""))
    typ = props.find(f"{MD}Type")
    if typ is not None and kind in ("Constant", "DefinedType", "SessionParameter", "CommonAttribute"):
        print(f"Тип: {type_str(typ)}")
    children = node.find(f"{MD}ChildObjects")
    if children is not None:
        for tag, title in (("Dimension", "Измерения"), ("Resource", "Ресурсы")):
            rows = []
            for a in children.findall(f"{MD}{tag}"):
                p = a.find(f"{MD}Properties")
                syn = synonym(p)
                rows.append(f"  {text(p.find(f'{MD}Name'))}" + (f" «{syn}»" if syn else "")
                            + f": {type_str(p.find(f'{MD}Type'))}")
            if rows:
                print(f"{title}:\n" + "\n".join(rows))
        rows = attribute_rows(children)
        if rows:
            print(f"Реквизиты ({len(rows)}):\n" + "\n".join(rows))
        for ts in children.findall(f"{MD}TabularSection"):
            p = ts.find(f"{MD}Properties")
            syn = synonym(p)
            rows = attribute_rows(ts.find(f"{MD}ChildObjects"), "    ")
            print(f"Табличная часть {text(p.find(f'{MD}Name'))}" + (f" «{syn}»" if syn else "") + f" ({len(rows)}):")
            print("\n".join(rows))
        values = []
        for v in children.findall(f"{MD}EnumValue"):
            p = v.find(f"{MD}Properties")
            syn = synonym(p)
            values.append(f"  {text(p.find(f'{MD}Name'))}" + (f" «{syn}»" if syn else ""))
        if values:
            print(f"Значения ({len(values)}):\n" + "\n".join(values))
        for tag, title in (("Form", "Формы"), ("Template", "Макеты")):
            names = [text(f) for f in children.findall(f"{MD}{tag}")]
            if names:
                print(f"{title}: " + ", ".join(names))
        commands = []
        for c in children.findall(f"{MD}Command"):
            p = c.find(f"{MD}Properties")
            syn = synonym(p)
            commands.append(f"{text(p.find(f'{MD}Name'))}" + (f" «{syn}»" if syn else ""))
        if commands:
            print("Команды: " + ", ".join(commands))
    if kind == "Subsystem":
        nested = refs(props, "ChildObjects") or [text(s) for s in node.findall(f"{MD}ChildObjects/{MD}Subsystem")]
        if nested:
            print("Вложенные подсистемы: " + ", ".join(nested))
    mods = modules_of(d, kind, name)
    if mods:
        print("Модули:\n" + "\n".join(mods))
    help_file = d.root / DIRS[kind] / name / "Ext" / "Help" / "ru.html"
    if help_file.is_file():
        print(f"Справка вендора: {d.rel(help_file)}")
    predefined = d.root / DIRS[kind] / name / "Ext" / "Predefined.xml"
    if predefined.is_file():
        count = predefined.read_text(encoding="utf-8-sig", errors="replace").count("<Item ")
        print(f"Предопределённые элементы: {count} – {d.rel(predefined)}")


def top_xml(d: Dump) -> Iterator[tuple[str, Path]]:
    for kind, folder in DIRS.items():
        base = d.root / folder
        if base.is_dir():
            for p in base.glob("*.xml"):
                yield kind, p


def cmd_relations(d: Dump, full: str) -> None:
    kind, name = d.split(full)
    d.object_xml(kind, name)
    target = f"{kind}.{name}"
    print(f"Связи {target} (по метаданным выгрузки; вызовы из кода – поиском по *.bsl)")
    subs = [n for n, p in d.subsystems() if target in d.subsystem_content(p, deep=False)]
    print("Подсистемы: " + (", ".join(sorted(subs)) or "нет"))
    fos = []
    base = d.root / "FunctionalOptions"
    for p in sorted(base.glob("*.xml")) if base.is_dir() else []:
        raw = p.read_text(encoding="utf-8-sig", errors="replace")
        hit = re.findall(rf">({re.escape(target)}(?:\.[^<]*)?)</xr:Object>", raw)
        if hit:
            loc = re.search(r"<Location>([^<]*)</Location>", raw)
            parts = sorted({h[len(target) + 1:] or "объект целиком" for h in hit})
            fos.append(f"  {p.stem} ({', '.join(parts[:6])}{' ...' if len(parts) > 6 else ''})"
                       + (f"; хранится в {loc.group(1)}" if loc and loc.group(1) else ""))
    print("Функциональные опции:" + ("\n" + "\n".join(fos) if fos else " нет"))
    ref = REF_BY_KIND.get(kind)
    subs_ev = []
    base = d.root / "EventSubscriptions"
    object_types = {f"{kind}Object.{name}", f"{kind}RecordSet.{name}", f"{kind}Manager.{name}"}
    if kind == "Document":
        object_types.add(f"DocumentObject.{name}")
    for p in sorted(base.glob("*.xml")) if base.is_dir() else []:
        raw = p.read_text(encoding="utf-8-sig", errors="replace")
        types = set(re.findall(r"<v8:Type>cfg:([^<]*)</v8:Type>", raw))
        if types & object_types:
            ev = re.search(r"<Event>([^<]*)</Event>", raw)
            hd = re.search(r"<Handler>([^<]*)</Handler>", raw)
            subs_ev.append(f"  {p.stem}: {ev.group(1) if ev else '?'} -> {hd.group(1) if hd else '?'}")
    print("Подписки на события:" + ("\n" + "\n".join(subs_ev) if subs_ev else " нет"))
    writers, based_on, users = [], [], []
    needle_ref = f"cfg:{ref}.{name}<" if ref else None
    needle_rr = f">{target}</xr:Item>"
    for k, p in top_xml(d):
        if p.stem == name and k == kind:
            continue
        raw = p.read_text(encoding="utf-8-sig", errors="replace")
        if needle_rr in raw:
            block = re.search(r"<RegisterRecords>(.*?)</RegisterRecords>", raw, re.S)
            if block and needle_rr in block.group(1):
                writers.append(f"{k}.{p.stem}")
            block = re.search(r"<BasedOn>(.*?)</BasedOn>", raw, re.S)
            if block and needle_rr in block.group(1):
                based_on.append(f"{k}.{p.stem}")
        if needle_ref and needle_ref in raw:
            users.append(f"{k}.{p.stem}")
    if kind.endswith("Register"):
        print(f"Пишут движения ({len(writers)}):" + ("\n" + "\n".join(f"  {w}" for w in sorted(writers)) if writers
                                                     else " нет"))
    print(f"Вводятся на основании этого объекта ({len(based_on)}):"
          + ("\n" + "\n".join(f"  {b}" for b in sorted(based_on)) if based_on else " нет"))
    if ref:
        print(f"Объекты с реквизитами типа {ref}.{name} ({len(users)}):"
              + ("\n" + "\n".join(f"  {u}" for u in sorted(users)[:150]) if users else " нет")
              + (f"\n  ... ещё {len(users) - 150}" if len(users) > 150 else ""))


def form_path(d: Dump, kind: str, name: str, form: str | None) -> tuple[Path, str]:
    if kind == "CommonForm":
        return d.root / "CommonForms" / name / "Ext" / "Form.xml", name
    if not form:
        _, props, _ = d.parse(kind, name)
        for tag in ("DefaultObjectForm", "DefaultRecordForm", "DefaultForm", "DefaultListForm"):
            value = text(props.find(f"{MD}{tag}"))
            if value:
                form = value.split(".")[-1]
                break
    if not form:
        raise DumpError(f"{kind}.{name}: основной формы нет – назови форму (список – команда object)")
    path = d.root / DIRS[kind] / name / "Forms" / form / "Ext" / "Form.xml"
    if not path.is_file():
        forms = sorted(p.name for p in (d.root / DIRS[kind] / name / "Forms").glob("*") if p.is_dir())
        raise DumpError(f"{kind}.{name}: формы {form} нет; формы: {', '.join(forms) or 'нет'}")
    return path, form


ITEM_KINDS = {"InputField": "поле", "CheckBoxField": "флаг", "LabelField": "надпись-поле", "RadioButtonField":
              "переключатель", "Table": "таблица", "Button": "кнопка", "UsualGroup": "группа", "Pages": "страницы",
              "Page": "страница", "CommandBar": "командная панель", "Popup": "подменю", "ButtonGroup": "группа кнопок",
              "LabelDecoration": "надпись", "PictureDecoration": "картинка", "PictureField": "поле картинки",
              "TextDocumentField": "поле текста", "SpreadSheetDocumentField": "табличный документ",
              "ColumnGroup": "группа колонок", "HTMLDocumentField": "поле HTML", "CalendarField": "календарь",
              "TrackBarField": "ползунок", "ProgressBarField": "индикатор", "ChartField": "диаграмма",
              "FormattedDocumentField": "форматированный документ", "PlannerField": "планировщик",
              "GraphicalSchemaField": "графическая схема", "PeriodField": "поле периода"}
SKIP = {"ContextMenu", "ExtendedTooltip", "AutoCommandBar", "SearchStringAddition", "ViewStatusAddition",
        "SearchControlAddition"}


def walk_items(node: ET.Element, depth: int, out: list[str], show_all: bool) -> None:
    items = node.find(f"{LF}ChildItems")
    if items is None:
        return
    for el in items:
        tag = el.tag.split("}")[-1]
        if tag in SKIP:
            continue
        name = el.get("name", "")
        flags = []
        for flag, word in (("Visible", "скрыт"), ("Enabled", "недоступен"), ("ReadOnly", "только просмотр")):
            value = text(el.find(f"{LF}{flag}"))
            if (flag == "ReadOnly" and value == "true") or (flag != "ReadOnly" and value == "false"):
                flags.append(word)
        data = text(el.find(f"{LF}DataPath"))
        command = text(el.find(f"{LF}CommandName"))
        title = title_of(el.find(f"{LF}Title"))
        events = [f"{e.get('name')}->{text(e)}" for e in el.findall(f"{LF}Events/{LF}Event")]
        line = f"{'  ' * depth}{ITEM_KINDS.get(tag, tag)} {name}"
        if title and (show_all or tag not in ("UsualGroup", "ButtonGroup")):
            line += f" «{title}»"
        if data:
            line += f" = {data}"
        if command:
            line += f" ({command})"
        if flags:
            line += f" [{', '.join(flags)}]"
        if events:
            line += f" события: {', '.join(events)}"
        out.append(line)
        walk_items(el, depth + 1, out, show_all)


def cmd_form(d: Dump, full: str, form: str | None, show_all: bool) -> None:
    kind, name = d.split(full)
    path, form = form_path(d, kind, name, form)
    root = ET.parse(path).getroot()
    print(f"Форма {kind}.{name}.Form.{form}")
    print(f"Файл: {d.rel(path)}")
    module = path.parent / "Form" / "Module.bsl"
    if module.is_file():
        print(f"Модуль формы: {d.rel(module)}")
    events = [f"{e.get('name')}->{text(e)}" for e in root.findall(f"{LF}Events/{LF}Event")]
    if events:
        print("События формы: " + ", ".join(events))
    excluded = [text(c) for c in root.findall(f"{LF}CommandSet/{LF}ExcludedCommand")]
    if excluded:
        print("Отключены стандартные команды: " + ", ".join(excluded))
    bar = root.find(f"{LF}AutoCommandBar")
    out: list[str] = []
    if bar is not None:
        out.append("командная панель формы" + (" [автозаполнение выключено]"
                                               if text(bar.find(f"{LF}Autofill")) == "false" else ""))
        walk_items(bar, 1, out, show_all)
    walk_items(root, 0, out, show_all)
    print("Элементы (вид имя «заголовок» = путь к данным (команда) [видимость] события):")
    print("\n".join(out))
    attrs = []
    for a in root.findall(f"{LF}Attributes/{LF}Attribute"):
        main = " [основной]" if text(a.find(f"{LF}MainAttribute")) == "true" else ""
        types = ", ".join((t.text or "").split(":", 1)[-1] for t in a.findall(f"{LF}Type/{V8}Type"))
        attrs.append(f"  {a.get('name')}: {types}{main}")
    if attrs:
        print(f"Реквизиты формы ({len(attrs)}):\n" + "\n".join(attrs))
    commands = []
    for c in root.findall(f"{LF}Commands/{LF}Command"):
        title = title_of(c.find(f"{LF}Title"))
        action = text(c.find(f"{LF}Action"))
        commands.append(f"  {c.get('name')}" + (f" «{title}»" if title else "") + (f" -> {action}" if action else ""))
    if commands:
        print(f"Команды формы ({len(commands)}):\n" + "\n".join(commands))
    print("Кнопок, которые платформа добавляет сама (ФормаЗаписать, ФормаПровести...), и команд, которые модуль "
          "добавляет при открытии (подключаемые: печать, создать на основании), в файле может не быть.")


def cmd_rights(d: Dump, full: str, role_part: str | None, conditions: bool) -> None:
    kind, name = d.split(full)
    d.object_xml(kind, name)
    target = f"{kind}.{name}"
    needle = f"<name>{target}</name>"
    base = d.root / "Roles"
    rows = []
    for p in sorted(base.glob("*/Ext/Rights.xml")) if base.is_dir() else []:
        role = p.parent.parent.name
        if role_part and role_part.lower() not in role.lower():
            continue
        raw = p.read_text(encoding="utf-8-sig", errors="replace")
        start = raw.find(needle)
        if start < 0:
            continue
        end = raw.find("</object>", start)
        block = ET.fromstring(f'<object xmlns="{ROLES_NS[1:-1]}">' + raw[start:end] + "</object>")
        granted, conds = [], []
        for r in block.findall(f"{ROLES_NS}right"):
            right, value = text(r.find(f"{ROLES_NS}name")), text(r.find(f"{ROLES_NS}value"))
            if value != "true":
                continue
            cond = text(r.find(f"{ROLES_NS}restrictionByCondition/{ROLES_NS}condition"))
            granted.append(right + ("*" if cond else ""))
            if cond and conditions:
                conds.append(f"    {right}: {cond}")
        if granted:
            line = f"  {role}: {', '.join(granted)}  ({d.rel(p)})"
            rows.append(line + ("\n" + "\n".join(conds) if conds else ""))
    print(f"Роли с правами на {target}: {len(rows)} (* – право с ограничением на уровне записей; текст условия – "
          "--conditions)")
    print("\n".join(rows))


def module_file(d: Dump, spec: str, module: str | None) -> Path:
    as_path = (d.root / spec) if not Path(spec).is_absolute() else Path(spec)
    if spec.endswith(".bsl"):
        if not as_path.is_file():
            raise DumpError(f"{spec}: файла нет")
        return as_path
    kind, name = d.split(spec)
    folder = d.root / DIRS[kind] / name
    module = module or ("module" if kind == "CommonModule" else "object")
    if module.startswith("form:"):
        path = folder / "Forms" / module[5:] / "Ext" / "Form" / "Module.bsl"
    elif module.startswith("command:"):
        path = folder / "Commands" / module[8:] / "Ext" / "CommandModule.bsl"
    elif module in OBJECT_MODULES:
        path = folder / "Ext" / OBJECT_MODULES[module]
    else:
        raise DumpError(f"--module {module}: object, manager, recordset, module, form:<Форма> или command:<Команда>")
    if not path.is_file():
        raise DumpError(f"{d.rel(path) if path.is_relative_to(d.root) else path}: модуля нет")
    return path


def cmd_procs(d: Dump, spec: str, module: str | None) -> None:
    path = module_file(d, spec, module)
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    print(f"Модуль: {d.rel(path)} ({len(lines)} строк)")
    print("строки | процедура (параметры) [экспорт] [директива]")
    directive, open_at, current = "", 0, ""
    for number, line in enumerate(lines, 1):
        stripped = line.strip()
        m = PROC.match(line)
        if m:
            export = " Экспорт" if re.search(r"\bЭкспорт\b|\bExport\b", m.group(4), re.I) else ""
            open_at, current = number, f"{m.group(2)}({m.group(3).strip()}){export}" + (f" {directive}" if directive
                                                                                          else "")
            directive = ""
        elif PROC_END.match(line) and current:
            print(f"{open_at}-{number} | {current}")
            current = ""
        elif stripped.startswith("&"):
            directive = stripped
        elif stripped and not stripped.startswith("//"):
            directive = ""


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("root", type=Path, help="корень выгрузки (каталог с Configuration.xml)")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("objects", help="инвентарь объектов")
    s.add_argument("--type")
    s.add_argument("--name", help="части имени или синонима через запятую – ИЛИ")
    s.add_argument("--subsystem")
    s = sub.add_parser("object", help="карточка объекта")
    s.add_argument("full")
    s = sub.add_parser("relations", help="связи объекта по метаданным")
    s.add_argument("full")
    s = sub.add_parser("form", help="элементы, события и команды формы")
    s.add_argument("full")
    s.add_argument("form", nargs="?")
    s.add_argument("--all", action="store_true", help="с заголовками групп")
    s = sub.add_parser("rights", help="роли с правами на объект")
    s.add_argument("full")
    s.add_argument("--role")
    s.add_argument("--conditions", action="store_true")
    s = sub.add_parser("procs", help="процедуры и функции модуля со строками")
    s.add_argument("spec")
    s.add_argument("--module")
    a = p.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):  # консоль Windows не в UTF-8: незнакомый символ – не падение
        stream.reconfigure(errors="replace")  # type: ignore[union-attr]
    try:
        d = Dump(a.root)
        if a.cmd == "objects":
            cmd_objects(d, a.type, [x.strip() for x in (a.name or "").split(",") if x.strip()], a.subsystem)
        elif a.cmd == "object":
            cmd_object(d, a.full)
        elif a.cmd == "relations":
            cmd_relations(d, a.full)
        elif a.cmd == "form":
            cmd_form(d, a.full, a.form, a.all)
        elif a.cmd == "rights":
            cmd_rights(d, a.full, a.role, a.conditions)
        elif a.cmd == "procs":
            cmd_procs(d, a.spec, a.module)
    except DumpError as exc:
        print(f"Ошибка: {exc}", file=sys.stderr)
        return 1
    except ET.ParseError as exc:
        print(f"Ошибка разбора XML: {exc}", file=sys.stderr)
        return 1
    except BrokenPipeError:  # вывод обрезали (| head) – не ошибка
        sys.stdout = open(os.devnull, "w")
    return 0


if __name__ == "__main__":
    sys.exit(main())
