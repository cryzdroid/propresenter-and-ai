# propresenter-and-ai

Lets an AI assistant run ProPresenter 7 by chat. It's an **MCP server**: a small program that Claude (desktop app) or GitHub Copilot (VS Code agent mode) can talk to. You say things like:

- "Start Graves Into Gardens"
- "Go to the second chorus"
- "Jump to 'was blind but now I see'"
- "Clear the lyrics"
- "Tell the pastor 2 minutes left" (stage screen)
- "Put up the nursery message for #142"
- "Run the Pre-Service macro" / "Switch to Camera 2"

…and it uses ProPresenter's official network API (ProPresenter 7.9 or newer).

> ⚠️ Anything it triggers goes straight to the audience screens and the stream. Test with the mock first, and use read-only mode until you trust it.

---

## 1. Try it in Codespaces (no church PC needed)

```bash
pip install -e ".[dev]"
python -m pytest -q                       # 10 tests against a fake ProPresenter

# terminal 1: fake ProPresenter
python mock/mock_propresenter.py          # prints what's "on screen"

# terminal 2: check the connection
python -m propresenter_mcp.check
```

To chat with it here: open **Copilot Chat → Agent mode**. `.vscode/mcp.json` is already set up for the mock on port 1025. Click **Start** above the `propresenter` entry in that file (or run *MCP: List Servers*), then ask "what's on screen?" or "start Amazing Grace and go to the chorus". Watch terminal 1 to see the slides change.

## 2. Run it for real (on the ProPresenter PC)

Codespaces runs in the cloud and **can't reach the church network**. The server has to run on the ProPresenter PC (or another computer on the same network).

1. **ProPresenter:** Settings → Network → turn on *Enable Network*. Write down the **Port**. If you're on another computer, also note the PC's IP address.
2. **Install Python 3.10+** on that PC (python.org, and tick "Add to PATH").
3. Get the code and install it:
   ```powershell
   git clone https://github.com/cryzdroid/propresenter-and-ai
   cd propresenter-and-ai
   pip install -e .
   ```
4. Test the connection (PowerShell):
   ```powershell
   $env:PROPRESENTER_PORT="<your port>"
   python -m propresenter_mcp.check
   ```
   You should see the ProPresenter version and what's on screen.
5. Connect an AI. Pick one:
   - **Claude desktop app:** open Settings → Developer → Edit Config, paste in `examples/claude_desktop_config.json`, set your port, then restart Claude.
   - **VS Code + Copilot:** open the folder and edit the port in `.vscode/mcp.json`.

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `PROPRESENTER_HOST` | `127.0.0.1` | The PC running ProPresenter (`127.0.0.1` = this computer) |
| `PROPRESENTER_PORT` | `1025` | The port from ProPresenter → Settings → Network |
| `PROPRESENTER_READ_ONLY` | `0` | Set to `1` and it can look but not change anything. Use this for rehearsals. |

## Tools the AI gets

| Look (safe) | Do (goes live) |
|---|---|
| `get_status`: what's on screen, what's next, which layers are active | `next_slide` / `previous_slide` |
| `show_slides`: every slide in a song, with sections | `go_to_slide`, `go_to_section` ("Chorus", 2nd time), `go_to_lyric` |
| `show_playlist`: today's service order | `play_playlist_item`: start a song from the playlist |
| `search_library`: find a song by name | `clear`: slide / media / props / messages / announcements / audio / video_input |
| `list_items`: macros, looks, messages, timers, video inputs | `run_macro`, `set_look`, `show_message` / `hide_message`, `stage_message`, `timer`, `show_video_input` |

When a name matches more than one thing ("camera" → Camera 1 and Camera 2), or lyrics appear on several slides, the server asks instead of guessing.

## Layout

```
propresenter_mcp/client.py   ProPresenter API calls
propresenter_mcp/server.py   MCP tools the AI sees
propresenter_mcp/check.py    connection test
mock/mock_propresenter.py    fake ProPresenter for testing
tests/                       pytest suite (runs against the mock)
```

## Ideas for next steps

- Generate slides from pasted lyrics or sermon notes
- Auto-advance lyrics by listening to the worship audio
- Voice control ("next slide") from a phone on the booth table
