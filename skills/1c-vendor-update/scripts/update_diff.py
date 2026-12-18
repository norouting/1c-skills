# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-12-18. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Inventory customer changes and audit a proposed update, using directories or Git trees."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata
import xml.etree.ElementTree as ET

from cfg import DIRS, PROC, PROC_END

SERVICE = {".git", "ConfigDumpInfo.xml", "Ext/ParentConfigurations.bin"}
KINDS = {directory: kind for kind, directory in DIRS.items()}
TEXT_EXTS = {".bsl", ".xml", ".txt", ".md", ".html", ".htm", ".css", ".js", ".json"}
INLINE_PROC_END = re.compile(
    r"(?:^|[\s;)])(?:КонецПроцедуры|КонецФункции|EndProcedure|EndFunction)\s*(?://.*)?$",
    re.IGNORECASE,
)


def is_text_path(path):
    return Path(path).suffix.lower() in TEXT_EXTS


def normalize_text_bytes(data):
    if data.startswith(b"\xef\xbb\xbf"):
        data = data[3:]
    return data.replace(b"\r\n", b"\n")


def digest_bytes(path, data, ignore_eol):
    if ignore_eol and is_text_path(path):
        data = normalize_text_bytes(data)
    return hashlib.sha256(data).hexdigest()


def relevant(path):
    return path not in SERVICE and not path.startswith("Ext/ParentConfigurations/")


def git(repo, *args):
    result = subprocess.run(["git", "-C", str(repo), *args], capture_output=True)
    if result.returncode:
        raise ValueError(result.stderr.decode(errors="replace").strip())
    return result.stdout


def add(files, path, digest):
    path = unicodedata.normalize("NFC", path)
    if path in files:
        raise ValueError(f"Два файла с одним именем после нормализации: {path}")
    files[path] = digest


def from_git(repo, revision, prefix, ignore_eol=False):
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", revision + "^{commit}").decode().strip()
    tree = commit + ":" + prefix.strip("/")
    meta = git(repo, "show", tree + ("/" if prefix.strip("/") else "") + "Configuration.xml")
    files = {}
    blobs = {}
    for entry in git(repo, "ls-tree", "-rz", tree).split(b"\0"):
        if not entry:
            continue
        header, raw_path = entry.split(b"\t", 1)
        mode, kind, oid = header.split()
        path = raw_path.decode()
        if relevant(path):
            if kind != b"blob" or mode == b"120000":
                raise ValueError(f"Выгрузка содержит ссылку: {path}")
            oid_str = oid.decode()
            key = unicodedata.normalize("NFC", path)
            blobs[key] = oid_str
            add(files, path, oid_str)
    if ignore_eol:
        text_keys = [k for k in files if is_text_path(k)]
        if text_keys:
            batch_in = "\n".join(blobs[k] for k in text_keys).encode() + b"\n"
            proc = subprocess.run(["git", "-C", str(repo), "cat-file", "--batch"], input=batch_in, capture_output=True)
            if proc.returncode:
                raise ValueError(proc.stderr.decode(errors="replace").strip())
            buf = memoryview(proc.stdout)
            pos = 0
            for k in text_keys:
                nl = proc.stdout.index(b"\n", pos)
                size = int(proc.stdout[pos:nl].split()[2])
                pos = nl + 1
                raw = bytes(buf[pos:pos + size])
                pos += size + 1
                files[k] = digest_bytes(k, raw, True)
    return commit, meta, files, blobs


def from_directory(value, selected, texts, ignore_eol=False):
    root = Path(value).resolve()
    meta = (root / "Configuration.xml").read_bytes()
    files = {}

    def fail(error):
        raise error

    for parent, dirs, names in os.walk(root, onerror=fail):
        directory = Path(parent)
        dirs[:] = sorted(d for d in dirs if d != ".git" and directory.joinpath(d) != root / "Ext/ParentConfigurations")
        for name in dirs:
            if (directory / name).is_symlink():
                raise ValueError(f"Каталог-ссылка в выгрузке: {directory / name}")
        for name in names:
            path = directory / name
            rel = path.relative_to(root).as_posix()
            if not relevant(rel):
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError(f"Выгрузка содержит ссылку или специальный файл: {path}")
            key = unicodedata.normalize("NFC", rel)
            if key in selected:
                raw = path.read_bytes()
                texts[key] = raw
                add(files, rel, digest_bytes(rel, raw, ignore_eol))
                continue
            if ignore_eol and is_text_path(rel):
                add(files, rel, digest_bytes(rel, path.read_bytes(), True))
                continue
            digest = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(block)
            add(files, rel, digest.hexdigest())
    return str(root), meta, files


