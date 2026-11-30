#!/usr/bin/env python3
# SPDX-License-Identifier: BUSL-1.1
# SPDX-FileCopyrightText: 2026 ООО «Старшип.про» (Starship.pro LLC, 1Yes), OGRN 1251600000651
# Use of this file is governed by the Business Source License 1.1 in the LICENSE file.
# Change Date: 2029-11-27. Change License: Apache-2.0.
# OAF Anti-Circumvention Rider 1.0 (RIDER.md) applies; it is not part of the License.
"""
Встраивает inline-комментарии в текст решения, создавая аннотированный файл.

Использование:
    python embed_comments.py <path_to_gap_dir>

Входные файлы:
    {папка задачи}/DRAFT.json           — текущее решение (поле "content")
    {папка задачи}/DRAFT.md             — fallback если DRAFT.json нет
    {папка задачи}/INLINE_COMMENTS.json — массив комментариев

Выходной файл:
    {папка задачи}/DRAFT_COMMENTED.md   — текст с встроенными комментариями

Формат встраивания:
    «Справочник»  →  «[>>>Справочник<<<  💬 Использовать регистр сведений вместо справочника]»

Если anchor_text не найден — комментарий добавляется в конец файла
в секции "Нераспознанные комментарии".
"""

import json
import sys
from pathlib import Path


def _find_anchor(text: str, anchor: str, word_before: str, word_after: str) -> int:
    """
    Find the position of anchor_text in text using word_before/word_after for disambiguation.
    Returns the character index of the anchor, or -1 if not found.
    """
    positions = []
    start = 0
    while True:
        idx = text.find(anchor, start)
        if idx == -1:
            break
        positions.append(idx)
        start = idx + 1

    if not positions:
        return -1

    if len(positions) == 1:
        return positions[0]

    # Multiple occurrences — use word_before / word_after to disambiguate
    best = -1
    best_score = -1

    for pos in positions:
        score = 0
        # Check word_before in ~80 chars before anchor
        if word_before:
            before_text = text[max(0, pos - 80):pos]
            if word_before in before_text:
                score += 2
        # Check word_after in ~80 chars after anchor
        if word_after:
            after_text = text[pos + len(anchor):pos + len(anchor) + 80]
            if word_after in after_text:
                score += 2

        if score > best_score:
            best_score = score
            best = pos

    # If no context matched, take first occurrence
    if best == -1:
        best = positions[0]

    return best


def embed_comments(gap_dir: Path) -> tuple[str, int, int]:
    """
    Read draft + inline comments, produce annotated markdown.
    Returns (annotated_text, embedded_count, unresolved_count).
    """
    # Read draft content
    content = None
    json_path = gap_dir / "DRAFT.json"
    md_path = gap_dir / "DRAFT.md"

    if json_path.exists():
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            content = data.get("content")
        except Exception:
            pass

    if content is None and md_path.exists():
        content = md_path.read_text(encoding="utf-8")

    if content is None:
        raise FileNotFoundError("No draft found (neither DRAFT.json nor DRAFT.md)")

    # Read inline comments
    comments_path = gap_dir / "INLINE_COMMENTS.json"
    if not comments_path.exists():
        raise FileNotFoundError("INLINE_COMMENTS.json not found")

    comments = json.loads(comments_path.read_text(encoding="utf-8"))
    if not comments:
        return content, 0, 0

    # Sort comments by position (right to left) so insertions don't shift indices
    resolved = []
    unresolved = []

    for c in comments:
        anchor = c["anchor_text"]
        word_before = c.get("word_before", "")
        word_after = c.get("word_after", "")
        comment_text = c["comment"]

        pos = _find_anchor(content, anchor, word_before, word_after)
        if pos >= 0:
            resolved.append((pos, len(anchor), anchor, comment_text))
        else:
            unresolved.append((anchor, comment_text))

    # Sort by position descending (embed from end to start to preserve indices)
    resolved.sort(key=lambda x: x[0], reverse=True)

    # Embed comments into text
    for pos, length, anchor, comment_text in resolved:
        marker = f"[>>>{anchor}<<<  💬 {comment_text}]"
        content = content[:pos] + marker + content[pos + length:]

    # Add unresolved comments at the end
    if unresolved:
        content += "\n\n---\n\n## Нераспознанные комментарии\n\n"
        content += "Следующие комментарии не удалось привязать к конкретному месту в тексте:\n\n"
        for anchor, comment_text in unresolved:
            content += f"- Фрагмент: \"{anchor}\" → {comment_text}\n"

    return content, len(resolved), len(unresolved)


def main():
    if len(sys.argv) != 2:
        print("Использование: python embed_comments.py <path_to_gap_dir>")
        sys.exit(1)

    gap_dir = Path(sys.argv[1])
    if not gap_dir.exists():
        print(f"Ошибка: папка '{gap_dir}' не найдена")
        sys.exit(1)

    try:
        annotated, embedded, unresolved = embed_comments(gap_dir)
    except FileNotFoundError as e:
        print(f"Ошибка: {e}")
        sys.exit(1)

    output_path = gap_dir / "DRAFT_COMMENTED.md"
    output_path.write_text(annotated, encoding="utf-8")

    print(f"DRAFT_COMMENTED.md создан: {embedded} комментариев встроено, {unresolved} не распознано")


if __name__ == "__main__":
    main()
