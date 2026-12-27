#!/usr/bin/env python3
"""Check a lesson set against the book it is made from (alc-books#54).

A set made from a book goes stale when the book gets a new edition: a
sentence the book no longer has, a number it corrected, a listing it
changed. ``make validate`` and ``scripts/check_prose.py`` check a set in
itself; this check compares it with the book, in four ways:

``sentences``
    every sentence of the set (from 30 characters, ``--min-length``) that
    the older edition holds word for word and the book now does not.
``values``
    every number and inline code value of a lesson that its chapter held in
    the older edition and holds no longer. Lesson ``NN-*.json`` is read
    against the chapter file ``NN-*.md``; a lesson without a number, or
    whose number the book has no chapter for, against the whole book.
``code blocks``
    each fenced block of a theory page against the blocks of the book, as a
    block: a listing that leaves out a line of the book's passes the two
    comparisons above, since every line it has is in the book (alc-books#53,
    lesson 9). Kinds: ``same``, ``excerpt`` (a contiguous run of one block),
    ``gaps (marked)`` (the lesson shows the omission with ``...``), and the
    listed ones: ``same (indentation differs)``, ``gaps`` (with the lines
    left out), ``scattered`` (no single block holds the lines in this order),
    ``own`` (with the lines no block of the book has).
``table rows``
    each table row of a theory page against the rows of the book, cell for
    cell: ``same``, and the listed ``cells`` (every cell stands in a table of
    the book, the row does not) and ``own`` (with each foreign cell and
    whether the book's text has it).

The book is a checkout: its working tree is the edition the set should
follow, and ``--since`` names the older edition, a tag or commit of the same
checkout, read with git. Its Markdown is the ``manuscript/`` folder when the
checkout has one, else the whole checkout. Outside code blocks, Markdown's
backslash escapes are resolved on both sides (``\\@`` reads ``@``): an
edition that only escapes what it already said changes nothing.

A book's manuscript can be private, so this is a command an author runs by
hand when the book gets a new edition, not a gate of this public
repository; its result belongs in the pull request that brings the set up
to date (counts only, when the book is private).

Usage::

    python3 scripts/check_against_book.py --book ../my-book --since v1.0.0 \\
        --set sets/de/my-set

Exit codes: 0 nothing listed, 1 something listed (each listed item is a
place to look at, not necessarily an error: a block that writes a value
inline on purpose stays listed), 2 the check cannot check (no lessons, no
Markdown in the book or at the ref, an unknown ref). It never reads "could
not check" as "nothing to find".
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

SKIP_KEYS = frozenset({
    "id", "stable_id", "type", "media_type", "tags", "card_ids", "theory_ref",
    "target_language", "source_language", "domain", "cloze_mode",
})
NUMBER = re.compile(r"(?<![\w.,])\d+(?:[.,]\d+)*(?![\w])")
INLINE_CODE = re.compile(r"`([^`\n]+)`")
LEADING_NUMBER = re.compile(r"^(\d+)")
FENCE = re.compile(r"^\s*```")
ELLIPSIS = re.compile(r"^(#|//)?\s*(\.\.\.|\[\.\.\.\]|…|\[…\])\s*$")
SEPARATOR_ROW = re.compile(r"^\|[\s:|-]+\|$")
MARKDOWN_ESCAPE = re.compile(r"\\([!-/:-@\[-`{-~])")
QUIET_BLOCK_KINDS = ("same", "excerpt", "gaps (marked)")
DEFAULT_MIN_LENGTH = 30


class CheckError(Exception):
    """The check cannot check: its basis is missing or broken."""


# --- the book -------------------------------------------------------------------


@dataclass(frozen=True)
class Edition:
    """One edition of the book: its Markdown files by path in the manuscript."""

    name: str
    files: dict[str, str]

    def text(self) -> str:
        return "\n\n".join(self.files[path] for path in sorted(self.files))

    def chapter(self, number: int) -> str | None:
        """The text of the chapter files ``NN-*.md``, ``None`` when it has none."""
        found = [
            self.files[path] for path in sorted(self.files)
            if _number_of(Path(path).name) == number
        ]
        return "\n\n".join(found) if found else None


def _number_of(name: str) -> int | None:
    match = LEADING_NUMBER.match(name)
    return int(match.group(1)) if match else None


def manuscript_root(book: Path) -> Path:
    """The ``manuscript/`` folder of a checkout, or the checkout itself."""
    folder = book / "manuscript"
    return folder if folder.is_dir() else book


def working_edition(root: Path) -> Edition:
    """The edition in the working tree of the checkout."""
    files = {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*.md"))
        if ".git" not in path.relative_to(root).parts
    }
    if not files:
        raise CheckError(f"no Markdown files in {root}")
    return Edition("working tree", files)


def _git(where: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=where, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise CheckError(f"git {' '.join(args)} in {where}: {result.stderr.strip()}")
    return result.stdout


def edition_at(root: Path, ref: str) -> Edition:
    """The edition at ``ref`` of the checkout ``root`` belongs to, read with git."""
    try:
        _git(root, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
    except CheckError as error:
        raise CheckError(f"unknown ref {ref} in {root}") from error
    prefix = _git(root, "rev-parse", "--show-prefix").strip()
    listed = _git(root, "ls-tree", "-r", "--full-name", "--name-only", ref, "--", ".")
    files = {
        path[len(prefix):]: _git(root, "show", f"{ref}:{path}")
        for path in listed.splitlines()
        if path.endswith(".md")
    }
    if not files:
        raise CheckError(f"no Markdown files at {ref} in {root}")
    return Edition(ref, files)


# --- the set --------------------------------------------------------------------


@dataclass(frozen=True)
class Lesson:
    """A lesson file of the set and its parsed JSON."""

    name: str
    document: dict

    @property
    def number(self) -> int | None:
        return _number_of(self.name)

    def texts(self) -> list[tuple[str, str]]:
        """Every string the learner sees, with the JSON path it stands at."""
        return _texts(self.document, "")

    def theory_pages(self) -> list[tuple[str, str]]:
        """(step id, body) of every theory step."""
        return [
            (str(step.get("id", "?")), str(step.get("body", "")))
            for step in self.document.get("steps", [])
            if isinstance(step, dict) and step.get("type") == "theory"
        ]


def _texts(node: object, path: str) -> list[tuple[str, str]]:
    if isinstance(node, dict):
        return [
            found for key, value in node.items() if key not in SKIP_KEYS
            for found in _texts(value, f"{path}/{key}")
        ]
    if isinstance(node, list):
        return [
            found for index, value in enumerate(node)
            for found in _texts(value, f"{path}[{index}]")
        ]
    return [(path, node)] if isinstance(node, str) else []


def load_lessons(set_dir: Path) -> list[Lesson]:
    files = sorted((set_dir / "lessons").glob("*.json"))
    if not files:
        raise CheckError(f"no lessons in {set_dir / 'lessons'}")
    lessons = []
    for file in files:
        try:
            lessons.append(Lesson(file.name, json.loads(file.read_text(encoding="utf-8"))))
        except ValueError as error:
            raise CheckError(f"{file}: not JSON: {error}") from error
    return lessons


# --- the report -----------------------------------------------------------------


@dataclass
class Section:
    """One comparison: what it measured and what it lists."""

    summary: list[str] = field(default_factory=list)
    listed: list[str] = field(default_factory=list)
    items: int = 0

    def add(self, line: str, details: list[str] | None = None) -> None:
        self.items += 1
        self.listed.append(line)
        self.listed.extend(f"    {detail}" for detail in details or [])


# --- sentences ------------------------------------------------------------------


def unescape(text: str) -> str:
    """The text with Markdown's backslash escapes resolved: ``\\@`` reads ``@``.

    A book's manuscript may escape what its renderer would otherwise read as
    markup (the mutation-testing book writes ``\\@Tag(\\"x\\")`` since v1.1.1);
    the rendered text, which the lesson quotes, has no backslash.
    """
    return MARKDOWN_ESCAPE.sub(r"\1", text)


def plain(text: str) -> str:
    """The text without the marks of Markdown, with single spaces."""
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", unescape(text))
    text = re.sub(r"[*`_>#|]", " ", text).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def sentences(text: str, minimum: int) -> list[str]:
    """The sentences of a text from ``minimum`` characters, code blocks left out."""
    found = []
    for block in re.split(r"\n\s*\n|\n(?=\|)|\n(?=[-*] )|\n(?=\d+\. )", text):
        if block.lstrip().startswith("```"):
            continue
        block = re.sub(r"```.*?```", " ", block, flags=re.S)
        for part in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ„“\"(])", plain(block)):
            part = part.strip(" -")
            if len(part) >= minimum:
                found.append(part)
    return found


def compare_sentences(
    lessons: list[Lesson], now: Edition, then: Edition, minimum: int
) -> Section:
    book_now, book_then = plain(now.text()), plain(then.text())
    section, seen = Section(), set()
    held = gone = 0
    for lesson in lessons:
        for path, text in lesson.texts():
            for sentence in sentences(text, minimum):
                if (lesson.name, sentence) in seen:
                    continue
                seen.add((lesson.name, sentence))
                if sentence in book_now:
                    held += 1
                elif sentence in book_then:
                    gone += 1
                    section.add(f"{lesson.name} | {_short(path)} | {sentence}")
    section.summary.append(
        f"sentences (from {minimum} characters): {len(seen)}; word for word in the book: "
        f"{held}; in the older edition only: {gone}; the lesson's own: {len(seen) - held - gone}"
    )
    return section


def _short(path: str) -> str:
    return re.sub(r"\[\d+\]", "[]", path)


# --- values ---------------------------------------------------------------------


def values_of(text: str) -> set[str]:
    found = {match.group(0) for match in NUMBER.finditer(text)}
    return found | {match.group(1).strip() for match in INLINE_CODE.finditer(text)}


def holds(text: str, value: str) -> bool:
    if NUMBER.fullmatch(value):
        return re.search(rf"(?<![\w.,]){re.escape(value)}(?![\w])", text) is not None
    return value in text


def _scope(lesson: Lesson, now: Edition, then: Edition) -> tuple[str, str, str]:
    """(scope name, text now, text then) a lesson's values are read against."""
    number = lesson.number
    chapter = now.chapter(number) if number is not None else None
    if chapter is None:
        return "whole book", unescape(now.text()), unescape(then.text())
    return f"chapter {number}", unescape(chapter), unescape(then.chapter(number) or "")


