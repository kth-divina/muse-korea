"""에이전트 스킬(SKILL.md)을 ~/.agents/skills/muse-korea 에 설치한다."""
from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent


def bundled() -> Path | None:
    for path in (HERE / "SKILL.md", HERE.parents[1] / "skills" / "muse-korea" / "SKILL.md"):
        if path.is_file():
            return path
    return None


def target() -> Path:
    root = Path(os.environ.get("MUSE_KR_SKILLS") or Path.home() / ".agents" / "skills")
    return root / "muse-korea" / "SKILL.md"


def install() -> tuple[str, Path]:
    source, dest = bundled(), target()
    if source is None:
        return "no-source", dest
    data = source.read_bytes()
    if dest.exists() and dest.read_bytes() == data:
        return "current", dest
    existed = dest.exists()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return ("updated" if existed else "installed"), dest
