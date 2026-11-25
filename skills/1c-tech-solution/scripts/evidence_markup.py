# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-25. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Маркеры оснований `[[src: путь:строки]]`: publish(text) – текст для человека, extract(text) – адреса."""
from __future__ import annotations

import re
from collections.abc import Callable, Iterable

__all__ = ["MARKER", "CLAIM_ID", "strip", "extract", "humanize", "humanize_text", "leaks", "publish"]

# ------------------------------------------------------------------ маркер
# `[[src: путь:строки]]`, несколько адресов через `;`. Пробел перед маркером снимается
# вместе с ним, чтобы после точки не оставался хвост.
MARKER = re.compile(r"[ \t]*\[\[src:\s*([^\[\]]+?)\s*\]\]")
# Хвост маркера `#C012` - идентификатор утверждения из журнала решения:
# `[[src: путь:строки #C012]]`. Адресом не является, наружу не попадает вместе с маркером.
CLAIM_ID = re.compile(r"\s*#([A-Za-z]{1,2}\d{1,5})$")
_SENTENCE_END = re.compile(r"(?<=[.!?;])\s+|\n")  # двоеточие не конец: «факт: пояснение» - одно утверждение


def strip(text: str | None) -> str:
    """Снять маркеры. Пустые строки, оставшиеся от маркеров на отдельной строке, не плодить."""
    if not text:
        return text or ""
    out = MARKER.sub("", text)
    return re.sub(r"[ \t]+\n", "\n", out)


def _kind(address: str) -> str:
    a = address.lower()
    if a.startswith("ibdata") or "snapshot" in a:
        return "ibdata"
    if "/help/" in a or a.endswith(".html"):
        return "help"
    if re.search(r"\.bsl(?::\d+)", a):
        return "file_lines"
    if a.endswith(".bsl"):
        return "file"
    if ".xml" in a:
        return "xml"
    return "other"


def extract(text: str | None) -> list[dict]:
    """Маркеры → [{address, kind, claim, claim_id}]. claim - предложение перед маркером,
    claim_id - идентификатор из хвоста маркера (`#C012`) или None."""
    if not text:
        return []
    found: list[dict] = []
    for m in MARKER.finditer(text):
        head = strip(text[: m.start()])
        parts = _SENTENCE_END.split(head.rstrip())
        claim = (parts[-1] if parts else "").strip()
        inner, claim_id = split_claim_id(m.group(1))
        for address in re.split(r"\s*;\s*", inner):
            address = address.strip()
            if address:
                found.append({"address": address, "kind": _kind(address), "claim": claim, "claim_id": claim_id})
    return found


def split_claim_id(inner: str) -> tuple[str, str | None]:
    """Содержимое маркера → (адреса, идентификатор утверждения или None)."""
    m = CLAIM_ID.search(inner)
    if m is None:
        return inner, None
    return inner[: m.start()].rstrip(), m.group(1)