def snapshot(value, repo, prefix, selected, ignore_eol=False):
    texts = {}
    if repo:
        source, metadata, files, blobs = from_git(repo, value, prefix, ignore_eol)
        texts = {p: git(repo, "cat-file", "blob", blobs[p]) for p in selected & files.keys()}
    else:
        source, metadata, files = from_directory(value, selected, texts, ignore_eol)
    root = ET.fromstring(metadata).find("{*}Configuration")
    if root is None:
        raise ValueError(f"{value}: ожидались метаданные основной конфигурации")
    name = root.findtext("{*}Properties/{*}Name")
    version = root.findtext("{*}Properties/{*}Version")
    if not name or not version:
        raise ValueError(f"{value}: конфигурация без имени или версии")
    children = root.find("{*}ChildObjects")
    declared = None
    if children is not None:
        declared = set()
        for child in children:
            kind = child.tag.split("}")[-1]
            if kind in DIRS and child.text:
                name_in_manifest = unicodedata.normalize("NFC", child.text.strip())
                declared.add(f"{kind}.{name_in_manifest}")
                expected = f"{DIRS[kind]}/{name_in_manifest}.xml"
                if expected not in files:
                    raise ValueError(f"{value}: файл {expected} объявлен, но отсутствует; проверь полноту выгрузки и кодировку имён")
    meta = {"source": source, "name": name, "version": version, "files": len(files),
            "has_child_objects": children is not None}
    return meta, files, texts, declared


def object_name(path):
    parts = path.split("/")
    if len(parts) >= 2:
        return KINDS.get(parts[0], parts[0]) + "." + parts[1].removesuffix(".xml")
    return path


def change(old, new):
    if old == new:
        return None
    if old is None:
        return "added"
    if new is None:
        return "removed"
    return "modified"


def audit(base, custom, vendor, result):
    if custom == base or custom == vendor:
        return "matches" if result == vendor else "unexpected_result"
    if vendor == base:
        return "matches" if result == custom else "customer_change_differs"
    if result == base:
        return "both_changes_absent"
    if result == vendor:
        return "review_customer_change"
    if result == custom:
        return "review_vendor_change"
    return "review_combination"


def bsl_code_only(line, in_string):
    """Strip BSL string literals and // comments; return (code_part, still_in_string)."""
    if in_string and not line.lstrip().startswith("|"):
        in_string = False
    if '"' not in line:
        if in_string:
            return "", True
        idx = line.find("//")
        return (line[:idx] if idx >= 0 else line), False
    out = []
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if in_string:
            if ch == '"':
                if i + 1 < n and line[i + 1] == '"':
                    i += 2
                    continue
                in_string = False
            i += 1
            continue
        if ch == "/" and i + 1 < n and line[i + 1] == "/":
            break
        if ch == '"':
            in_string = True
            out.append(" ")
            i += 1
            continue
        out.append(ch)
        i += 1
    return "".join(out), in_string


def parse_bsl(data):
    lines = data.decode("utf-8-sig").splitlines()
    found = {}
    outside = []
    name = ""
    in_string = False
    for number, line in enumerate(lines, 1):
        code, in_string = bsl_code_only(line, in_string)
        header = PROC.match(code)
        if header:
            if name:
                raise ValueError(f"Нет конца процедуры {name} перед строкой {number}")
            proc_name = header.group(2)
            if proc_name.casefold() in found:
                raise ValueError(f"Имя {proc_name} встречается несколько раз (строка {number})")
            if INLINE_PROC_END.search(code[header.end(2):]):
                found[proc_name.casefold()] = (proc_name, number, line)
            else:
                name = proc_name
                start = number
        elif name and (PROC_END.match(code) or INLINE_PROC_END.search(code)):
            found[name.casefold()] = (name, start, "\n".join(lines[start-1:number]))
            name = ""
        elif not name and line.strip():
            outside.append(line)
    if name:
        raise ValueError(f"Нет конца процедуры {name}")
    outside_text = "\n".join(outside) if outside else None
    return found, outside_text


def procedures(data):
    return parse_bsl(data)[0]


