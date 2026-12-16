import importlib.util
import pathlib
import socket
import threading

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("mock_pp", ROOT / "mock" / "mock_propresenter.py")
mock = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mock)

from propresenter_mcp import server  # noqa: E402
from propresenter_mcp.client import ProPresenterClient  # noqa: E402


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.fixture(autouse=True)
def _temp_log(tmp_path, monkeypatch):
    monkeypatch.setenv("PROPRESENTER_LOG", str(tmp_path / "default.log"))


@pytest.fixture()
def pp():
    port = free_port()
    httpd = mock.serve(port)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    mock.STATE.update(pres=None, index=None, stage="", log=[])
    for k in mock.STATE["layers"]:
        mock.STATE["layers"][k] = False
    server._client = ProPresenterClient("127.0.0.1", port)
    yield mock.STATE
    httpd.shutdown()


def test_status_when_nothing_live(pp):
    out = server.get_status()
    assert "mock" in out and "Nothing is active" in out


def test_play_song_from_playlist_and_advance(pp):
    out = server.play_playlist_item("graves")
    assert "Graves Into Gardens" in out and "I searched the world" in out
    out = server.next_slide()
    assert "mourning to dancing" in out
    out = server.previous_slide()
    assert "I searched the world" in out


def test_sections_and_second_chorus(pp):
    server.play_playlist_item("Amazing Grace")
    out = server.go_to_section("chorus")
    assert "slide 2" in out
    out = server.go_to_section("Chorus", occurrence=2)
    assert "slide 5" in out
    assert "No section" in server.go_to_section("Tag")


def test_lyric_search_and_ambiguity(pp):
    server.play_playlist_item("Amazing Grace")
    out = server.go_to_lyric("was blind but now I see")
    assert "slide 1" in out
    out = server.go_to_lyric("my chains are gone")
    assert "which one" in out  # appears in both choruses


def test_other_presentation_and_slide_list(pp):
    out = server.show_slides("Sermon Notes")
    assert "Point 2" in out
    out = server.go_to_slide(1, presentation="Sermon Notes")
    assert "Love in action" in out


def test_clear_macro_look_message_stage_timer(pp):
    server.play_playlist_item("Amazing Grace")
    assert "(no text" in server.clear(["slide"])
    assert "Pre-Service" in server.run_macro("pre service")
    assert "Stream Only" in server.set_look("stream")
    assert pp["look"] == "Stream Only"
    server.show_message("Nursery", {"Number": "142"})
    assert any("142" in line for line in pp["log"])
    server.stage_message("Wrap up - 2 min")
    assert pp["stage"] == "Wrap up - 2 min"
    server.stage_message()
    assert pp["stage"] == ""
    assert "start" in server.timer("countdown", "start")
    assert "Camera 2" in server.show_video_input("camera 2")


def test_ambiguous_and_missing_names(pp):
    assert "more than one" in server.show_video_input("camera")
    assert "No macro named" in server.run_macro("Benediction")


def test_read_only_blocks_actions(pp):
    server._client.read_only = True
    out = server.next_slide()
    assert "Read-only" in out
    assert "Sunday Service" in server.show_playlist()  # reads still work


def test_unreachable_is_friendly():
    server._client = ProPresenterClient("127.0.0.1", free_port(), timeout=1)
    assert "Can't reach ProPresenter" in server.get_status()


def test_tools_registered():
    import asyncio
    names = {t.name for t in asyncio.run(server.mcp.list_tools())}
    assert {"get_status", "next_slide", "go_to_section", "play_playlist_item", "clear"} <= names


def test_activity_log_records_actions(pp, tmp_path, monkeypatch):
    log = tmp_path / "activity.log"
    monkeypatch.setenv("PROPRESENTER_LOG", str(log))
    server.play_playlist_item("Amazing Grace")
    server.go_to_section("Chorus", occurrence=2)
    server.run_macro("Benediction")          # doesn't exist
    server.get_status()                      # reads aren't logged
    server._client.read_only = True
    server.next_slide()
    lines = log.read_text().splitlines()
    assert len(lines) == 4
    assert "OK" in lines[0] and "play_playlist_item('Amazing Grace')" in lines[0]
    assert "occurrence=2" in lines[1] and "Jumped to Chorus" in lines[1]
    assert "FAILED" in lines[2] and "Benediction" in lines[2]
    assert "BLOCKED" in lines[3] and "next_slide" in lines[3]
    assert "next_slide" in server.show_activity_log(2)


def test_configure_merges_claude_config(tmp_path, monkeypatch):
    from propresenter_mcp import configure
    cfg = tmp_path / "claude_desktop_config.json"
    cfg.write_text('{"mcpServers": {"other": {"command": "x"}}, "theme": "dark"}')
    monkeypatch.setattr(configure, "claude_config_paths", lambda: [cfg])
    monkeypatch.setattr(configure, "write_vscode", lambda d, e: tmp_path / "mcp.json")
    configure.main(["--yes", "--port", "50001", "--read-only"])
    data = __import__("json").loads(cfg.read_text())
    assert data["theme"] == "dark" and "other" in data["mcpServers"]
    env = data["mcpServers"]["propresenter"]["env"]
    assert env["PROPRESENTER_PORT"] == "50001" and env["PROPRESENTER_READ_ONLY"] == "1"
    assert list(tmp_path.glob("claude_desktop_config.json.bak-*"))
