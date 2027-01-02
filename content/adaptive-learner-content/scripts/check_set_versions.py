#!/usr/bin/env python3
"""Set-version gate: a pull request that changes a set's lessons raises its version.

An installed set gets a changed lesson only when the set's version changes:
learn-content-engine flags an update when the cached version differs from the
manifest's (``src/content-engine.ts``, ``updateAvailable``), and the app's
download returns before it fetches any lesson when the versions are equal
(adaptive-learner ``frontend/src/storage/content/content-loader-download.ts``).
A pull request that changes lessons and leaves the version where it is
therefore reaches nobody who has the set installed (alc-books#57: two sets
kept ``1.0.0`` through twelve commits that changed their lessons).

For every set of the root ``manifest.yaml`` with a changed file under
``<path>/lessons/`` against the base, the gate fails unless the set's version
in the root manifest is higher than on the base. That the set's own manifest
names the same version is the engine's rule, not this gate's: the engine gate
(``engine-validate.yml``) fails on any field the two entries carry with
different values (``E-MANIFEST-ENTRY-MISMATCH``, an error since engine 0.38.0).

A set the base does not carry is new and has nothing to raise. Which step a
change deserves (a correction, a new form of the lessons) stays the author's
judgment; the gate only says that some step was taken.

The comparison runs against the merge base of ``--base`` and ``HEAD``: on a
pull request, ``actions/checkout`` checks out the merge of the head into the
base, whose merge base with the base is the base itself.

Usage::

    python scripts/check_set_versions.py --base origin/main
    python scripts/check_set_versions.py --self-test

Exit codes: 0 no finding, 1 findings, 2 the gate could not check (an unknown
base, an unreadable manifest, a failed self-test). It never reads "could not
check" as "nothing to find".
"""
from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT_MANIFEST = "manifest.yaml"


class GateError(Exception):
    """The gate could not check: its basis is missing or broken."""


@dataclass
class Report:
    """What the gate measured and what it found."""

    changed_files: int = 0
    sets_checked: int = 0
    findings: list[str] = field(default_factory=list)


def _git(repo: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=False
    )
    if result.returncode != 0:
        raise GateError(f"git {' '.join(args)} failed: {result.stderr.strip()}")
    return result.stdout


def _load_yaml(text: str, where: str) -> object:
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise GateError(f"{where} is not valid YAML: {err}") from err


def _sets_of(document: object, where: str) -> dict[str, dict]:
    """The ``sets`` entries of a manifest, by id."""
    if not isinstance(document, dict) or not isinstance(document.get("sets"), list):
        raise GateError(f"{where} has no 'sets' list")
    found: dict[str, dict] = {}
    for entry in document["sets"]:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            found[entry["id"]] = entry
    return found


def _manifest_at(repo: Path, ref: str | None, path: str) -> object | None:
    """A manifest at ``ref`` (the working tree when ``None``); ``None`` if absent."""
    if ref is None:
        file = repo / path
        if not file.is_file():
            return None
        return _load_yaml(file.read_text(encoding="utf-8"), path)
    listed = _git(repo, "ls-tree", "--name-only", ref, "--", path).strip()
    if not listed:
        return None
    return _load_yaml(_git(repo, "show", f"{ref}:{path}"), f"{ref}:{path}")


def _version_key(version: object) -> tuple[int, ...] | None:
    """``1.2.3`` as ``(1, 2, 3)``; ``None`` for anything else."""
    parts = str(version).split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def check(repo: Path, base: str) -> Report:
    """Compare the working tree of ``repo`` with the merge base of ``base`` and HEAD.

    Raises:
        GateError: the base is unknown or a manifest the check needs is
            missing or unreadable.
    """
    merge_base = _git(repo, "merge-base", base, "HEAD").strip()
    changed = [
        line
        for line in _git(repo, "diff", "--name-only", "--no-renames", merge_base).splitlines()
        if line
    ]
    report = Report(changed_files=len(changed))

    head_root = _manifest_at(repo, None, ROOT_MANIFEST)
    if head_root is None:
        raise GateError(f"{ROOT_MANIFEST} is missing")
    head_sets = _sets_of(head_root, ROOT_MANIFEST)
    base_root = _manifest_at(repo, merge_base, ROOT_MANIFEST)
    base_sets = _sets_of(base_root, f"{ROOT_MANIFEST} on the base") if base_root else {}

    for set_id, entry in sorted(head_sets.items()):
        path = str(entry.get("path", "")).rstrip("/")
        if not path:
            report.findings.append(f"{set_id}: the root manifest gives it no path")
            continue
        lessons = f"{path}/lessons/"
        touched = [name for name in changed if name.startswith(lessons)]
        if not touched or set_id not in base_sets:
            continue
        report.sets_checked += 1
        finding = _version_finding(set_id, entry, base_sets[set_id], len(touched))
        if finding:
            report.findings.append(finding)
    return report