def explain_bsl(path, texts):
    methods = {}
    outside = {}
    for side, selected in texts.items():
        if path not in selected:
            methods[side], outside[side] = {}, None
            continue
        try:
            methods[side], outside[side] = parse_bsl(selected[path])
        except ValueError as exc:
            return {"path": path, "review": f"{side}: {exc}"}
    rows = []
    for key in sorted(set().union(*(items.keys() for items in methods.values()))):
        entries = {side: items[key] for side, items in methods.items() if key in items}
        base, custom, vendor, result = (entries[s][2] if s in entries else None
                                        for s in ("base", "customer", "vendor", "merged"))
        client_change = change(base, custom)
        vendor_change = change(base, vendor) if "vendor" in texts else None
        if not (client_change or vendor_change or ("merged" in texts and vendor != result)):
            continue
        row = {"name": next(iter(entries.values()))[0], "lines": {s: e[1] for s, e in entries.items()},
               "customer": client_change}
        if "vendor" in texts:
            row["vendor"] = vendor_change
        if "merged" in texts:
            row["audit"] = audit(base, custom, vendor, result)
        rows.append(row)
    result_obj = {"path": path, "procedures": rows}
    ob, oc, ov, om = (outside.get(s) for s in ("base", "customer", "vendor", "merged"))
    o_client = change(ob, oc)
    o_vendor = change(ob, ov) if "vendor" in texts else None
    if o_client or o_vendor or ("merged" in texts and ov != om):
        out_row = {"customer": o_client}
        if "vendor" in texts:
            out_row["vendor"] = o_vendor
        if "merged" in texts:
            out_row["audit"] = audit(ob, oc, ov, om)
        result_obj["outside_procedures"] = out_row
    return result_obj


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, help="репозиторий для всех ревизий; без него аргументы означают каталоги")
    parser.add_argument("--prefix", default="", help="путь выгрузки в дереве Git, например src/cf")
    parser.add_argument("--base", required=True, help="старая типовая")
    parser.add_argument("--customer", required=True, help="текущая клиентская")
    parser.add_argument("--vendor", help="новая типовая")
    parser.add_argument("--merged", help="кандидат после слияния")
    parser.add_argument("--bsl", action="append", default=[], metavar="ПУТЬ",
                        help="показать изменения по процедурам BSL-файла относительно корня выгрузки; можно повторять")
    parser.add_argument("--ignore-eol", action="store_true",
                        help="игнорировать различия CRLF/LF и ведущего UTF-8 BOM в текстовых файлах (.bsl, .xml и др.)")
    args = parser.parse_args()
    if args.merged and not args.vendor:
        parser.error("--merged требует --vendor")
    if args.prefix and not args.repo:
        parser.error("--prefix применяется только с --repo")
    selected = {unicodedata.normalize("NFC", p) for p in args.bsl}
    if any(not p.lower().endswith(".bsl") for p in selected):
        parser.error("--bsl принимает путь к файлу .bsl внутри выгрузки")
    metadata, trees, texts, manifests = {}, {}, {}, {}
    for side in ("base", "customer", "vendor", "merged"):
        value = getattr(args, side)
        if value:
            metadata[side], trees[side], texts[side], manifests[side] = snapshot(
                value, args.repo, args.prefix, selected, args.ignore_eol
            )
    missing = selected.difference(*(items.keys() for items in texts.values()))
    if missing:
        raise ValueError("Не найден указанный модуль: " + ", ".join(sorted(missing)))
    for left, right in (("base", "customer"), ("vendor", "merged")):
        if right in metadata and metadata[left]["version"] != metadata[right]["version"]:
            raise ValueError(f"Разные версии {left} и {right}: {metadata[left]['version']} / {metadata[right]['version']}. Проверь происхождение снимков.")
    if len({v["name"] for v in metadata.values()}) != 1:
        raise ValueError("Входы относятся к конфигурациям с разными именами. Проверь происхождение снимков.")
    rows = []
    unlisted_changes = []
    check_membership = all(members is not None for members in manifests.values())
    customer_objects = set()
    vendor_objects = set()
    for path in sorted(set().union(*(tree.keys() for tree in trees.values()))):
        obj = object_name(path)
        values = {side: tree.get(path) for side, tree in trees.items()}
        unlisted = []
        directory, _, rest = path.partition("/")
        if check_membership and directory in KINDS and ("/" in rest or rest.endswith(".xml")):
            raw_changed = len(set(values.values())) > 1
            for side in trees:
                if values[side] is not None and obj not in manifests[side]:
                    unlisted.append(side)
                    values[side] = None
                    texts[side].pop(path, None)
            if unlisted and len(set(values.values())) == 1 and raw_changed:
                unlisted_changes.append({"object": obj, "path": path, "unlisted_in": unlisted})
        base, custom, vendor, merged = (values.get(side) for side in ("base", "customer", "vendor", "merged"))
        client_change = change(base, custom)
        vendor_change = change(base, vendor) if args.vendor else None
        if not (client_change or vendor_change or (args.merged and merged != vendor)):
            continue
        row = {"object": obj, "path": path, "customer": client_change}
        if unlisted:
            row["unlisted_in"] = unlisted
        if client_change:
            customer_objects.add(row["object"])
        if vendor_change:
            vendor_objects.add(row["object"])
        if args.vendor:
            row["vendor"] = vendor_change
        if args.merged:
            row["after"] = change(vendor, merged)
            row["audit"] = audit(base, custom, vendor, merged)
        rows.append(row)
    counts = Counter(r["audit"] for r in rows if "audit" in r)
    needs_review = sum(n for status, n in counts.items() if status != "matches")
    report = {"snapshots": metadata, "files_changed": len(rows),
              "manifest_checked": check_membership, "unlisted_file_changes": unlisted_changes,
              "objects_changed_on_both_sides": sorted(customer_objects & vendor_objects),
              "audit_counts": dict(counts), "changes": rows}
    if selected:
        report["bsl"] = [explain_bsl(p, texts) if any(p in t for t in texts.values()) else
                         {"path": p, "review": "Модуль найден только у необъявленного объекта"}
                         for p in sorted(selected)]
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if any("review" in module for module in report.get("bsl", [])):
        return 2
    return 1 if needs_review else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, ET.ParseError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
