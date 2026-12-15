"""Undo the last coding task, even after Mira was restarted.

Every file the coder changes is backed up (in ~/.mira/backups) together with a small
manifest, so the whole task can be put back later: "Mira, undo the code changes".
(The normal "undo" only works until Mira is closed.)
"""
from pathlib import Path

BACKUP_ROOT = Path.home() / ".mira" / "backups"
PROJECTS_FILE = Path.home() / ".mira" / "projects.json"

PLUGIN = {
    "name": "code_undo",
    "description": ("Reverts the LAST coding task Mira did in a project (all the files it changed or "
                    "created), even if Mira was restarted since. Use when the user asks to undo or "
                    "revert the code changes Mira made in their project."),
    "parameters": {
        "type": "OBJECT",
        "properties": {"project_path": {"type": "STRING",
                                        "description": "Project folder; empty = the last project used"}},
        "required": [],
    },
}


def _last_project() -> str:
    try:
        import json
        return str(json.loads(PROJECTS_FILE.read_text(encoding="utf-8")).get("last", ""))
    except Exception:
        return ""


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import coder_tools as ct
    given = str((parameters or {}).get("project_path", "")).strip().strip('"')
    path = Path(given).expanduser() if given else Path(_last_project() or ".")
    if not path.is_dir():
        return "Sir, I do not know which project to undo. Tell me the folder."
    root = path.resolve()
    got = ct.restore_latest(BACKUP_ROOT, root)
    if not got:
        return f"Sir, there is no coding task of mine left to undo in {root.name}."
    n, stamp = got
    return f"Sir, I put back {n} file(s) in {root.name} to how they were before my last coding task ({stamp})."