def compare_values(lessons: list[Lesson], now: Edition, then: Edition) -> Section:
    section, checked = Section(), 0
    for lesson in lessons:
        scope, text_now, text_then = _scope(lesson, now, then)
        seen: set[tuple[str, str]] = set()
        for path, raw in lesson.texts():
            text = unescape(raw)
            for value in sorted(values_of(text)):
                checked += 1
                if holds(text_now, value) or not holds(text_then, value):
                    continue
                if (_short(path), value) in seen:
                    continue
                seen.add((_short(path), value))
                context = _around(text, value)
                section.add(f"{lesson.name}: {scope} | {value} | {path} | ...{context}...")
    section.summary.append(
        f"values (numbers, inline code): {checked} checked; "
        f"in the older edition's chapter only: {section.items}"
    )
    return section


def _around(text: str, value: str) -> str:
    at = text.find(value)
    return text[max(0, at - 60):at + len(value) + 60].replace("\n", " ")


# --- code blocks ----------------------------------------------------------------


def code_blocks(text: str) -> list[list[str]]:
    """The fenced blocks of a Markdown text, each as its raw lines."""
    found: list[list[str]] = []
    current: list[str] | None = None
    for line in text.split("\n"):
        if FENCE.match(line):
            if current is None:
                current = []
            else:
                found.append(current)
                current = None
        elif current is not None:
            current.append(line)
    return found


