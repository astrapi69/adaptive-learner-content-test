#!/usr/bin/env python3
"""Repository-owned quality decisions, read by the template-owned workflows.

The CI workflows come from the content template and are identical in every
repository, so that a divergence check can hold them. Three decisions are not
identical across repositories, and they live in the repository's own
``.github/quality-state.json`` instead of in a workflow edit:

* ``prose_gate.blocking``: whether a prose finding fails the PR. A repository
  with a backlog from before the gate records ``false`` with a date and a
  reason; its cleanup PR sets it back (or deletes the file). Absent means
  blocking. A broken gate (exit code other than 0 or 1) is never masked.
* ``accepted_warnings``: author warnings a repository has decided to keep, with
  the date, the reason, an optional link to the decision, and the identities
  of the elements it covers. A decision that cannot be read off the state is
  a backlog three months later: the warning summary shows the decision next to
  the number, and compares the recorded elements with the current ones, so
  "still the same 105" is a set comparison, not a count. An error cannot be
  accepted: it blocks the gate. When the engine raises an accepted rule to an
  error, its ID changes tier (``W-X`` becomes ``E-X``); the runner prints the
  engine's rename table, so the record is still recognized under its old name
  and the summary reports the raise instead of calling the findings resolved.
* ``blocking_warnings``: warning rules this repository treats as blocking,
  each with the date and the reason (#83). The engine runner never fails on a
  warning, so without this a repository could make a warning block its own CI
  only by writing the rule again as an error. A finding of a listed rule that
  no ``accepted_warnings`` record covers fails the warnings step. Only a
  warning can be listed; an error blocks anyway.

Commands (all write Markdown for the job summary to stdout):

    python3 scripts/quality_state.py prose --status N --report FILE
        exit code: what the prose step should exit with
    python3 scripts/quality_state.py warnings FILE
        exit code: 1 when a listed blocking warning has a finding that is not
        accepted, 0 otherwise
    python3 scripts/quality_state.py accept RULE FILE --reason TEXT [--decision URL] [--since DATE]
        records the current findings of RULE as accepted

Every command exits 2 when the state file or its input cannot be read: a
decision that cannot be read is never taken for "nothing to block".
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

STATE_PATH = Path(".github/quality-state.json")
TABLE_ROWS = 50

FINDING_LINE = re.compile(r"^(?P<path>[^ ].*?):(?P<line>\d+): ")
RULE_ID = r"[EW]-[A-Z0-9-]+"
WARNING_ID = re.compile(r"W-[A-Z0-9-]+")
ISSUE_FILE = re.compile(r"^(?:WARN|✗) (?P<path>\S+)")
ISSUE_ENTRY = re.compile(rf"^\s+\[(?P<rule>{RULE_ID})\] (?P<pointer>\S+)")
RENAMED_LINE = re.compile(rf"^RENAMED (?P<retired>{RULE_ID}) -> (?P<current>{RULE_ID})$")
STEP_POINTER = re.compile(r"^/steps/(?P<index>\d+)/exercise")


# --- the state file -----------------------------------------------------------


def load_state(path: Path = STATE_PATH) -> dict:
    """The parsed state, ``{}`` when the file is absent. A malformed file raises:
    a quality decision that cannot be read must not silently become a default."""
    if not path.exists():
        return {}
    state = json.loads(path.read_text(encoding="utf-8"))
    gate = state.get("prose_gate")
    if gate is not None:
        if not isinstance(gate.get("blocking"), bool):
            raise ValueError(f"{path}: prose_gate.blocking must be true or false")
        if gate["blocking"] is False and not (gate.get("since") and gate.get("reason")):
            raise ValueError(f"{path}: a non-blocking prose gate needs 'since' and 'reason'")
    for entry in state.get("accepted_warnings", []):
        missing = [key for key in ("rule", "since", "reason", "ids") if key not in entry]
        if missing:
            raise ValueError(f"{path}: accepted warning {entry.get('rule', '?')} needs {', '.join(missing)}")
        if is_error(entry["rule"]):
            raise ValueError(f"{path}: {_refusal(entry['rule'])}")
    _check_blocking(state.get("blocking_warnings", []), path)
    return state


def _check_blocking(entries: object, path: Path) -> None:
    """Raise ValueError unless every blocking entry names a warning, a date and
    a reason."""
    if not isinstance(entries, list):
        raise ValueError(f"{path}: blocking_warnings must be a list")
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: every blocking warning is an object with rule, since and reason")
        missing = [key for key in ("rule", "since", "reason") if not entry.get(key)]
        if missing:
            raise ValueError(f"{path}: blocking warning {entry.get('rule', '?')} needs {', '.join(missing)}")
        if not WARNING_ID.fullmatch(entry["rule"]):
            raise ValueError(f"{path}: {entry['rule']} is not a warning; only a W- rule can be made blocking")


# --- the prose gate -----------------------------------------------------------


def prose_exit_code(state: dict, gate_status: int) -> int:
    """What the prose step exits with. Findings (exit 1) block unless the state
    records a backlog; anything else the gate returns passes through."""
    if gate_status != 1:
        return gate_status
    return 1 if state.get("prose_gate", {}).get("blocking", True) else 0


def prose_report(output: str, state: dict, gate_status: int) -> str:
    """Markdown for the job summary: findings per file, the backlog decision
    when there is one, and the gate's totals line last."""
    per_file = Counter(
        match.group("path") for line in output.splitlines() if (match := FINDING_LINE.match(line))
    )
    lines = ["### Prose gate", ""]
    gate = state.get("prose_gate", {})
    if gate_status == 1 and gate.get("blocking") is False:
        lines += [f"**Non-blocking since {gate['since']}:** {gate['reason']}", ""]
    if per_file:
        lines += ["| file | findings |", "|---|---|"]
        ranked = per_file.most_common()
        lines += [f"| `{path}` | {count} |" for path, count in ranked[:TABLE_ROWS]]
        if len(ranked) > TABLE_ROWS:
            lines.append(f"| ... and {len(ranked) - TABLE_ROWS} more file(s) | |")
        lines.append("")
    totals = [line for line in output.splitlines() if line.startswith(("PROSE GATE:", "prose gate:"))]
    if totals:
        lines.append(totals[-1])
    return "\n".join(lines) + "\n"


