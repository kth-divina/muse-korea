"""Normal detached jobs must not consume or overwrite each other's results."""

import json
from types import SimpleNamespace

import pytest

from muse_korea import cli, runs
from muse_korea.locking import profile_lock


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path))


def test_two_detached_runs_keep_independent_results(monkeypatch, capsys, tmp_path):
    jobs = []

    def log(job_id: str, **event):
        path = tmp_path / "run-v3" / "naver" / job_id / "events.jsonl"
        with path.open("a", encoding="utf-8") as output:
            output.write(json.dumps({"service": "naver", "run_id": job_id, **event}) + "\n")

    def start_worker(command, **_):
        assert "--run-id" in command, "the worker must address a unique run"
        job_id = command[command.index("--run-id") + 1]
        jobs.append(job_id)
        log(job_id, event="qr", n=1)
        return SimpleNamespace(pid=12345)

    monkeypatch.setattr(cli.subprocess, "Popen", start_worker)
    monkeypatch.setattr(cli.time, "sleep", lambda *_: None)

    for _ in range(2):
        assert cli.main(["login", "naver", "--detach", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["run_id"] == jobs[-1]
    assert jobs[0] != jobs[1]

    log(jobs[0], event="logged_in", verified=True)
    log(jobs[1], event="unverified", reason="unverified")
    assert cli.main(["wait", "naver", "--json"]) == 3
    second = json.loads(capsys.readouterr().out)
    assert (second["run_id"], second["event"]) == (jobs[1], "unverified")
    assert cli.main(["wait", "naver", "--run-id", jobs[0], "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert (first["run_id"], first["event"]) == (jobs[0], "logged_in")


def test_worker_without_allocated_job_does_not_open_browser(monkeypatch, capsys):
    def unexpected(_):
        pytest.fail("No worker state or browser may be used without a job")

    monkeypatch.setattr(cli, "_session", unexpected)
    assert cli.main(["login", "naver", "--worker", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "run_not_found"


def test_wait_does_not_report_pre_upgrade_history_as_current(capsys, tmp_path, monkeypatch):
    legacy = tmp_path / "run" / "naver.status-v2.jsonl"
    legacy.parent.mkdir()
    legacy.write_text('{"service":"naver","event":"logged_in","verified":true}\n', encoding="utf-8")
    monkeypatch.setattr(cli.time, "sleep", lambda *_: None)
    assert cli.main(["wait", "naver", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "run_not_found"


def test_run_rejects_a_result_assigned_to_another_run(capsys):
    old = runs.create("naver")
    newer = runs.create("naver")
    newer.events.write_text(json.dumps({"run_id": old.id, "service": "naver", "event": "logged_in", "verified": True}) + "\n")
    assert cli.main(["wait", "naver", "--run-id", newer.id, "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "not_running"


@pytest.mark.parametrize("detach", [[], ["--detach"]])
def test_unconfigured_login_fails_before_browser_or_worker(monkeypatch, capsys, detach):
    def unexpected(*_, **__):
        pytest.fail("A manual-only service must not launch a browser or a worker")

    monkeypatch.setattr(cli, "_session", unexpected)
    monkeypatch.setattr(cli.subprocess, "Popen", unexpected)
    assert cli.main(["login", "--url", "https://example.invalid/login", *detach, "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "manual_login"


def test_concurrent_login_refuses_to_open_another_browser_job(monkeypatch, capsys):
    def unexpected(_):
        pytest.fail("A second login must not touch the in-use profile")

    monkeypatch.setattr(cli, "_session", unexpected)
    with profile_lock("login-worker", timeout=0):
        assert cli.main(["login", "naver", "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["reason"] == "login_busy"


def test_unregistered_logout_does_not_touch_a_profile(monkeypatch, capsys):
    def unexpected(_):
        pytest.fail("Unregistered logout must not open a browser")

    monkeypatch.setattr(cli, "_session", unexpected)
    assert cli.main(["logout", "--url", "https://example.invalid/account"]) == 1
    assert "등록된 서비스만" in capsys.readouterr().err


def test_worker_id_cannot_be_used_to_append_a_second_result(monkeypatch, capsys):
    from contextlib import nullcontext

    run = runs.create("naver")
    monkeypatch.setattr(cli, "_session", lambda _: nullcontext((None, {})))
    monkeypatch.setattr(cli, "_prepare", lambda *_: None)

    def finish(_ctx, _service, emit, **_):
        emit("timeout", service="naver")
        return 2

    monkeypatch.setattr(cli.flow, "login", finish)
    args = ["login", "naver", "--worker", "--run-id", run.id, "--json"]
    assert cli.main(args) == 2
    assert cli.main(args) == 1
    assert [record["event"] for record in runs.read_events(run)] == ["timeout"]
    replies = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert replies[-1]["reason"] == "run_started"