def _norm(lines: list[str]) -> list[str]:
    return [line.strip() for line in lines if line.strip()]


def _contiguous(needle: list[str], hay: list[str]) -> bool:
    size = len(needle)
    return any(hay[at:at + size] == needle for at in range(len(hay) - size + 1))


def _left_out(needle: list[str], hay: list[str]) -> list[str] | None:
    """The lines of ``hay`` between those of ``needle``, if it holds them in order."""
    positions, start = [], 0
    for line in needle:
        if line not in hay[start:]:
            return None
        at = hay.index(line, start)
        positions.append(at)
        start = at + 1
    return [hay[at] for at in range(positions[0], positions[-1]) if at not in positions]


def classify_block(block: list[str], book_blocks: list[list[str]]) -> tuple[str, list[str]]:
    """The kind of a lesson's code block against the blocks of the book, and its lines."""
    marked = any(ELLIPSIS.match(line) for line in _norm(block))
    lines = [line for line in _norm(block) if not ELLIPSIS.match(line)]
    normed = [_norm(raw) for raw in book_blocks]
    if not lines:
        return "same", []
    for raw, book in zip(book_blocks, normed, strict=True):
        if book == lines:
            if marked:
                return "gaps (marked)", []
            same = [line.rstrip() for line in raw if line.strip()] == [
                line.rstrip() for line in block if line.strip()
            ]
            return ("same" if same else "same (indentation differs)"), []
    if any(_contiguous(lines, book) for book in normed):
        return ("gaps (marked)" if marked else "excerpt"), []
    gaps = [left for book in normed if (left := _left_out(lines, book)) is not None]
    if gaps:
        return ("gaps (marked)", []) if marked else ("gaps", min(gaps, key=len))
    missing = [line for line in lines if not any(line in book for book in normed)]
    return ("own", missing) if missing else ("scattered", [])