# ------------------------------------------------------------------ путь → термин 1С
_DIR_GEN = {  # каталог выгрузки → вид метаданных в родительном падеже
    "Documents": "документа", "Catalogs": "справочника", "Reports": "отчёта",
    "DataProcessors": "обработки", "InformationRegisters": "регистра сведений",
    "AccumulationRegisters": "регистра накопления", "AccountingRegisters": "регистра бухгалтерии",
    "CalculationRegisters": "регистра расчёта",
    "ChartsOfCharacteristicTypes": "плана видов характеристик", "ChartsOfAccounts": "плана счетов",
    "ChartsOfCalculationTypes": "плана видов расчёта", "BusinessProcesses": "бизнес-процесса",
    "Tasks": "задачи", "Constants": "константы", "Enums": "перечисления",
    "ExchangePlans": "плана обмена", "CommonModules": "общего модуля",
    "DocumentJournals": "журнала документов", "ScheduledJobs": "регламентного задания",
    "FilterCriteria": "критерия отбора", "Sequences": "последовательности",
    "SettingsStorages": "хранилища настроек", "WebServices": "web-сервиса",
    "HTTPServices": "HTTP-сервиса", "Subsystems": "подсистемы", "CommonForms": "общей формы",
    "Roles": "роли", "CommonCommands": "общей команды", "CommonTemplates": "общего макета",
    "CommonPictures": "общей картинки", "FunctionalOptions": "функциональной опции",
    "FunctionalOptionsParameters": "параметра функциональных опций",
    "DefinedTypes": "определяемого типа", "SessionParameters": "параметра сеанса",
    "EventSubscriptions": "подписки на событие", "XDTOPackages": "пакета XDTO",
    "WSReferences": "WS-ссылки", "Styles": "стиля", "StyleItems": "элемента стиля",
    "Languages": "языка", "CommandGroups": "группы команд",
    "ExternalDataSources": "внешнего источника данных", "Interfaces": "интерфейса",
}
_DIR_PLURAL = {  # каталог без объекта: «cf/Roles/» → «роли»
    "Documents": "документы", "Catalogs": "справочники", "Reports": "отчёты",
    "DataProcessors": "обработки", "InformationRegisters": "регистры сведений",
    "AccumulationRegisters": "регистры накопления", "Enums": "перечисления",
    "CommonModules": "общие модули", "Roles": "роли", "Subsystems": "подсистемы",
    "Constants": "константы", "ScheduledJobs": "регламентные задания",
}
_MODULE_RU = {
    "ObjectModule.bsl": "модуль объекта", "ManagerModule.bsl": "модуль менеджера",
    "RecordSetModule.bsl": "модуль набора записей", "CommandModule.bsl": "модуль команды",
    "ValueManagerModule.bsl": "модуль менеджера значения", "Module.bsl": "модуль",
    "ManagedApplicationModule.bsl": "модуль управляемого приложения",
    "OrdinaryApplicationModule.bsl": "модуль обычного приложения",
    "SessionModule.bsl": "модуль сеанса", "ExternalConnectionModule.bsl": "модуль внешнего соединения",
}
_FILE_RU = {
    "Form.xml": "разметка формы", "Form.bin": "разметка формы",
    "Template.xml": "содержимое макета", "Template.bin": "содержимое макета",
    "Template.txt": "содержимое макета", "Help.xml": "свойства справки",
    "ru.html": "встроенная справка", "en.html": "встроенная справка (англ.)",
    "Predefined.xml": "предопределённые элементы", "Rights.xml": "права",
    "Content.xml": "состав", "CommandInterface.xml": "командный интерфейс",
}
_TEMPLATE_NAME = re.compile(r"^(?:ПФ_|Макет|Шаблон|Схема|ОсновнаяСхема)", re.I)
_SEG = r"(?:[\w\-]+|\.\.\.)"  # «...» - карточки так сокращают середину пути
_EXT = r"(?:bsl|xml|bin|txt|html)"
_PATH_ALT = (
    r"(?:src/)?cfe?/(?:" + _SEG + r"/)*" + _SEG + r"\." + _EXT
    + r"|(?:src/)?cfe?/(?:" + _SEG + r"/)*" + _SEG + r"/?"  # каталог без файла: «src/cf/Reports/X/»
    + r"|(?:" + _SEG + r"/)+" + _SEG + r"\." + _EXT
    + r"|(?:Ext|Forms|Templates|Commands)(?:/" + _SEG + r")+/?"  # каталог: «Ext/Help», «Forms/Форма»
    + r"|(?:ObjectModule|ManagerModule|RecordSetModule|CommandModule|ValueManagerModule|Module)\.bsl"
    + r"|(?:Form|Template|Help|Predefined|Rights|Content|CommandInterface)\.(?:xml|bin|txt)"
    + r"|(?:ru|en)\.html"
    + r"|" + _SEG + r"\.xml"
)
_LINE_REF = r"(?::\d+(?:[-–]\d+)?)?"
# Путь вместе с симметричной разметкой вокруг («`путь`», «*путь*»): её снимаем, иначе
# русская фраза окажется в моноширинном шрифте или курсиве.
_PATH_TOKEN = re.compile(r"(?<![\w/.])([`*]?)(" + _PATH_ALT + r")" + _LINE_REF + r"\1(?![\w/])")
_PATH_ANY = re.compile(r"(?<![\w/.])(?:" + _PATH_ALT + r")" + _LINE_REF + r"(?![\w/])")
_PAREN = re.compile(r"\s*\(([^()]*)\)")
_LINES_WORD = re.compile(r"(?:строк[аиу]?\s*\d+\+?|\+?\d+\s*строк[аиу]?)", re.I)
_PAREN_FILLER = re.compile(r"^[\s,;:и`*«»–\-+.]*$")
_MARKUP = re.compile(r"[`*«»]")
_CONJ = {"и", "или", "а", "также", "с", "со", "на", "в", "из", "плюс", "либо", "–", "-", "—"}
_FENCE = re.compile(r"(```.*?```|~~~.*?~~~)", re.S)
# Номер строки в прозе как адрес: «(строка 50)», «(строки 399–402)», «около строки 539»,
# «район строки 596», «строки около 493». Повествовательные формы («со строки 694 на 742»)
# и строки данных («строки 60 табличной части») не трогаем - регуляркой их не отличить.
_LINE_NUM = r"[`*]*~?\d+(?:\s*[-–]\s*\d+)?[`*]*(?:\s+и\s+(?:[`*]*\d+[`*]*|далее))?"  # «**539**», «538 и далее»
_LINE_PAREN = re.compile(r"\s*\(\s*строк[аи]\s+(?:около\s+)?" + _LINE_NUM + r"\s*\)", re.I)
_LINE_NEAR = re.compile(r"(?:,|;)?\s*(?:около|район|в районе)\s+строк[аи]\s+" + _LINE_NUM + r"|(?:,|;)?\s*строк[аи]\s+(?:около\s+|~)" + _LINE_NUM, re.I)
_PAREN_LEAD = re.compile(r"\(\s*[,;]\s*")
_PAREN_EMPTY = re.compile(r"\s*\(\s*\)")


