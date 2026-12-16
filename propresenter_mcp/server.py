"""MCP server that lets an AI assistant (Claude, Copilot, etc.) run ProPresenter.

Run:  python -m propresenter_mcp
Env:  PROPRESENTER_HOST (default 127.0.0.1)
      PROPRESENTER_PORT (default 1025 - match Settings -> Network in ProPresenter)
      PROPRESENTER_READ_ONLY=1 to block anything that changes the screens
"""

from __future__ import annotations

import functools
import logging
import re
from typing import Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import activity_log
from .client import ProPresenterClient, ProPresenterError

logging.getLogger("httpx").setLevel(logging.WARNING)

mcp = FastMCP(
    "propresenter",
    instructions=(
        "Controls ProPresenter 7 during live church services. Everything you trigger "
        "shows up on the audience screens and the livestream immediately, so only "
        "trigger what the operator asked for. When a request is ambiguous (two songs "
        "with similar names, unclear section), look it up and ask instead of guessing. "
        "Use get_status to see what's live before and after changes."
    ),
)

_client: ProPresenterClient | None = None


def pp() -> ProPresenterClient:
    global _client
    if _client is None:
        _client = ProPresenterClient()
    return _client


READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
LIVE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)

Layer = Literal["slide", "media", "props", "messages", "announcements", "audio", "video_input"]
ListKind = Literal["playlists", "libraries", "macros", "looks", "messages", "timers", "video_inputs"]


# ---------------------------------------------------------------- helpers

def ident(obj: dict) -> dict:
    """ProPresenter wraps names as {"id": {"name", "uuid", "index"}}; some lists don't."""
    return obj.get("id", obj) if isinstance(obj, dict) else {}


def name_of(obj: dict) -> str:
    return str(ident(obj).get("name", ""))


def uuid_of(obj: dict) -> str:
    i = ident(obj)
    return str(i.get("uuid") or i.get("name") or i.get("index", ""))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", s.lower()).strip()


def resolve(items: list[dict], query: str, what: str) -> dict:
    """Find one item by UUID, exact name, then partial name. Raise a helpful error otherwise."""
    q = _norm(query)
    for it in items:
        if str(ident(it).get("uuid", "")).lower() == query.lower():
            return it
    exact = [it for it in items if _norm(name_of(it)) == q]
    if len(exact) == 1:
        return exact[0]
    partial = exact or [it for it in items if q and q in _norm(name_of(it))]
    if len(partial) == 1:
        return partial[0]
    names = ", ".join(sorted({name_of(i) for i in (partial or items)})[:40])
    if partial:
        raise ProPresenterError(f"'{query}' matches more than one {what}: {names}. Which one?")
    raise ProPresenterError(f"No {what} named '{query}'. Available: {names or '(none)'}")


def flatten_playlists(items: list[dict], prefix: str = "") -> list[dict]:
    out = []
    for it in items:
        if it.get("type") == "group":
            out += flatten_playlists(it.get("playlists", []), f"{prefix}{name_of(it)} / ")
        else:
            out.append({**it, "_path": prefix + name_of(it)})
    return out


def slides_of(presentation: dict) -> list[dict]:
    """Flatten groups -> slides with the cue index ProPresenter uses for triggering."""
    out, idx = [], 0
    for g in presentation.get("groups", []):
        for s in g.get("slides", []):
            out.append({
                "index": idx,
                "group": g.get("name", ""),
                "text": s.get("text", ""),
                "label": s.get("label", ""),
                "enabled": s.get("enabled", True),
            })
            idx += 1
    return out


def active_presentation() -> tuple[str, dict]:
    """Return (uuid, presentation) for whatever is live/focused right now."""
    si = pp().slide_index().get("presentation") or {}
    pid = ident(si.get("presentation_id", {}) or {})
    uuid = pid.get("uuid")
    if not uuid:
        cur = pp().current_presentation().get("presentation") or {}
        uuid = ident(cur).get("uuid")
        if not uuid:
            raise ProPresenterError("Nothing is active in ProPresenter right now.")
        return uuid, cur
    return uuid, pp().presentation(uuid)


