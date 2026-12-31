"""Tests for scripts/check_app_schema.mjs.

Every other gate of a content repository validates against the pinned engine.
This one validates against the app a learner has: the schemas of the newest
adaptive-learner release. A lesson that uses a field or an enum value only a
newer engine knows passes the engine gate and is refused by that app.

The tests drive the script the way the workflow does, as ``node
scripts/check_app_schema.mjs <repository>``, against a small content
repository under ``tests/fixtures/app-schema-gate/``: the data of the
template's example set. It is a fixture and not this repository's own
``sets/``, because this file runs unchanged in every content repository, and
each has other sets. The "released" schemas are this repository's schema
mirror, cut back to what an older app release knew, so every shape in a
fixture comes from its producer and not from this file. A local HTTP server
stands in for GitHub, so nothing here needs the network.
"""
from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "check_app_schema.mjs"
FIXTURE_REPO = REPO_ROOT / "tests" / "fixtures" / "app-schema-gate"
LESSON_SCHEMA = "lesson.schema.json"
MANIFEST_SCHEMA = "content-manifest.schema.json"
EXAMPLE_LESSON = "sets/en/es-a1/lessons/01-example.json"
SET_MANIFEST = "sets/en/es-a1/manifest.yaml"


def mirror(name: str) -> dict:
    """One schema of this repository's mirror, parsed."""
    return json.loads((REPO_ROOT / "schema" / name).read_text(encoding="utf-8"))


LESSON_VERSION = mirror(LESSON_SCHEMA)["x-schema-version"]
MANIFEST_VERSION = mirror(MANIFEST_SCHEMA)["x-schema-version"]


# --- what an older release knew -------------------------------------------------


def without_enum_value(node: object, value: str) -> None:
    """Drop one value from every enum below node, in place."""
    if isinstance(node, dict):
        if isinstance(node.get("enum"), list):
            node["enum"] = [entry for entry in node["enum"] if entry != value]
        for child in node.values():
            without_enum_value(child, value)
    elif isinstance(node, list):
        for child in node:
            without_enum_value(child, value)


def older_lesson_schema() -> dict:
    """The lesson schema of a release that knows neither ``length_justification``
    nor the cloze mode ``tiles``: the two fields of the incident this gate is for."""
    schema = mirror(LESSON_SCHEMA)
    del schema["properties"]["length_justification"]
    without_enum_value(schema, "tiles")
    return schema


def older_manifest_schema() -> dict:
    """The manifest schema of a release that does not know a set's ``visibility``."""
    schema = mirror(MANIFEST_SCHEMA)
    del schema["$defs"]["ContentSet"]["properties"]["visibility"]
    return schema


# --- a content repository -------------------------------------------------------


def content_repo(tmp_path: Path) -> Path:
    """A copy of the fixture repository: a root manifest and one set with one lesson."""
    repo = tmp_path / "repo"
    shutil.copytree(FIXTURE_REPO, repo)
    return repo


def edit_lesson(repo: Path, change) -> None:
    path = repo / EXAMPLE_LESSON
    lesson = json.loads(path.read_text(encoding="utf-8"))
    change(lesson)
    path.write_text(json.dumps(lesson, ensure_ascii=False, indent=2), encoding="utf-8")


def justify_its_length(lesson: dict) -> None:
    lesson["length_justification"] = "One dialogue that loses its thread when it is split."


def answer_with_tiles(lesson: dict) -> None:
    cloze = next(step["exercise"] for step in lesson["steps"] if (step.get("exercise") or {}).get("type") == "cloze")
    cloze["cloze_mode"] = "tiles"


# --- where the schemas come from ------------------------------------------------


def schema_dir(tmp_path: Path, *, lesson: object = None, manifest: object = None) -> Path:
    """A directory holding the two schemas; a str is written as it is (a broken file)."""
    target = tmp_path / "released"
    target.mkdir()
    for name, schema in ((LESSON_SCHEMA, lesson), (MANIFEST_SCHEMA, manifest)):
        body = mirror(name) if schema is None else schema
        text = body if isinstance(body, str) else json.dumps(body)
        (target / name).write_text(text, encoding="utf-8")
    return target