def _name(seg: str) -> str:
    return "`" + seg.rsplit(".", 1)[0] + "`"


def _describe_member(kind: str, name: str, tail: list[str]) -> str:
    """Файл внутри формы/макета/команды: tail - сегменты после имени."""
    if tail and tail[0] == "Ext":
        tail = tail[1:]
    noun = {"формы": "форма", "макета": "макет", "команды": "команда"}[kind]
    if not tail:
        return f"{noun} {_name(name)}"
    f = tail[0]
    if f in ("Form.xml", "Form.bin"):
        return f"разметка формы {_name(name)}"
    if f == "Form" and tail[1:] == ["Module.bsl"]:
        return f"модуль формы {_name(name)}"
    if f in ("Template.xml", "Template.bin", "Template.txt") or f == "Template":
        return f"макет {_name(name)}"
    if f == "CommandModule.bsl":
        return f"модуль команды {_name(name)}"
    if f == "Help" or f == "Help.xml":
        return f"справка {kind} {_name(name)}"
    return f"{noun} {_name(name)}"


def _describe(segs: list[str]) -> str | None:
    """Фраза для пути внутри объекта (после каталога объекта) или для частичного пути."""
    if segs and segs[0] == "Ext":
        segs = segs[1:]
    if not segs:
        return None
    head, rest = segs[0], segs[1:]
    if head in ("Forms", "Templates", "Commands"):
        kind = {"Forms": "формы", "Templates": "макета", "Commands": "команды"}[head]
        if not rest or rest[0] == "...":
            return {"Forms": "формы", "Templates": "макеты", "Commands": "команды"}[head]
        if len(rest) == 1:
            noun = {"формы": "форма", "макета": "макет", "команды": "команда"}[kind]
            return f"свойства {kind} {_name(rest[0])}" if "." in rest[0] else f"{noun} {_name(rest[0])}"
        return _describe_member(kind, rest[0], rest[1:])
    if head == "Help":  # «Ext/Help/ru.html», «Ext/Help/_files», «Ext/Help»
        return "встроенная справка"
    if head == "Form" and rest == ["Module.bsl"]:
        return "модуль формы"
    if head == "Template" and rest:
        return "содержимое макета"
    if len(segs) >= 3 and segs[1] == "Ext":
        # частичный путь без каталога вида: «ФормаСписка/Ext/Form.xml», «ПФ_MXL_М2/Ext/Template.xml»
        tail = segs[2]
        kind = "формы" if tail in ("Form.xml", "Form.bin", "Form", "Help", "Help.xml") else "макета"
        return _describe_member(kind, head, segs[2:])
    if len(segs) == 1:
        f = head
        if f in _MODULE_RU:
            return _MODULE_RU[f]
        if f in _FILE_RU:
            return _FILE_RU[f]
        base = f.rsplit(".", 1)[0]
        if f.endswith(".bsl"):
            return f"модуль {_name(f)}"
        if "Форма" in base or "Form" in base:
            return f"свойства формы {_name(f)}"
        if _TEMPLATE_NAME.match(base):
            return f"свойства макета {_name(f)}"
        return f"описание {_name(f)}"
    # неизвестная форма пути: хотя бы не печатать его
    return _describe([segs[-1]])