def find_presentation(query: str) -> tuple[str, dict]:
    """Look a presentation up by name across libraries (or take a UUID directly)."""
    if re.fullmatch(r"[0-9A-Fa-f-]{32,36}", query):
        return query, pp().presentation(query)
    candidates = []
    for lib in pp().libraries():
        for item in pp().library(uuid_of(lib)).get("items", []):
            candidates.append(item)
    hit = resolve(candidates, query, "presentation")
    return uuid_of(hit), pp().presentation(uuid_of(hit))


def one_line(text: str, limit: int = 90) -> str:
    t = " / ".join(x.strip() for x in (text or "").splitlines() if x.strip())
    return t if len(t) <= limit else t[: limit - 1] + "…"


def status_text() -> str:
    lines = []
    try:
        uuid, pres = active_presentation()
        si = (pp().slide_index().get("presentation") or {}).get("index")
        lines.append(f"Presentation: {name_of(pres) or pres.get('name', uuid)}  (slide index {si})")
    except ProPresenterError as e:
        lines.append(f"Presentation: {e}")
    st = pp().slide_status()
    cur, nxt = (st.get("current") or {}), (st.get("next") or {})
    lines.append(f"On screen: {one_line(cur.get('text', '')) or '(no text / cleared)'}")
    lines.append(f"Next:      {one_line(nxt.get('text', '')) or '(none)'}")
    try:
        layers = pp().layers_status()
        live = [k for k, v in layers.items() if v]
        lines.append(f"Active layers: {', '.join(live) or 'none'}")
    except ProPresenterError:
        pass
    return "\n".join(lines)


def guard(fn):
    """Return errors as readable text instead of crashing the tool call."""

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        try:
            return fn(*a, **kw)
        except ProPresenterError as e:
            return f"⚠ {e}"
    return wrapper


def live(fn):
    """Like guard, but also writes every on-screen action to the activity log."""
    inner = guard(fn)

    @functools.wraps(fn)
    def wrapper(*a, **kw):
        result = inner(*a, **kw)
        args = ", ".join([repr(x) for x in a] + [f"{k}={v!r}" for k, v in kw.items() if v is not None])
        first = (result or "").splitlines()[0] if result else ""
        if "Read-only mode" in first:
            outcome = "BLOCKED"
        elif first.startswith("⚠"):
            outcome = "FAILED"
        else:
            outcome = "OK"
        activity_log.write(f"{outcome:<8}{fn.__name__}({args})  -> {first.lstrip('⚠ ')}")
        return result
    return wrapper


# ---------------------------------------------------------------- status

@mcp.tool(annotations=READ)
@guard
def get_status() -> str:
    """What's live right now: active presentation, slide on screen, next slide, active layers."""
    v = pp().version()
    return f"{v.get('host_description', 'ProPresenter')} on {v.get('name', '?')}\n" + status_text()


# ---------------------------------------------------------------- slides

@mcp.tool(annotations=LIVE)
@live
def next_slide() -> str:
    """Advance to the next slide/cue (same as pressing the right arrow)."""
    pp().next()
    return "Advanced.\n" + status_text()


@mcp.tool(annotations=LIVE)
@live
def previous_slide() -> str:
    """Go back one slide/cue."""
    pp().previous()
    return "Went back.\n" + status_text()


@mcp.tool(annotations=READ)
@guard
def show_slides(presentation: str | None = None) -> str:
    """List every slide (index, section, text) in a presentation.

    presentation: song/presentation name or UUID. Leave empty for the one that's live.
    """
    uuid, pres = find_presentation(presentation) if presentation else active_presentation()
    rows = [f"{name_of(pres) or pres.get('name', uuid)}  [{uuid}]"]
    for s in slides_of(pres):
        flag = "" if s["enabled"] else " (disabled)"
        rows.append(f"{s['index']:>3}  {s['group'] or '-':<14} {one_line(s['text'])}{flag}")
    return "\n".join(rows)


@mcp.tool(annotations=LIVE)
@live
def go_to_slide(index: int, presentation: str | None = None) -> str:
    """Put a specific slide on screen by its index (from show_slides).

    presentation: name or UUID; leave empty to stay in the live presentation.
    """
    if presentation:
        uuid, _ = find_presentation(presentation)
        pp().trigger_presentation(uuid, index)
    else:
        pp().trigger_cue(index)
    return status_text()