def _version_finding(set_id: str, head: dict, base: dict, touched: int) -> str | None:
    """What is wrong with the version of one set whose lessons changed, if anything."""
    head_version, base_version = head.get("version"), base.get("version")
    head_key, base_key = _version_key(head_version), _version_key(base_version)
    lessons = f"{touched} lesson file(s) changed"
    if head_key is None or base_key is None:
        return f"{set_id}: {lessons}; cannot compare version {head_version!r} with {base_version!r} on the base"
    if head_key <= base_key:
        return (
            f"{set_id}: {lessons}, but its version in {ROOT_MANIFEST} is {head_version} "
            f"(base {base_version}); raise it in both manifests, or no installed copy fetches the change"
        )
    return None


# --- self-test -------------------------------------------------------------

_SET_PATH = "sets/en/demo"


def _write_set(repo: Path, root_version: str, own_version: str, lesson: str) -> None:
    (repo / _SET_PATH / "lessons").mkdir(parents=True, exist_ok=True)
    (repo / ROOT_MANIFEST).write_text(
        yaml.safe_dump({"sets": [{"id": "demo", "path": _SET_PATH, "version": root_version}]}),
        encoding="utf-8",
    )
    (repo / _SET_PATH / "manifest.yaml").write_text(
        yaml.safe_dump({"sets": [{"id": "demo", "path": _SET_PATH, "version": own_version}]}),
        encoding="utf-8",
    )
    (repo / _SET_PATH / "lessons" / "01-intro.json").write_text(lesson, encoding="utf-8")


def _commit(repo: Path, message: str) -> None:
    """Commit everything; a scenario that changes nothing still gets its commit."""
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=self-test", "-c", "user.email=self-test@example.invalid",
         "commit", "-q", "--allow-empty", "-m", message)


def scenario_repo(where: Path) -> Path:
    """A git repository whose ``main`` carries one set at version 1.0.0."""
    repo = where / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write_set(repo, "1.0.0", "1.0.0", '{"id": "intro"}\n')
    _commit(repo, "base")
    _git(repo, "checkout", "-q", "-b", "change")
    return repo


SCENARIOS: dict[str, tuple[str, str, str, int]] = {
    # name: (root version, own version, lesson text, expected findings)
    "a lesson changes, the version stays": ("1.0.0", "1.0.0", '{"id": "intro", "x": 1}\n', 1),
    "a lesson changes, only the set manifest is raised": ("1.0.0", "1.0.1", '{"id": "intro", "x": 1}\n', 1),
    "a lesson changes, the version goes down": ("0.9.0", "0.9.0", '{"id": "intro", "x": 1}\n', 1),
    "a lesson changes, both manifests are raised": ("1.0.1", "1.0.1", '{"id": "intro", "x": 1}\n', 0),
    "no lesson changes": ("1.0.0", "1.0.0", '{"id": "intro"}\n', 0),
}


def run_scenario(where: Path, name: str) -> Report:
    """Build the scenario ``name`` in a fresh repository under ``where`` and check it."""
    root_version, own_version, lesson, _ = SCENARIOS[name]
    repo = scenario_repo(where)
    _write_set(repo, root_version, own_version, lesson)
    _commit(repo, name)
    return check(repo, "main")


def self_test() -> list[str]:
    """Every scenario against its expected count; the mismatches, empty when the gate bites."""
    failures: list[str] = []
    for index, (name, expected) in enumerate((n, s[3]) for n, s in SCENARIOS.items()):
        with tempfile.TemporaryDirectory() as tmp:
            where = Path(tmp) / str(index)
            where.mkdir()
            found = len(run_scenario(where, name).findings)
        if found != expected:
            failures.append(f"{name}: {found} finding(s), expected {expected}")
    return failures


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--base", help="the ref the pull request goes into, e.g. origin/main")
    mode.add_argument("--self-test", action="store_true", help="prove the gate bites")
    args = parser.parse_args(argv)

    if args.self_test:
        try:
            failures = self_test()
        except GateError as err:
            print(f"set-versions self-test could not run: {err}", file=sys.stderr)
            return 2
        if failures:
            print("set-versions self-test FAILED:", *failures, sep="\n  ", file=sys.stderr)
            return 2
        print(f"set-versions self-test passed: {len(SCENARIOS)} scenarios")
        return 0

    try:
        repo = Path(_git(Path.cwd(), "rev-parse", "--show-toplevel").strip())
        report = check(repo, args.base)
    except GateError as err:
        print(f"set-versions: could not check: {err}", file=sys.stderr)
        return 2
    print(
        f"set-versions: {report.changed_files} changed file(s) against {args.base}, "
        f"{report.sets_checked} set(s) with changed lessons checked, "
        f"{len(report.findings)} finding(s)"
    )
    for finding in report.findings:
        print(f"  {finding}")
    return 1 if report.findings else 0


if __name__ == "__main__":
    sys.exit(main())
