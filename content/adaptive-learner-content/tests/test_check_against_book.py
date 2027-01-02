"""Tests for the check of a lesson set against its book (alc-books#54).

The book is a real git repository in ``tmp_path`` with two editions: the
older one tagged ``v1``, the newer one in the working tree, as an author has
the book checked out when a new edition comes. A mocked git would hide what
the check depends on: reading the older edition from the same checkout.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_against_book as check  # noqa: E402

OLD_CHAPTER = """\
# Chapter 1

The mutant survives because no test checks the boundary. The suite ran 42 tests in a minute.

```java
int total = price * count;
return total;
```

| Tool | Version |
|---|---|
| PIT | 1.15.0 |
"""

NEW_CHAPTER = """\
# Chapter 1

The mutant survives because no test checks the lower boundary. The suite ran 45 tests in a minute.

```java
long total = (long) price * count;
return total;
```

| Tool | Version |
|---|---|
| PIT | 1.17.0 |
"""

PREFACE = "# Preface\n\nThis book is about tests that kill mutants and about nothing else.\n"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", *args],
        cwd=repo, check=True, capture_output=True,
    )


def _book(where: Path, old: str = OLD_CHAPTER, new: str = NEW_CHAPTER) -> Path:
    """A book checkout: edition ``v1`` tagged, the newer edition in the working tree."""
    book = where / "book"
    chapters = book / "manuscript" / "chapters"
    chapters.mkdir(parents=True)
    (book / "manuscript" / "front-matter").mkdir()
    (book / "manuscript" / "front-matter" / "preface.md").write_text(PREFACE, encoding="utf-8")
    (chapters / "01-chapter.md").write_text(old, encoding="utf-8")
    _git(book, "init", "-q")
    _git(book, "add", "-A")
    _git(book, "commit", "-q", "-m", "edition 1")
    _git(book, "tag", "v1")
    (chapters / "01-chapter.md").write_text(new, encoding="utf-8")
    _git(book, "commit", "-q", "-am", "edition 2")
    return book


def _theory_body(chapter: str) -> str:
    """The chapter without its heading: the page a lesson takes from the book."""
    return chapter.split("\n", 2)[2]


def _set(where: Path, body: str, name: str = "01-the-boundary.json") -> Path:
    lessons = where / "sets" / "en" / "demo" / "lessons"
    lessons.mkdir(parents=True, exist_ok=True)
    lesson = {
        "id": "the-boundary",
        "title": "The boundary",
        "target_language": "en",
        "steps": [
            {"id": "theory-1", "type": "theory", "title": "The boundary", "body": body},
            {
                "id": "ex-1",
                "type": "exercise",
                "exercise": {
                    "type": "multiple_choice",
                    "prompt": "Why does the mutant survive?",
                    "options": [{"text": "No test checks the boundary.", "correct": True}],
                },
            },
        ],
    }
    (lessons / name).write_text(json.dumps(lesson, indent=2), encoding="utf-8")
    return lessons.parent


def _run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = check.main(list(args))
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def test_a_set_that_follows_the_new_edition_lists_nothing(tmp_path, capsys):
    book = _book(tmp_path)
    lessons = _set(tmp_path, _theory_body(NEW_CHAPTER))
    code, out = _run(capsys, "--book", str(book), "--since", "v1", "--set", str(lessons))
    assert code == 0, out
    assert "listed: 0" in out


def test_a_set_made_from_the_older_edition_lists_each_comparison(tmp_path, capsys):
    """The counter-check: one stale sentence, value, code block and table row."""
    book = _book(tmp_path)
    lessons = _set(tmp_path, _theory_body(OLD_CHAPTER))
    code, out = _run(capsys, "--book", str(book), "--since", "v1", "--set", str(lessons))
    assert code == 1, out
    assert "The mutant survives because no test checks the boundary." in out
    assert "| 42 |" in out
    assert "own: 01-the-boundary.json theory-1 block 1" in out
    assert "not in the book: int total = price * count;" in out
    assert "own: 01-the-boundary.json theory-1: PIT | 1.15.0" in out


def test_the_report_names_what_it_measured(tmp_path, capsys):
    book = _book(tmp_path)
    lessons = _set(tmp_path, _theory_body(NEW_CHAPTER))
    _code, out = _run(capsys, "--book", str(book), "--since", "v1", "--set", str(lessons))
    assert "book: 2 Markdown files" in out
    assert "older edition v1: 2 Markdown files" in out
    assert "lessons: 1" in out
    assert "code blocks: 1 in the lessons, 1 in the book" in out
    assert "table rows: 2 in the lessons, 2 in the book" in out


def test_a_sentence_the_lesson_wrote_itself_is_not_listed(tmp_path, capsys):
    book = _book(tmp_path)
    body = _theory_body(NEW_CHAPTER) + "\nThis page was written for the lesson and is in no book.\n"
    lessons = _set(tmp_path, body)
    code, out = _run(capsys, "--book", str(book), "--since", "v1", "--set", str(lessons))
    assert code == 0, out
    assert "the lesson's own: 1" in out


def test_values_of_a_lesson_without_a_chapter_number_are_read_against_the_whole_book(
    tmp_path, capsys
):
    book = _book(tmp_path)
    lessons = _set(tmp_path, "The suite ran 42 tests.", name="intro.json")
    code, out = _run(capsys, "--book", str(book), "--since", "v1", "--set", str(lessons))
    assert code == 1, out
    assert "intro.json: whole book" in out
    assert "| 42 |" in out


TAG_SENTENCE = (
    'Mark every test whose expectation you read off the code with @Tag("current-behavior").'
)


def test_markdown_escapes_the_book_gained_change_no_sentence_and_no_value(tmp_path, capsys):
    """A new edition that only escapes ``@`` and ``"`` says the same (book v1.1.1, 2026-12-23).

    Markdown renders ``\\@Tag(\\"x\\")`` as ``@Tag("x")``; read without resolving
    the escapes, the sentence and the inline code looked dropped from the book.
    """
    escaped = TAG_SENTENCE.replace("@", "\\@").replace('"', '\\"')
    book = _book(tmp_path, f"# Chapter 1\n\n{TAG_SENTENCE}\n", f"# Chapter 1\n\n{escaped}\n")
    body = f'{TAG_SENTENCE}\n\nThe tag is `@Tag("current-behavior")`.\n'
    lessons = _set(tmp_path, body)
    code, out = _run(capsys, "--book", str(book), "--since", "v1", "--set", str(lessons))
    assert code == 0, out
    assert "in the older edition only: 0" in out


def test_a_table_cell_reads_without_its_markdown_escapes():
    assert check.table_rows("| a \\@ b | c\\_d |\n") == [("a @ b", "c_d")]


@pytest.mark.parametrize(
    ("since", "set_name", "expected"),
    [
        ("v9", "demo", "v9"),
        ("v1", "missing", "no lessons"),
    ],
    ids=["unknown-ref", "no-lessons"],
)
def test_the_check_cannot_check_without_its_basis(tmp_path, capsys, since, set_name, expected):
    book = _book(tmp_path)
    _set(tmp_path, _theory_body(NEW_CHAPTER))
    set_dir = tmp_path / "sets" / "en" / set_name
    code, out = _run(capsys, "--book", str(book), "--since", since, "--set", str(set_dir))
    assert code == 2, out
    assert expected in out


def test_a_book_without_markdown_cannot_be_checked(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    _git(empty, "init", "-q")
    _git(empty, "commit", "-q", "--allow-empty", "-m", "nothing")
    lessons = _set(tmp_path, _theory_body(NEW_CHAPTER))
    code, out = _run(capsys, "--book", str(empty), "--since", "HEAD", "--set", str(lessons))
    assert code == 2, out
    assert "no Markdown" in out


BOOK_BLOCKS = [
    [
        "def is_adult(age):",
        "    if age < 0:",
        "        raise ValueError(age)",
        "    return age >= 18",
    ],
    ["import pytest", "", "def test_adult():", "    assert is_adult(18)"],
]


@pytest.mark.parametrize(
    ("block", "kind", "lines"),
    [
        (BOOK_BLOCKS[0], "same", []),
        ([line.strip() for line in BOOK_BLOCKS[0]], "same (indentation differs)", []),
        (BOOK_BLOCKS[0][1:3], "excerpt", []),
        (
            [BOOK_BLOCKS[0][0], BOOK_BLOCKS[0][3]],
            "gaps",
            ["if age < 0:", "raise ValueError(age)"],
        ),
        ([BOOK_BLOCKS[0][0], "    ...", BOOK_BLOCKS[0][3]], "gaps (marked)", []),
        (["def is_adult(age):", "    return age > 18"], "own", ["return age > 18"]),
        (["import pytest", "def is_adult(age):"], "scattered", []),
    ],
    ids=["same", "indentation", "excerpt", "gaps", "gaps-marked", "own", "scattered"],
)
def test_a_code_block_is_classified_against_the_blocks_of_the_book(block, kind, lines):
    assert check.classify_block(block, BOOK_BLOCKS) == (kind, lines)


@pytest.mark.parametrize(
    ("row", "kind", "detail"),
    [
        (("PIT", "1.17.0"), "same", []),
        (("Tool", "1.17.0"), "cells", []),
        (("PIT", "a version"), "own", ["in the text: a version"]),
        (("PIT", "2.0.0"), "own", ["nowhere: 2.0.0"]),
    ],
    ids=["same", "cells", "own-in-the-text", "own-nowhere"],
)
def test_a_table_row_is_classified_against_the_rows_of_the_book(row, kind, detail):
    book = "| Tool | Version |\n|---|---|\n| PIT | 1.17.0 |\n\nPin a version, not a range.\n"
    assert check.classify_row(row, check.BookTables.of(book)) == (kind, detail)


def test_rows_inside_a_code_fence_are_no_table_rows():
    text = "```\n| not | a row |\n```\n| a | row |\n|---|---|\n"
    assert check.table_rows(text) == [("a", "row")]