def humanize(path: str) -> str | None:
    """Путь файла выгрузки конфигурации → фраза в терминах конфигуратора (без «»).

    `Documents/X/Ext/ObjectModule.bsl:12-20` → «модуль объекта документа `X`»,
    `.../Forms/F/Ext/Form/Module.bsl` → «модуль формы `F` документа `X`»,
    `CommonModules/M/Ext/Module.bsl` → «общий модуль `M`», `.../Ext/Help/ru.html` →
    «встроенная справка документа `X`», `Roles/R/Ext/Rights.xml` → «права роли `R`»,
    `cfe/E/Documents/X/Ext/ObjectModule.bsl` → «модуль объекта документа `X` из расширения `E`».
    Номера строк отбрасываются всегда."""
    path = re.sub(r":\d+(?:[-–]\d+)?$", "", path.strip()).rstrip("/")
    segs = path.split("/")
    if segs[0] == "src":
        segs = segs[1:]
    if segs and segs[0] == "cfe":  # расширение: «cfe/<Имя>/» и дальше раскладка как у cf
        if len(segs) == 1:
            return "расширения конфигурации"
        ext = f"`{segs[1]}`"
        if len(segs) == 2:
            return f"расширение {ext}"
        if segs[2:] == ["Configuration.xml"]:
            return f"описание расширения {ext}"
        inner = humanize("/".join(segs[2:]))
        return f"{inner} из расширения {ext}" if inner else f"расширение {ext}"
    if segs and segs[0] == "cf":
        segs = segs[1:]
        if not segs:
            return None
    # чат и карточки пишут путь и без «cf/»: «Catalogs/X/Ext/ManagerModule.bsl:470»
    if segs and (segs[0] in _DIR_GEN or segs[0] in _DIR_PLURAL or segs[0] == "Configuration.xml"):
        if segs[0] == "Configuration.xml":
            return "описание конфигурации"
        if segs[0] == "Ext":
            return _describe(segs) or "модуль конфигурации"
        if len(segs) == 1:  # «cf/Roles/», «cf/Configuration.xml» разобран выше
            if "." in segs[0]:
                return "описание " + _name(segs[0])
            return _DIR_PLURAL.get(segs[0], "объекты конфигурации")
        kind = _DIR_GEN.get(segs[0])
        name = segs[1]
        if name == "...":
            return "объекты конфигурации"
        if len(segs) == 2 and "." not in name:  # Documents/X/ - сам объект
            return f"{kind or 'объекта'} `{name}`"
        if len(segs) == 2:  # Documents/X.xml - описание объекта
            return f"описание {kind or 'объекта'} {_name(name)}"
        if len(segs) == 3 and segs[2] == name + ".xml":  # Documents/X/X.xml - тоже описание
            return f"описание {kind or 'объекта'} `{name}`"
        owner = f"{kind or 'объекта'} `{name}`"
        inner = _describe(segs[2:])
        if inner is None:
            return owner
        if segs[0] == "CommonModules" and inner == "модуль":
            return f"общий модуль `{name}`"
        return f"{inner} {owner}"
    return _describe(segs)


