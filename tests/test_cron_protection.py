"""Installing or removing Muse's schedule must preserve unrelated reservations."""

import os
from subprocess import CompletedProcess

import pytest

from muse_korea import cli, cron


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path / "muse folder"))
    monkeypatch.setattr(cron.shutil, "which", lambda name: f"/fixture/{name}")


def fake_crontab(monkeypatch, *reads):
    source = iter(reads)
    calls = []

    def run(args, **kwargs):
        calls.append((args[-1], kwargs.get("input")))
        if args[-1] == "-l":
            status, output, error = next(source)
            if kwargs.get("text"):
                output, error = (value.decode("utf-8") for value in (output, error))
            return CompletedProcess(args, status, output, error)
        return CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(cron.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("action", ["--install", "--uninstall"])
@pytest.mark.parametrize("read", [
    (1, b"", b"permission denied"),
    (1, b"", b""),
    (1, b"", b"no crontab for another-user\n"),
    (1, b"30 2 * * * /opt/backup\n", b"could not finish reading"),
])
def test_unknown_read_failure_never_writes(monkeypatch, capsys, action, read):
    calls = fake_crontab(monkeypatch, read)
    assert cli.main(["keepalive", action]) == 1
    assert calls == [("-l", None)]
    streams = capsys.readouterr()
    assert not streams.out
    assert "기존 예약" in streams.err
    assert "/opt/backup" not in streams.err


def test_absence_is_distinct_from_failure_and_allows_first_install(monkeypatch, capsys):
    pwd = pytest.importorskip("pwd")
    user = pwd.getpwuid(os.getuid()).pw_name
    absent = (1, b"", f"no crontab for {user}\n".encode())
    calls = fake_crontab(monkeypatch, absent, absent)
    assert cli.main(["keepalive", "--install"]) == 0
    assert [arg for arg, _ in calls] == ["-l", "-l", "-"]
    assert calls[-1][1].endswith(b"# muse-korea-keepalive\n")
    assert "예약했습니다" in capsys.readouterr().out


def test_changed_schedule_between_reads_prevents_write(monkeypatch):
    first = (0, b"30 2 * * * /opt/backup\n", b"")
    second = (0, first[1] + b"42 3 * * * /opt/restore-check\n", b"")
    calls = fake_crontab(monkeypatch, first, second)
    assert cli.main(["keepalive", "--install"]) == 1
    assert calls == [("-l", None), ("-l", None)]


def test_uninstall_without_a_managed_job_never_rewrites_crontab(monkeypatch):
    only_other_jobs = (0, b"# note\n15 2 * * * /opt/backup\n", b"")
    calls = fake_crontab(monkeypatch, only_other_jobs)
    assert cli.main(["keepalive", "--uninstall"]) == 0
    assert calls == [("-l", None)]


def test_reinstall_in_same_position_does_not_rewrite_other_jobs(monkeypatch):
    entry = (cron.line(20) + "\n").encode()
    existing = (0, b"# first\n" + entry + b"SHELL=/bin/sh\n30 2 * * * /opt/backup\n", b"")
    calls = fake_crontab(monkeypatch, existing, existing)
    assert cli.main(["keepalive", "--install"]) == 0
    assert calls == [("-l", None)]


def test_uninstall_preserves_other_jobs_comments_and_bytes(monkeypatch, tmp_path):
    other_home = tmp_path / "other"
    note = b"\n# memo contains # muse-korea-keepalive\n"
    other_job = b"30 2 * * * /opt/backup # muse-korea-keepalive\n# unrelated bytes: \xff\n\n"
    other_profile = f"*/20 * * * * /bin/muse-kr keepalive >> {other_home}/keepalive.log 2>&1 {cron.TAG}\n".encode()
    preserved = note + other_job + other_profile
    owned = (cron.line(20, "/bin/muse-kr") + "\n").encode()
    snapshot = (0, note + owned + other_job + other_profile, b"")
    calls = fake_crontab(monkeypatch, snapshot, snapshot)
    assert cli.main(["keepalive", "--uninstall"]) == 0
    assert calls[-1] == ("-", preserved)