@mcp.tool(annotations=LIVE)
@live
def go_to_section(section: str, occurrence: int = 1, presentation: str | None = None) -> str:
    """Jump to the first slide of a section like "Chorus", "Verse 2" or "Bridge".

    occurrence: 2 = the second time that section appears in the arrangement.
    presentation: name or UUID; leave empty for the live one.
    """
    uuid, pres = find_presentation(presentation) if presentation else active_presentation()
    slides = slides_of(pres)
    q = _norm(section)
    starts, prev = [], None
    for s in slides:
        if s["group"] != prev:
            starts.append(s)
            prev = s["group"]
    matches = [s for s in starts if _norm(s["group"]) == q] or [s for s in starts if q in _norm(s["group"])]
    if not matches:
        groups = ", ".join(dict.fromkeys(s["group"] for s in starts if s["group"]))
        return f"⚠ No section '{section}'. Sections here: {groups or '(none)'}"
    if occurrence < 1 or occurrence > len(matches):
        return f"⚠ '{section}' appears {len(matches)} time(s)."
    target = matches[occurrence - 1]
    pp().trigger_presentation(uuid, target["index"])
    return f"Jumped to {target['group']} (slide {target['index']}).\n" + status_text()


@mcp.tool(annotations=LIVE)
@live
def go_to_lyric(words: str, presentation: str | None = None, trigger: bool = True) -> str:
    """Find the slide containing some words (e.g. "how sweet the sound") and show it.

    Set trigger=False to just find it without putting it on screen.
    """
    uuid, pres = find_presentation(presentation) if presentation else active_presentation()
    q = _norm(words)
    hits = [s for s in slides_of(pres) if q and q in _norm(s["text"].replace("\n", " "))]
    if not hits:
        return f"⚠ No slide contains '{words}'."
    if len(hits) > 1 and trigger:
        listing = "\n".join(f"{s['index']:>3}  {s['group']:<14} {one_line(s['text'])}" for s in hits)
        return f"Those words are on {len(hits)} slides - which one?\n{listing}"
    s = hits[0]
    if not trigger:
        return "\n".join(f"{h['index']:>3}  {h['group']:<14} {one_line(h['text'])}" for h in hits)
    pp().trigger_presentation(uuid, s["index"])
    return f"Showing slide {s['index']} ({s['group']}).\n" + status_text()


# ---------------------------------------------------------------- playlists & library

@mcp.tool(annotations=READ)
@guard
def show_playlist(playlist: str | None = None) -> str:
    """List the items (songs, sermon, videos) in a playlist. Empty = the active playlist."""
    if playlist:
        pl = resolve(flatten_playlists(pp().playlists()), playlist, "playlist")
        data = pp().playlist(uuid_of(pl))
    else:
        data = pp().current_playlist()
        if "items" not in data and ident(data).get("uuid"):
            data = pp().playlist(uuid_of(data))
    rows = [f"Playlist: {name_of(data)}"]
    for it in data.get("items", []):
        if it.get("type") == "header":
            rows.append(f"  — {name_of(it)} —")
        else:
            hidden = " (hidden)" if it.get("is_hidden") else ""
            rows.append(f"  {ident(it).get('index', ''):>3}. {name_of(it)}  [{it.get('type', '')}]{hidden}")
    return "\n".join(rows)


@mcp.tool(annotations=LIVE)
@live
def play_playlist_item(item: str, playlist: str | None = None, slide: int = 0) -> str:
    """Start a song/item from a playlist (e.g. "Graves Into Gardens"), at slide 0 by default.

    playlist: playlist name; leave empty for the active playlist.
    """
    if playlist:
        pl = resolve(flatten_playlists(pp().playlists()), playlist, "playlist")
    else:
        pl = pp().current_playlist()
    pl_id = uuid_of(pl)
    data = pp().playlist(pl_id)
    items = [i for i in data.get("items", []) if i.get("type") != "header"]
    hit = resolve(items, item, "playlist item")
    pp().trigger_playlist_item(pl_id, uuid_of(hit), slide)
    return f"Started '{name_of(hit)}' from '{name_of(data)}'.\n" + status_text()


@mcp.tool(annotations=READ)
@guard
def search_library(query: str) -> str:
    """Search all libraries for presentations whose name contains the words."""
    q = _norm(query)
    hits = []
    for lib in pp().libraries():
        for it in pp().library(uuid_of(lib)).get("items", []):
            if q in _norm(name_of(it)):
                hits.append(f"{name_of(it)}  (library: {name_of(lib)})  [{uuid_of(it)}]")
    return "\n".join(hits[:50]) if hits else f"Nothing in the library matches '{query}'."


