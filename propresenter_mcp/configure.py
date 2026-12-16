"""Interactive setup: asks for the ProPresenter port, tests it, and hooks up Claude / VS Code.

    python -m propresenter_mcp.configure
    python -m propresenter_mcp.configure --port 50001 --host 127.0.0.1 --read-only --yes

Existing Claude config is merged (your other MCP servers are kept) and backed up first.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

from .client import ProPresenterClient, ProPresenterError

SERVER_NAME = "propresenter"


def claude_config_paths() -> list[Path]:
    """Where the Claude desktop app keeps its config on this computer."""
    paths: list[Path] = []
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            paths.append(Path(appdata) / "Claude")
        local = os.environ.get("LOCALAPPDATA")
        if local:  # Microsoft Store install keeps it somewhere else
            for pkg in (Path(local) / "Packages").glob("Claude_*"):
                paths.append(pkg / "LocalCache" / "Roaming" / "Claude")
    elif sys.platform == "darwin":
        paths.append(Path.home() / "Library" / "Application Support" / "Claude")
    else:
        paths.append(Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "Claude")
    existing = [p for p in paths if p.is_dir()]
    return [p / "claude_desktop_config.json" for p in (existing or paths[:1])]


def server_entry(host: str, port: int, read_only: bool) -> dict:
    return {
        "command": sys.executable,  # full path, so it works even if python isn't on PATH
        "args": ["-m", "propresenter_mcp"],
        "env": {
            "PROPRESENTER_HOST": host,
            "PROPRESENTER_PORT": str(port),
            "PROPRESENTER_READ_ONLY": "1" if read_only else "0",
        },
    }


def _load(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text(encoding="utf-8").strip()
    return json.loads(text) if text else {}


def _backup(path: Path) -> None:
    if path.exists():
        shutil.copy2(path, path.with_name(f"{path.name}.bak-{datetime.now():%Y%m%d-%H%M%S}"))


def write_claude(path: Path, entry: dict) -> None:
    try:
        cfg = _load(path)
    except json.JSONDecodeError:
        raise SystemExit(f"{path} isn't valid JSON, so I won't touch it. Fix or delete it and rerun.")
    _backup(path)
    cfg.setdefault("mcpServers", {})[SERVER_NAME] = entry
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def write_vscode(project_dir: Path, entry: dict) -> Path:
    path = project_dir / ".vscode" / "mcp.json"
    try:
        cfg = _load(path)
    except json.JSONDecodeError:
        cfg = {}
    cfg.setdefault("servers", {})[SERVER_NAME] = {"type": "stdio", **entry}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return path


def ask(prompt: str, default: str) -> str:
    val = input(f"{prompt} [{default}]: ").strip()
    return val or default


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host")
    ap.add_argument("--port", type=int)
    ap.add_argument("--read-only", action="store_true", help="AI can look but not change anything")
    ap.add_argument("--yes", action="store_true", help="don't ask questions; use flags/defaults")
    ap.add_argument("--skip-claude", action="store_true")
    ap.add_argument("--skip-vscode", action="store_true")
    args = ap.parse_args(argv)

    print("\n=== ProPresenter + AI setup ===\n")
    if args.yes:
        host, port, read_only = args.host or "127.0.0.1", args.port or 1025, args.read_only
    else:
        print("In ProPresenter: Settings -> Network -> turn on 'Enable Network' and note the Port.\n")
        host = args.host or ask("ProPresenter computer (127.0.0.1 = this PC)", "127.0.0.1")
        while True:
            try:
                port = args.port or int(ask("Port from ProPresenter's Network settings", "1025"))
                break
            except ValueError:
                print("  That needs to be a number.")
        ro = "y" if args.read_only else ask("Start in read-only mode (AI can look, not change)? y/n", "y")
        read_only = ro.lower().startswith("y")

    print(f"\nTesting http://{host}:{port} ...")
    try:
        v = ProPresenterClient(host, port, timeout=3).version()
        print(f"  Connected: {v.get('host_description')} on {v.get('name')}")
    except ProPresenterError as e:
        print(f"  Couldn't connect: {e}")
        print("  Saving the settings anyway. Rerun setup once ProPresenter is open.")

    entry = server_entry(host, port, read_only)
    if not args.skip_claude:
        for p in claude_config_paths():
            write_claude(p, entry)
            print(f"Claude desktop: added '{SERVER_NAME}' to {p}")
    if not args.skip_vscode:
        project = Path(__file__).resolve().parents[1]
        print(f"VS Code / Copilot: wrote {write_vscode(project, entry)}")

    print(f"\nRead-only mode: {'ON' if read_only else 'OFF'} (rerun setup to change)")
    print("Activity log: propresenter_ai_activity.log in your home folder")
    print("Restart the Claude app (fully quit it from the system tray) to load the new tools.\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
