# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-12-18. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""Compare named tests in two JUnit XML reports from the same runner."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET


def tag(node):
    return node.tag.rsplit("}", 1)[-1]


def read_report(path):
    cases = {}
    issues = []
    root = ET.parse(path).getroot()

    def visit(node, suites):
        kind = tag(node)
        if kind not in ("testsuite", "testsuites"):
            raise ValueError(f"{path}: ожидался отчёт JUnit")
        if kind == "testsuite":
            suites = (*suites, node.get("name", ""))
        counts = Counter()
        for child in node:
            child_kind = tag(child)
            if child_kind in ("testsuite", "testsuites"):
                counts.update(visit(child, suites))
            elif child_kind in ("error", "failure"):
                issues.append(f"{suites}: {child_kind}")
            elif child_kind == "testcase":
                name = child.get("name", "").strip()
                key = (*suites, child.get("classname", ""), name)
                if not name or key in cases:
                    raise ValueError(f"{path}: пустое или повторяющееся имя случая {key}")
                marks = {tag(mark): mark for mark in child}
                status = next((s for s in ("error", "failure", "skipped") if s in marks), "passed")
                if status == "passed":
                    declared = child.get("status", "").strip().lower()
                    if declared in ("notrun", "disabled", "skipped", "ignored", "pending"):
                        status = "skipped"
                    elif declared in ("failure", "failed", "error"):
                        status = "error" if declared == "error" else "failure"
                    elif declared not in ("", "run", "passed", "success", "completed"):
                        issues.append(f"{key}: неизвестный status={declared}")
                detail = ""
                if status in marks:
                    mark = marks[status]
                    detail = (mark.get("message") or "").strip() or (mark.text or "").strip()
                cases[key] = (status, detail[:1500])
                counts[status] += 1
        counters = {"tests": sum(counts.values()), "skipped": counts["skipped"]}
        if "errors" in node.attrib and "failures" in node.attrib:
            # Vanessa can count a testcase <error> in the suite's failures total.
            errors, failures = int(node.get("errors")), int(node.get("failures"))
            if min(errors, failures) < 0 or errors + failures != counts["error"] + counts["failure"]:
                issues.append(f"{suites}: сумма errors и failures расходится с тестовыми случаями")
        else:
            counters.update(errors=counts["error"], failures=counts["failure"])
        for attr, actual in counters.items():
            if attr in node.attrib and int(node.attrib[attr]) != actual:
                issues.append(f"{suites}: {attr}={node.attrib[attr]}, по случаям {actual}")
        return counts

    visit(root, ())
    if not cases:
        issues.append("Отчёт без тестовых случаев")
    return cases, issues


def add_log_details(cases, path):
    names = Counter(key[-1] for key in cases)
    seen = Counter()
    details = {}
    current = ""
    with path.open(encoding="utf-8-sig") as stream:
        for raw in stream:
            line = raw.strip()
            if line.startswith("Сценарий:"):
                current = line.partition(":")[2].strip()
                seen[current] += 1
            elif current and line.startswith("Failed:"):
                details.setdefault(current, line[7:].strip()[:1500])
    for key, (status, detail) in cases.items():
        name = key[-1]
        if status in ("failure", "error") and not detail and names[name] == seen[name] == 1 and name in details:
            cases[key] = (status, details[name])


def verdict(before, after):
    if before == "passed":
        if after in ("error", "failure"):
            return "regression"
        return "passed" if after == "passed" else "lost_coverage"
    if after is None:
        return "missing"
    if before is None:
        return "new"
    if before in ("failure", "error") and after == "passed":
        return "fixed"
    return "no_passing_baseline"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    parser.add_argument("--after-log", type=Path, help="журнал Vanessa этого же запуска для пустых описаний ошибок")
    args = parser.parse_args()
    before, before_issues = read_report(args.before)
    after, after_issues = read_report(args.after)
    if args.after_log:
        add_log_details(after, args.after_log)
    rows = []
    for key in sorted(before.keys() | after.keys()):
        old, old_detail = before.get(key, (None, ""))
        new, new_detail = after.get(key, (None, ""))
        row = {"case": key, "before": old, "after": new, "result": verdict(old, new)}
        if old_detail:
            row["before_detail"] = old_detail
        if new_detail:
            row["after_detail"] = new_detail
        rows.append(row)
    counts = Counter(r["result"] for r in rows)
    print(json.dumps({"counts": dict(counts), "before_issues": before_issues, "after_issues": after_issues,
                      "cases": rows}, ensure_ascii=False, indent=2))
    if counts["regression"]:
        return 1
    if before_issues or after_issues or set(counts) - {"passed", "fixed"}:
        return 2
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, ET.ParseError) as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