# --- warnings -----------------------------------------------------------------


@dataclass(frozen=True)
class Finding:
    path: str
    rule: str
    pointer: str


@dataclass
class AcceptedStatus:
    new: list[str] = field(default_factory=list)
    resolved: list[str] = field(default_factory=list)

    @property
    def unchanged(self) -> bool:
        return not self.new and not self.resolved


def is_error(rule: str) -> bool:
    """Whether a rule ID names an error: its tier is its prefix, ``E-`` blocks."""
    return rule.startswith("E-")


def _refusal(rule: str) -> str:
    return f"{rule} is an error: it blocks the gate and cannot be accepted"


def parse_findings(output: str) -> list[Finding]:
    """Every finding in the engine runner's --warnings output, warnings
    (``WARN`` blocks) and errors (``✗`` blocks) alike. An error line without a
    rule ID, as an older runner prints it, is skipped."""
    findings, current = [], None
    for line in output.splitlines():
        if match := ISSUE_FILE.match(line):
            current = match.group("path")
        elif current and (match := ISSUE_ENTRY.match(line)):
            findings.append(Finding(current, match.group("rule"), match.group("pointer")))
    return findings


def parse_renames(output: str) -> dict[str, str]:
    """The engine's rename table as the runner prints it: every retired rule
    ID mapped to the ID its rule carries now. Empty when the runner printed
    none; a rename is never guessed from a shared name."""
    return {
        match.group("retired"): match.group("current")
        for line in output.splitlines()
        if (match := RENAMED_LINE.match(line))
    }