def compare_code_blocks(lessons: list[Lesson], now: Edition) -> Section:
    book_blocks = code_blocks(now.text())
    section, counts, total = Section(), {}, 0
    for lesson in lessons:
        for step_id, body in lesson.theory_pages():
            for number, block in enumerate(code_blocks(body), 1):
                total += 1
                kind, lines = classify_block(block, book_blocks)
                counts[kind] = counts.get(kind, 0) + 1
                if kind in QUIET_BLOCK_KINDS:
                    continue
                label = "left out" if kind == "gaps" else "not in the book"
                section.add(
                    f"{kind}: {lesson.name} {step_id} block {number}",
                    [f"{label}: {line}" for line in lines],
                )
    section.summary.append(f"code blocks: {total} in the lessons, {len(book_blocks)} in the book")
    section.summary.extend(f"  {kind}: {counts[kind]}" for kind in sorted(counts))
    return section


# --- table rows -----------------------------------------------------------------


def table_rows(text: str) -> list[tuple[str, ...]]:
    """The table rows of a Markdown text, separator rows and code blocks left out."""
    rows, fenced = [], False
    for line in text.split("\n"):
        line = line.strip()
        if line.startswith("```"):
            fenced = not fenced
            continue
        if fenced or not line.startswith("|") or SEPARATOR_ROW.match(line):
            continue
        rows.append(tuple(unescape(cell.strip()) for cell in line.strip("|").split("|")))
    return rows


@dataclass(frozen=True)
class BookTables:
    """The table rows of the book, their cells, and its text on one line."""

    rows: frozenset[tuple[str, ...]]
    cells: frozenset[str]
    flat: str

    @classmethod
    def of(cls, text: str) -> BookTables:
        rows = frozenset(table_rows(text))
        cells = frozenset(cell for row in rows for cell in row)
        return cls(rows, cells, " ".join(unescape(text).split()))


def classify_row(row: tuple[str, ...], book: BookTables) -> tuple[str, list[str]]:
    """The kind of a lesson's table row against the rows of the book, with details."""
    if row in book.rows:
        return "same", []
    foreign = [cell for cell in row if cell and cell not in book.cells]
    if not foreign:
        return "cells", []
    return "own", [
        f"{'in the text' if ' '.join(cell.split()) in book.flat else 'nowhere'}: {cell}"
        for cell in foreign
    ]


def compare_table_rows(lessons: list[Lesson], now: Edition) -> Section:
    book = BookTables.of(now.text())
    section, counts = Section(), {"same": 0, "cells": 0, "own": 0}
    for lesson in lessons:
        for step_id, body in lesson.theory_pages():
            for row in table_rows(body):
                kind, details = classify_row(row, book)
                counts[kind] += 1
                if kind != "same":
                    section.add(f"{kind}: {lesson.name} {step_id}: " + " | ".join(row), details)
    section.summary.append(
        f"table rows: {sum(counts.values())} in the lessons, {len(book.rows)} in the book"
    )
    section.summary.extend(f"  {kind}: {counts[kind]}" for kind in counts)
    return section


# --- the command ----------------------------------------------------------------


def run(book: Path, since: str, set_dir: Path, minimum: int) -> list[str]:
    """The report lines; the last one counts what is listed. Raises CheckError."""
    root = manuscript_root(book)
    now = working_edition(root)
    then = edition_at(root, since)
    lessons = load_lessons(set_dir)
    sections = [
        compare_sentences(lessons, now, then, minimum),
        compare_values(lessons, now, then),
        compare_code_blocks(lessons, now),
        compare_table_rows(lessons, now),
    ]
    lines = [
        f"book: {len(now.files)} Markdown files in {root} (working tree)",
        f"older edition {since}: {len(then.files)} Markdown files",
        f"lessons: {len(lessons)} in {set_dir}",
    ]
    for section in sections:
        lines += ["", *section.summary, *section.listed]
    lines += ["", f"listed: {sum(section.items for section in sections)}"]
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--book", type=Path, required=True, help="checkout of the book")
    parser.add_argument("--since", required=True, help="tag or commit of the older edition")
    parser.add_argument("--set", type=Path, required=True, dest="set_dir", help="the set's folder")
    parser.add_argument("--min-length", type=int, default=DEFAULT_MIN_LENGTH,
                        help="shortest sentence compared, in characters")
    args = parser.parse_args(argv)
    try:
        lines = run(args.book, args.since, args.set_dir, args.min_length)
    except CheckError as error:
        print(f"could not check: {error}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return 1 if lines[-1] != "listed: 0" else 0


if __name__ == "__main__":
    sys.exit(main())