# ---------------------------------------------------------------- clearing

@mcp.tool(annotations=LIVE)
@live
def clear(layers: list[Layer]) -> str:
    """Clear one or more layers off the screens.

    Typical: ["slide"] to clear lyrics, ["slide","media"] to go to a clean background-less screen.
    """
    for layer in layers:
        pp().clear_layer(layer)
    return f"Cleared: {', '.join(layers)}.\n" + status_text()


# ---------------------------------------------------------------- macros, looks, messages, timers

@mcp.tool(annotations=READ)
@guard
def list_items(kind: ListKind) -> str:
    """List configured playlists, libraries, macros, looks, messages, timers or video_inputs."""
    if kind == "playlists":
        return "\n".join(p["_path"] for p in flatten_playlists(pp().playlists())) or "(none)"
    fetch = {
        "libraries": pp().libraries, "macros": pp().macros, "looks": pp().looks,
        "messages": pp().messages, "timers": pp().timers, "video_inputs": pp().video_inputs,
    }[kind]
    rows = []
    for it in fetch():
        extra = ""
        if kind == "messages":
            toks = [t.get("name") for t in it.get("tokens", []) if "text" in t]
            extra = f"  text: {one_line(it.get('message', ''), 60)}" + (f"  fill-ins: {toks}" if toks else "")
        rows.append(f"{name_of(it)}{extra}")
    return "\n".join(rows) or "(none)"


@mcp.tool(annotations=LIVE)
@live
def run_macro(name: str) -> str:
    """Run a ProPresenter macro by name (e.g. "Pre-Service", "Sermon")."""
    m = resolve(pp().macros(), name, "macro")
    pp().trigger_macro(uuid_of(m))
    return f"Ran macro '{name_of(m)}'."


@mcp.tool(annotations=LIVE)
@live
def set_look(name: str) -> str:
    """Switch the audience look (which screens show which layers)."""
    lk = resolve(pp().looks(), name, "look")
    pp().trigger_look(uuid_of(lk))
    return f"Look is now '{name_of(lk)}'."


@mcp.tool(annotations=LIVE)
@live
def show_message(name: str, fill_ins: dict[str, str] | None = None) -> str:
    """Show an audience message (e.g. a nursery pager message).

    fill_ins: values for the message's text tokens, e.g. {"Number": "142"}.
    Use list_items("messages") to see each message's fill-ins.
    """
    m = resolve(pp().messages(), name, "message")
    pp().show_message(uuid_of(m), fill_ins)
    return f"Showing message '{name_of(m)}'."


@mcp.tool(annotations=LIVE)
@live
def hide_message(name: str) -> str:
    """Take an audience message down."""
    m = resolve(pp().messages(), name, "message")
    pp().hide_message(uuid_of(m))
    return f"Hid message '{name_of(m)}'."


@mcp.tool(annotations=LIVE)
@live
def stage_message(text: str | None = None) -> str:
    """Send a note to the stage/confidence screen (e.g. "Wrap up - 2 min").

    Leave text empty to clear the stage message.
    """
    if text:
        pp().show_stage_message(text)
        return f"Stage screen now says: {text}"
    pp().hide_stage_message()
    return "Stage message cleared."


@mcp.tool(annotations=LIVE)
@live
def timer(name: str, action: Literal["start", "stop", "reset"]) -> str:
    """Start, stop or reset a timer (e.g. the service countdown)."""
    t = resolve(pp().timers(), name, "timer")
    pp().timer_operation(uuid_of(t), action)
    return f"Timer '{name_of(t)}': {action}."


@mcp.tool(annotations=LIVE)
@live
def show_video_input(name: str) -> str:
    """Put a video input (camera feed) on the screens."""
    v = resolve(pp().video_inputs(), name, "video input")
    pp().trigger_video_input(uuid_of(v))
    return f"Showing video input '{name_of(v)}'."


@mcp.tool(annotations=READ)
@guard
def show_activity_log(lines: int = 20) -> str:
    """Show the most recent actions the AI took in ProPresenter (newest last)."""
    return activity_log.tail(lines) or "Nothing logged yet."


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