def element_key(finding: Finding, root: Path) -> str:
    """The identity of the element a warning is about: the exercise's
    stable_id (or its id before minting) when the pointer lands on one, else
    file and pointer. A stable_id survives reordering; a pointer does not."""
    fallback = f"{finding.path}#{finding.pointer}"
    match = STEP_POINTER.match(finding.pointer)
    if not match or not finding.path.endswith(".json"):
        return fallback
    try:
        lesson = json.loads((root / finding.path).read_text(encoding="utf-8"))
        exercise = lesson["steps"][int(match.group("index"))]["exercise"]
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return fallback
    return exercise.get("stable_id") or exercise.get("id") or fallback


def compare_accepted(accepted: dict, current: set[str]) -> AcceptedStatus:
    """What changed since the decision was recorded, as sets of elements."""
    recorded = set(accepted["ids"])
    return AcceptedStatus(new=sorted(current - recorded), resolved=sorted(recorded - current))


def _status_text(status: AcceptedStatus) -> str:
    if status.unchanged:
        return "as accepted"
    parts = []
    if status.new:
        parts.append(f"{len(status.new)} new: {', '.join(status.new[:5])}{' ...' if len(status.new) > 5 else ''}")
    if status.resolved:
        parts.append(f"{len(status.resolved)} resolved, update the record")
    return "; ".join(parts)


def _raised_text(current_rule: str, count: int) -> str:
    if count == 0:
        return f"raised to `{current_rule}`: no findings left, remove the record"
    noun = "finding" if count == 1 else "findings"
    return f"raised to `{current_rule}`: an error blocks the gate, the acceptance no longer applies ({count} {noun})"


def warnings_report(output: str, state: dict, root: Path = Path(".")) -> str:
    """Markdown for the job summary: warnings per rule, each accepted rule with
    its decision next to the number and a set comparison against the record.
    An accepted rule the engine has since raised to an error keeps its row
    under the recorded name and says so; other errors stay out of the table."""
    findings = parse_findings(output)
    renames = parse_renames(output)
    per_rule = Counter(finding.rule for finding in findings)
    accepted = {entry["rule"]: entry for entry in state.get("accepted_warnings", [])}
    warned = {rule for rule in per_rule if not is_error(rule)}
    tier = "the listed ones blocking" if state.get("blocking_warnings") else "non-blocking"
    lines = [f"### Author lints (warnings, {tier})", "", "| rule | count | accepted | status |", "|---|---|---|---|"]
    for rule in sorted(warned | set(accepted), key=lambda r: (-per_rule[renames.get(r, r)], r)):
        entry = accepted.get(rule)
        if entry is None:
            lines.append(f"| `{rule}` | {per_rule[rule]} | - | |")
            continue
        current_rule = renames.get(rule, rule)
        if is_error(current_rule):
            status_text = _raised_text(current_rule, per_rule[current_rule])
        else:
            current = {element_key(f, root) for f in findings if f.rule == rule}
            status_text = _status_text(compare_accepted(entry, current))
        lines.append(f"| `{rule}` | {per_rule[current_rule]} | {len(entry['ids'])} since {entry['since']} | {status_text} |")
    if accepted:
        lines += ["", "**Accepted warnings**", ""]
        for rule, entry in sorted(accepted.items()):
            link = f" ([decision]({entry['decision']}))" if entry.get("decision") else ""
            lines.append(f"- `{rule}` since {entry['since']}: {entry['reason']}{link}")
    lines += _blocking_lines(state, blocking_findings(output, state, root), renames)
    return "\n".join(lines) + "\n"