def _drop_path_parens(s: str) -> str:
    """Скобку из одних путей («(`Ext/Form.xml` и `Forms/Форма.xml`)») снять целиком."""
    def repl(m: re.Match) -> str:
        inner = _PATH_ANY.sub(" ", m.group(1))
        inner = _LINES_WORD.sub(" ", inner)
        if _PATH_ANY.search(m.group(1)) and _PAREN_FILLER.match(inner):
            return ""
        return m.group(0)
    return _PAREN.sub(repl, s)


def _key(w: str) -> str:
    """Ключ сравнения слова: идентификатор (в обратных кавычках) - точно, русское слово -
    по основе (первые 5 букв), чтобы «справки» и «справка» совпали."""
    ident = w.startswith("`")
    w = _MARKUP.sub("", w).lower()
    return w if ident or len(w) <= 5 else w[:5]


def _dedupe_phrases(s: str) -> str:
    """Схлопнуть повтор слов вокруг подставленной фразы (только вокруг наших фраз - они
    помечены \\x02…\\x03, чужие «ёлочки» в тексте не трогаем):
    «Модуль объекта <модуль объекта> добавлен» → «Модуль объекта добавлен»;
    «общий модуль <общий модуль `X`>» → «общий модуль `X`»;
    «файла справки <встроенная справка>» → «файла справки» (безымянная фраза, а
    существительное уже названо в трёх предыдущих словах)."""
    res, last = "", 0
    for m in re.finditer(r"\s*\x02([^\x02\x03]+)\x03", s):
        res += s[last:m.start()]
        last = m.end()
        words = m.group(1).split()
        head = _MARKUP.sub("", res).split()
        k = 0
        for n in range(min(len(words), len(head)), 0, -1):
            if [_key(w) for w in words[:n]] == [_key(w) for w in head[-n:]]:
                k = n
                break
        if k == len(words):
            res = res.rstrip()
            continue
        if k:
            res = res.rstrip() + " " + " ".join(words[k:])
            continue
        named = any(w.startswith("`") for w in words)
        # безымянную фразу («встроенная справка», «разметка формы») снимаем, если её
        # существительное уже названо в трёх предыдущих словах: «файла справки <встроенная
        # справка>» → «файла справки». Но не после союза или запятой - «описание формы и
        # <разметка формы>» без фразы теряет второй член перечисления.
        tail = head[-1] if head else ""
        listing = tail.lower() in _CONJ or tail.endswith((",", "(", ";", ":"))
        if not named and not listing and _key(words[-1]) in {_key(w) for w in head[-3:]}:
            res = res.rstrip()
            continue
        res += " «" + m.group(1) + "»" if m.group(0)[0].isspace() else "«" + m.group(1) + "»"
    return res + s[last:]


def _drop_line_mentions(s: str) -> str:
    if "строк" not in s.lower():
        return s
    s = _LINE_PAREN.sub("", s)
    s = _LINE_NEAR.sub("", s)
    s = _PAREN_LEAD.sub("(", s)
    s = _PAREN_EMPTY.sub("", s)
    return re.sub(r"[ \t]{2,}", " ", s)