class _AppHost(BaseHTTPRequestHandler):
    """Answers from the server's ``routes`` and records every request in ``seen``."""

    def do_GET(self) -> None:  # noqa: N802 - the name http.server asks for
        self.server.seen.append((self.path, {key.lower(): value for key, value in self.headers.items()}))
        status, body = self.server.routes.get(self.path, (404, b"Not Found"))
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args) -> None:
        pass


@pytest.fixture
def app_host():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _AppHost)
    server.routes = {}
    server.seen = []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


def base_url(server) -> str:
    return f"http://127.0.0.1:{server.server_address[1]}"


def host_env(server) -> dict[str, str]:
    return {"APP_RELEASE_API_URL": f"{base_url(server)}/releases/latest", "APP_RAW_BASE_URL": f"{base_url(server)}/raw"}


def as_bytes(body: object) -> bytes:
    return body.encode() if isinstance(body, str) else json.dumps(body).encode()


def publish(server, tag: str, *, lesson: object = None, manifest: object = None, latest: object = None) -> None:
    """Serve a release: the answer of "newest release" and the two schemas at its tag."""
    server.routes["/releases/latest"] = (200, as_bytes({"tag_name": tag} if latest is None else latest))
    for name, schema in ((LESSON_SCHEMA, lesson), (MANIFEST_SCHEMA, manifest)):
        server.routes[f"/raw/{tag}/schema/{name}"] = (200, as_bytes(mirror(name) if schema is None else schema))


