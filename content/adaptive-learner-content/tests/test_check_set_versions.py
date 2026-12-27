"""Tests for the set-version gate (alc-books#57).

Every test builds a real git repository in ``tmp_path`` and runs the gate the
way the workflow does: against a base ref, on the working tree of a branch.
A mocked git would hide exactly what the gate depends on (the merge base and
the diff against it).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = REPO_ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_set_versions as gate  # noqa: E402


@pytest.mark.parametrize(
    "name",
    list(gate.SCENARIOS),
    ids=[name.replace(" ", "-").replace(",", "") for name in gate.SCENARIOS],
)
def test_scenario_yields_its_expected_findings(tmp_path: Path, name: str) -> None:
    expected = gate.SCENARIOS[name][3]
    report = gate.run_scenario(tmp_path, name)
    assert len(report.findings) == expected, report.findings


def test_self_test_passes_on_the_shipped_gate() -> None:
    assert gate.self_test() == []


def test_report_names_what_it_measured(tmp_path: Path) -> None:
    report = gate.run_scenario(tmp_path, "a lesson changes, the version stays")
    assert report.changed_files == 1
    assert report.sets_checked == 1


def test_no_lesson_change_checks_no_set(tmp_path: Path) -> None:
    report = gate.run_scenario(tmp_path, "no lesson changes")
    assert report.sets_checked == 0
    assert report.findings == []


def test_a_set_the_base_does_not_carry_has_nothing_to_raise(tmp_path: Path) -> None:
    repo = gate.scenario_repo(tmp_path)
    manifest = yaml.safe_load((repo / gate.ROOT_MANIFEST).read_text(encoding="utf-8"))
    manifest["sets"].append({"id": "fresh", "path": "sets/en/fresh", "version": "1.0.0"})
    (repo / gate.ROOT_MANIFEST).write_text(yaml.safe_dump(manifest), encoding="utf-8")
    lessons = repo / "sets/en/fresh/lessons"
    lessons.mkdir(parents=True)
    (lessons / "01-start.json").write_text('{"id": "start"}\n', encoding="utf-8")
    (repo / "sets/en/fresh/manifest.yaml").write_text(
        yaml.safe_dump({"sets": [{"id": "fresh", "path": "sets/en/fresh", "version": "1.0.0"}]}),
        encoding="utf-8",
    )
    gate._commit(repo, "a new set")

    report = gate.check(repo, "main")

    assert report.sets_checked == 0
    assert report.findings == []


def test_a_version_that_is_not_dotted_numbers_is_a_finding(tmp_path: Path) -> None:
    repo = gate.scenario_repo(tmp_path)
    gate._write_set(repo, "1.0.1-beta", "1.0.1-beta", '{"id": "intro", "x": 1}\n')
    gate._commit(repo, "odd version")

    report = gate.check(repo, "main")

    assert len(report.findings) == 1
    assert "cannot compare" in report.findings[0]


def test_a_deleted_lesson_counts_as_a_change(tmp_path: Path) -> None:
    repo = gate.scenario_repo(tmp_path)
    (repo / gate._SET_PATH / "lessons" / "01-intro.json").unlink()
    gate._commit(repo, "lesson removed, version kept")

    report = gate.check(repo, "main")

    assert report.sets_checked == 1
    assert len(report.findings) == 1


def test_an_unknown_base_fails_closed(tmp_path: Path) -> None:
    repo = gate.scenario_repo(tmp_path)
    with pytest.raises(gate.GateError):
        gate.check(repo, "no-such-branch")


def test_a_root_manifest_without_sets_fails_closed(tmp_path: Path) -> None:
    repo = gate.scenario_repo(tmp_path)
    (repo / gate.ROOT_MANIFEST).write_text("name: broken\n", encoding="utf-8")
    gate._commit(repo, "manifest without sets")
    with pytest.raises(gate.GateError):
        gate.check(repo, "main")


def test_main_exits_1_and_prints_its_counts_on_a_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = gate.scenario_repo(tmp_path)
    gate._write_set(repo, "1.0.0", "1.0.0", '{"id": "intro", "x": 1}\n')
    gate._commit(repo, "lesson changed, version kept")
    monkeypatch.chdir(repo)

    status = gate.main(["--base", "main"])

    out = capsys.readouterr().out
    assert status == 1
    assert "1 changed file(s) against main, 1 set(s) with changed lessons checked, 1 finding(s)" in out


def test_main_exits_2_when_it_cannot_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = gate.scenario_repo(tmp_path)
    monkeypatch.chdir(repo)
    assert gate.main(["--base", "no-such-branch"]) == 2