def _humanize_prose(s: str) -> str:
    if not s:
        return s
    s = _drop_line_mentions(s)
    if "/" not in s and "." not in s:
        return s
    s = _drop_path_parens(s)
    s = _PATH_TOKEN.sub(lambda m: "\x02" + (humanize(m.group(2)) or "файл конфигурации") + "\x03", s)
    return _dedupe_phrases(s)


def _keeping(text: str, keep: Iterable[str], fn: Callable[[str], str]) -> str:
    """fn над текстом, в котором имена из keep не трогаются: на время fn они - метки \\x04n\\x04, которых
    не видит ни одна регулярка путей. Длинные имена - первыми: короткое может быть частью длинного."""
    names = sorted({k for k in keep if k}, key=len, reverse=True)
    for i, name in enumerate(names):
        text = text.replace(name, f"\x04{i}\x04")
    text = fn(text)
    for i, name in enumerate(names):
        text = text.replace(f"\x04{i}\x04", name)
    return text


def humanize_text(text: str | None, keep: Iterable[str] = ()) -> str:
    """Пути, просочившиеся в прозу, → термины конфигуратора. Блоки кода (```…```) и имена из keep не трогаем."""
    if not text:
        return text or ""
    return _keeping(text, keep, lambda t: "".join(
        chunk if i % 2 else _humanize_prose(chunk) for i, chunk in enumerate(_FENCE.split(t))
    ))


def leaks(text: str | None) -> list[str]:
    """Адреса кода, оставшиеся в публичном тексте (вне блоков кода). Контракт: пусто."""
    if not text:
        return []
    found: list[str] = []
    for i, chunk in enumerate(_FENCE.split(text)):
        if i % 2:
            continue
        found.extend(m.group(0).strip() for m in MARKER.finditer(chunk))
        found.extend(m.group(0) for m in _PATH_ANY.finditer(MARKER.sub("", chunk)))
    return found


# ------------------------------------------------------------------ таблица «Основания»
_ROW = re.compile(r"^\s*\|.*\|\s*$")
_SEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def _address_column(rows: list[list[str]], j: int) -> bool:
    """Колонка таблицы - адреса кода: все её непустые ячейки - пути выгрузки или файлы модулей."""
    cells = [r[j] for r in rows if len(r) > j and r[j].strip("`* ")]
    return all(_PATH_ANY.search(c) for c in cells)


def _drop_address_columns(text: str) -> str:
    """Таблица с колонкой адресов кода («Адрес», «Источник» - старые решения до маркеров): колонку
    снять; если осталась одна колонка - таблица становится списком. Колонка снимается, только если
    в ней и правда адреса: «Источник склада» с ответом словами остаётся."""
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        if _ROW.match(lines[i]) and i + 1 < len(lines) and _SEP.match(lines[i + 1]):
            header = _cells(lines[i])
            j = i + 2
            while j < len(lines) and _ROW.match(lines[j]):
                j += 1
            block = lines[i:j]
            rows = [_cells(r) for r in block]
            drop = [k for k, c in enumerate(header)
                    if re.search(r"адрес|источник", c, re.I) and _address_column(rows[2:], k)]
            if drop and len(header) - len(drop) >= 1:
                keep = [k for k in range(len(header)) if k not in drop]
                if len(keep) == 1:
                    body = [r[keep[0]] for r in rows[2:] if len(r) > keep[0] and r[keep[0]]]
                    out.append(f"**{header[keep[0]]}**")
                    out.extend(f"- {c}" for c in body)
                else:
                    for n, r in enumerate(rows):
                        cells = [r[k] if k < len(r) else "" for k in keep]
                        out.append("| " + " | ".join("---" if n == 1 else c for c in cells) + " |")
            else:
                out.extend(block)
            i = j
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out)


def publish(text: str | None, keep: Iterable[str] = ()) -> str:
    """Публичный текст: маркеры сняты, колонка адресов из таблиц убрана, утечки переведены; имена из keep - как
    есть."""
    if not text:
        return text or ""
    return _keeping(text, keep, lambda t: humanize_text(_drop_address_columns(strip(t))))