def run_gate(repo: Path, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    clean = {key: value for key, value in os.environ.items() if key not in {"GITHUB_TOKEN", "GH_TOKEN"}}
    return subprocess.run(
        ["node", str(SCRIPT), str(repo), *args],
        capture_output=True,
        text=True,
        timeout=120,
        env={**clean, **(env or {})},
    )


def green_summary(done: subprocess.CompletedProcess) -> bool:
    """Whether the run printed a summary that reads as a pass."""
    return "0 file(s) with errors" in done.stdout


# --- it passes on content the release accepts, and says what it measured --------


def test_content_the_newest_release_accepts_passes_and_the_report_names_what_was_measured(tmp_path, app_host):
    publish(app_host, "v9.9.9")

    done = run_gate(content_repo(tmp_path), env=host_env(app_host))

    assert done.returncode == 0, done.stderr
    assert "adaptive-learner v9.9.9" in done.stdout
    assert f"lesson schema {LESSON_VERSION}" in done.stdout
    assert f"manifest schema {MANIFEST_VERSION}" in done.stdout
    assert "1 lesson(s), 2 manifest(s) checked - 0 file(s) with errors" in done.stdout


def test_the_counts_follow_the_content(tmp_path):
    repo = content_repo(tmp_path)
    shutil.copy(repo / EXAMPLE_LESSON, repo / "sets/en/es-a1/lessons/02-more.json")
    shutil.copytree(repo / "sets/en/es-a1", repo / "sets/en/es-a2")

    done = run_gate(repo, "--schema-dir", str(schema_dir(tmp_path)))

    assert done.returncode == 0, done.stderr
    assert "4 lesson(s), 3 manifest(s) checked - 0 file(s) with errors" in done.stdout


def test_a_pinned_release_is_read_without_asking_for_the_newest(tmp_path, app_host):
    publish(app_host, "v8.8.8")
    del app_host.routes["/releases/latest"]

    done = run_gate(content_repo(tmp_path), "--release", "v8.8.8", env=host_env(app_host))

    assert done.returncode == 0, done.stderr
    assert "adaptive-learner v8.8.8" in done.stdout
    assert "/releases/latest" not in [path for path, _headers in app_host.seen]


# --- it detects what the release rejects ----------------------------------------


@pytest.mark.parametrize(
    ("change", "named"),
    [
        pytest.param(justify_its_length, "must NOT have additional properties (length_justification)", id="a field the release does not know"),
        pytest.param(answer_with_tiles, "cloze_mode must be equal to one of the allowed values (type, select, multiselect)", id="an enum value the release does not know"),
    ],
)
def test_a_lesson_the_newest_release_rejects_fails_the_gate(tmp_path, app_host, change, named):
    publish(app_host, "v2.19.0", lesson=older_lesson_schema())
    repo = content_repo(tmp_path)
    edit_lesson(repo, change)

    done = run_gate(repo, env=host_env(app_host))

    assert done.returncode == 1
    assert f"FAIL {EXAMPLE_LESSON}" in done.stderr
    assert named in done.stderr
    assert "adaptive-learner v2.19.0 does not accept" in done.stderr
    assert "1 lesson(s), 2 manifest(s) checked - 1 file(s) with errors" in done.stdout


def test_the_same_lesson_passes_once_a_release_knows_the_field_and_the_value(tmp_path, app_host):
    publish(app_host, "v9.9.9")
    repo = content_repo(tmp_path)
    edit_lesson(repo, justify_its_length)
    edit_lesson(repo, answer_with_tiles)

    done = run_gate(repo, env=host_env(app_host))

    assert done.returncode == 0, done.stderr


def test_a_finding_is_reported_once_without_the_noise_of_the_null_branch(tmp_path):
    repo = content_repo(tmp_path)
    edit_lesson(repo, answer_with_tiles)

    done = run_gate(repo, "--schema-dir", str(schema_dir(tmp_path, lesson=older_lesson_schema())))

    assert done.returncode == 1
    assert done.stderr.count("cloze_mode") == 1
    assert "must be null" not in done.stderr
    assert "must match a schema in anyOf" not in done.stderr


def test_a_manifest_field_the_newest_release_does_not_know_fails_the_gate(tmp_path):
    released = schema_dir(tmp_path, manifest=older_manifest_schema())

    done = run_gate(content_repo(tmp_path), "--schema-dir", str(released))

    assert done.returncode == 1
    assert "FAIL manifest.yaml" in done.stderr
    assert f"FAIL {SET_MANIFEST}" in done.stderr
    assert "must NOT have additional properties (visibility)" in done.stderr
    assert "1 lesson(s), 2 manifest(s) checked - 2 file(s) with errors" in done.stdout


def test_a_lesson_that_is_not_json_is_a_finding_not_a_pass(tmp_path):
    repo = content_repo(tmp_path)
    (repo / EXAMPLE_LESSON).write_text('{"id": "cut off', encoding="utf-8")

    done = run_gate(repo, "--schema-dir", str(schema_dir(tmp_path)))

    assert done.returncode == 1
    assert f"FAIL {EXAMPLE_LESSON}" in done.stderr
    assert "not valid JSON" in done.stderr


# --- it fails closed: "could not check" is never "nothing found" ----------------


def unknown_field_accepted(name: str) -> dict:
    schema = mirror(name)
    schema["additionalProperties"] = True
    return schema


def with_a_format(name: str) -> dict:
    schema = mirror(name)
    schema["properties"]["description"] = {"type": "string", "format": "uri"}
    return schema


def unversioned(name: str) -> dict:
    schema = mirror(name)
    del schema["x-schema-version"]
    return schema


BROKEN_SOURCES = [
    pytest.param({"latest_status": 404}, id="the newest release cannot be read"),
    pytest.param({"latest": "<html>rate limited</html>"}, id="the release answer is not JSON"),
    pytest.param({"latest": {"name": "2.19.0"}}, id="the release answer names no tag"),
    pytest.param({"latest": {"tag_name": "../../main"}}, id="the tag is not a version tag"),
    pytest.param({"lesson_status": 404}, id="the lesson schema is not at the tag"),
    pytest.param({"manifest": "<html>not a schema</html>"}, id="the manifest schema is not JSON"),
    pytest.param({"lesson": {"type": 12, "x-schema-version": "1.0"}}, id="the lesson schema does not compile"),
    pytest.param({"lesson": {}}, id="an empty document stands in for the lesson schema"),
    pytest.param({"manifest": unversioned(MANIFEST_SCHEMA)}, id="the manifest schema names no version"),
    pytest.param({"lesson": unknown_field_accepted(LESSON_SCHEMA)}, id="the lesson schema accepts a field it does not know"),
    pytest.param({"manifest": unknown_field_accepted(MANIFEST_SCHEMA)}, id="the manifest schema accepts a field it does not know"),
    pytest.param({"lesson": with_a_format(LESSON_SCHEMA)}, id="the lesson schema uses a format this gate does not check"),
]


@pytest.mark.parametrize("broken", BROKEN_SOURCES)
def test_a_release_that_cannot_be_read_fails_the_gate_closed(tmp_path, app_host, broken):
    tag = "v9.9.9"
    publish(app_host, tag, lesson=broken.get("lesson"), manifest=broken.get("manifest"), latest=broken.get("latest"))
    if "latest_status" in broken:
        app_host.routes["/releases/latest"] = (broken["latest_status"], b"Not Found")
    if "lesson_status" in broken:
        app_host.routes[f"/raw/{tag}/schema/{LESSON_SCHEMA}"] = (broken["lesson_status"], b"Not Found")

    done = run_gate(content_repo(tmp_path), env=host_env(app_host))

    assert done.returncode == 2, done.stdout + done.stderr
    assert "cannot check" in done.stderr
    assert not green_summary(done)


def test_a_host_that_does_not_answer_fails_the_gate_closed(tmp_path):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        closed_port = probe.getsockname()[1]
    nowhere = f"http://127.0.0.1:{closed_port}"

    done = run_gate(
        content_repo(tmp_path),
        env={"APP_RELEASE_API_URL": f"{nowhere}/releases/latest", "APP_RAW_BASE_URL": f"{nowhere}/raw"},
    )

    assert done.returncode == 2, done.stdout + done.stderr
    assert "cannot check" in done.stderr
    assert not green_summary(done)


@pytest.mark.parametrize("missing", [LESSON_SCHEMA, MANIFEST_SCHEMA])
def test_a_schema_directory_without_one_of_the_schemas_fails_the_gate_closed(tmp_path, missing):
    released = schema_dir(tmp_path)
    (released / missing).unlink()

    done = run_gate(content_repo(tmp_path), "--schema-dir", str(released))

    assert done.returncode == 2, done.stdout + done.stderr
    assert "cannot check" in done.stderr
    assert not green_summary(done)


def test_a_release_argument_that_is_not_a_version_tag_is_refused(tmp_path, app_host):
    publish(app_host, "v9.9.9")

    done = run_gate(content_repo(tmp_path), "--release", "develop", env=host_env(app_host))

    assert done.returncode == 2, done.stdout + done.stderr
    assert "cannot check" in done.stderr
    assert app_host.seen == []


def test_a_repository_without_a_root_manifest_fails_the_gate_closed(tmp_path):
    repo = content_repo(tmp_path)
    (repo / "manifest.yaml").unlink()

    done = run_gate(repo, "--schema-dir", str(schema_dir(tmp_path)))

    assert done.returncode == 2, done.stdout + done.stderr
    assert "cannot check" in done.stderr
    assert not green_summary(done)


def test_listed_sets_without_a_single_lesson_fail_the_gate_closed(tmp_path):
    repo = content_repo(tmp_path)
    shutil.rmtree(repo / "sets/en/es-a1/lessons")

    done = run_gate(repo, "--schema-dir", str(schema_dir(tmp_path)))

    assert done.returncode == 2, done.stdout + done.stderr
    assert "cannot check" in done.stderr
    assert not green_summary(done)


# --- the token stays with GitHub -------------------------------------------------


def test_the_token_is_not_sent_to_a_host_that_is_not_github(tmp_path, app_host):
    publish(app_host, "v9.9.9")

    done = run_gate(content_repo(tmp_path), env={**host_env(app_host), "GITHUB_TOKEN": "placeholder-not-a-token"})

    assert done.returncode == 0, done.stderr
    assert len(app_host.seen) == 3
    assert all("authorization" not in headers for _path, headers in app_host.seen)
