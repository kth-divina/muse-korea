"""Exercise detached CLI startup without launching a browser or contacting a site."""

import json
import stat
import sys
from types import SimpleNamespace

from muse_korea import cli


def test_detach_starts_worker_after_creating_private_event_log(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("MUSE_KR_HOME", str(tmp_path))
    run = tmp_path / "run-v3" / "naver"
    launched = []

    def fake_worker(command, **options):
        job_id = command[command.index("--run-id") + 1]
        event_log = run / job_id / "events.jsonl"
        assert event_log.read_bytes() == b""
        assert stat.S_IMODE(event_log.stat().st_mode) == 0o600
        assert options["start_new_session"] is True
        assert options["stderr"] == cli.subprocess.DEVNULL
        launched.append(command)
        event_log.write_text(json.dumps({"event": "already_logged_in", "service": "naver",
                                         "verified": True, "run_id": job_id}) + "\n", encoding="utf-8")
        return SimpleNamespace(pid=12345)

    monkeypatch.setattr(cli.subprocess, "Popen", fake_worker)
    assert cli.main(["login", "naver", "--detach", "--json"]) == 0
    assert not (tmp_path / "login.log").exists()
    assert len(launched) == 1
    assert launched[0][:6] == [sys.executable, "-m", "muse_korea", "login", "naver", "--worker"]
    job_id = json.loads((run / "latest.json").read_text())["id"]
    assert json.loads((run / job_id / "worker.json").read_text())["pid"] == 12345
    assert json.loads(capsys.readouterr().out) == {"event": "already_logged_in", "service": "naver", "verified": True, "run_id": job_id}