def blocking_findings(output: str, state: dict, root: Path = Path(".")) -> dict[str, list[str]]:
    """Per listed blocking rule, the elements with a finding that no
    ``accepted_warnings`` record covers; a rule without such an element is
    left out. A listed rule the engine has since raised to an error is left out
    too: its findings block the gate as errors already."""
    findings = parse_findings(output)
    renames = parse_renames(output)
    accepted = {entry["rule"]: set(entry["ids"]) for entry in state.get("accepted_warnings", [])}
    blocking: dict[str, list[str]] = {}
    for entry in state.get("blocking_warnings", []):
        rule = entry["rule"]
        current_rule = renames.get(rule, rule)
        if is_error(current_rule):
            continue
        covered = accepted.get(rule, set()) | accepted.get(current_rule, set())
        found = {element_key(f, root) for f in findings if f.rule == current_rule}
        if left := sorted(found - covered):
            blocking[rule] = left
    return blocking


def _blocking_lines(state: dict, blocking: dict[str, list[str]], renames: dict[str, str]) -> list[str]:
    """The summary section of the blocking rules: each with its decision and
    what is left, so a red step says why on the summary page."""
    entries = state.get("blocking_warnings", [])
    if not entries:
        return []
    lines = ["", "**Blocking warnings** (a finding no accepted record covers fails this step)", ""]
    for entry in entries:
        rule = entry["rule"]
        current_rule = renames.get(rule, rule)
        if is_error(current_rule):
            status = f"raised to `{current_rule}`: it blocks as an error, remove the entry"
        elif left := blocking.get(rule):
            status = f"**{len(left)} blocking**: {', '.join(left[:5])}{' ...' if len(left) > 5 else ''}"
        else:
            status = "nothing left that blocks"
        lines.append(f"- `{rule}` since {entry['since']}: {entry['reason']}. {status}")
    return lines


def accept_warnings(state: dict, rule: str, output: str, root: Path, reason: str, since: str, decision: str | None = None) -> dict:
    """The state with the current findings of ``rule`` recorded as accepted,
    under the ID the rule carries now. Raises ValueError for an error, also for
    the old name of a rule the engine has since raised to one."""
    current_rule = parse_renames(output).get(rule, rule)
    if is_error(current_rule):
        raise ValueError(_refusal(current_rule))
    ids = sorted({element_key(f, root) for f in parse_findings(output) if f.rule == current_rule})
    entry = {"rule": current_rule, "count": len(ids), "since": since, "reason": reason}
    if decision:
        entry["decision"] = decision
    entry["ids"] = ids
    kept = [e for e in state.get("accepted_warnings", []) if e["rule"] != current_rule]
    return {**state, "accepted_warnings": kept + [entry]}


# --- command line -------------------------------------------------------------


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    prose = commands.add_parser("prose")
    prose.add_argument("--status", type=int, required=True)
    prose.add_argument("--report", type=Path, required=True)
    warnings = commands.add_parser("warnings")
    warnings.add_argument("output", type=Path)
    accept = commands.add_parser("accept")
    accept.add_argument("rule")
    accept.add_argument("output", type=Path)
    accept.add_argument("--reason", required=True)
    accept.add_argument("--decision")
    accept.add_argument("--since", default=datetime.date.today().isoformat())
    args = parser.parse_args(argv)

    try:
        state = load_state()
        text = (args.report if args.command == "prose" else args.output).read_text(encoding="utf-8")
    except (OSError, ValueError) as unreadable:
        print(f"quality-state: cannot read its input: {unreadable}", file=sys.stderr)
        return 2
    if args.command == "prose":
        sys.stdout.write(prose_report(text, state, args.status))
        return prose_exit_code(state, args.status)
    if args.command == "warnings":
        sys.stdout.write(warnings_report(text, state))
        return 1 if blocking_findings(text, state) else 0
    try:
        updated = accept_warnings(state, args.rule, text, Path("."),
                                  reason=args.reason, since=args.since, decision=args.decision)
    except ValueError as refusal:
        parser.error(str(refusal))
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    entry = updated["accepted_warnings"][-1]
    print(f"recorded {entry['count']} accepted {entry['rule']} finding(s) in {STATE_PATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
