"""Thin client for the ProPresenter 7 network API (ProPresenter 7.9+).

Turn it on in ProPresenter: Settings -> Network -> Enable Network.
The port shown there is the one to put in PROPRESENTER_PORT.
"""

from __future__ import annotations

import os
from typing import Any
from urllib.parse import quote

import httpx


class ProPresenterError(RuntimeError):
    pass


class ReadOnlyError(ProPresenterError):
    pass


class ProPresenterClient:
    def __init__(
        self,
        host: str | None = None,
        port: int | str | None = None,
        timeout: float = 5.0,
        read_only: bool | None = None,
    ) -> None:
        self.host = host or os.environ.get("PROPRESENTER_HOST", "127.0.0.1")
        self.port = int(port or os.environ.get("PROPRESENTER_PORT", "1025"))
        if read_only is None:
            read_only = os.environ.get("PROPRESENTER_READ_ONLY", "").lower() in ("1", "true", "yes")
        self.read_only = read_only
        self.base_url = f"http://{self.host}:{self.port}"
        self._http = httpx.Client(base_url=self.base_url, timeout=timeout)

    # ---------- low level ----------

    def _request(self, method: str, path: str, *, action: bool = False, **kw: Any) -> Any:
        """Send a request. `action=True` marks calls that change what's on screen."""
        if action and self.read_only:
            raise ReadOnlyError(
                f"Read-only mode is on (PROPRESENTER_READ_ONLY), so '{path}' was not sent."
            )
        try:
            r = self._http.request(method, path, **kw)
        except httpx.ConnectError as e:
            raise ProPresenterError(
                f"Can't reach ProPresenter at {self.base_url}. Is it open, is "
                "Settings -> Network -> Enable Network on, and is the port right?"
            ) from e
        except httpx.TimeoutException as e:
            raise ProPresenterError(f"ProPresenter at {self.base_url} timed out.") from e
        if r.status_code == 404:
            raise ProPresenterError(f"Not found: {path} (wrong name/ID, or nothing active).")
        if r.status_code >= 400:
            raise ProPresenterError(f"{method} {path} failed: {r.status_code} {r.text[:200]}")
        if not r.content:
            return None
        try:
            return r.json()
        except ValueError:
            return r.text

    def get(self, path: str, **kw: Any) -> Any:
        return self._request("GET", path, **kw)

    def act(self, method: str, path: str, **kw: Any) -> Any:
        return self._request(method, path, action=True, **kw)

    @staticmethod
    def seg(value: str | int) -> str:
        """URL-encode one path segment (names can have spaces, slashes, etc)."""
        return quote(str(value), safe="")

    # ---------- reads ----------

    def version(self) -> dict:
        return self.get("/version")

    def slide_status(self) -> dict:
        return self.get("/v1/status/slide") or {}

    def slide_index(self) -> dict:
        return self.get("/v1/presentation/slide_index") or {}

    def current_presentation(self) -> dict:
        return self.get("/v1/presentation/current") or {}

    def presentation(self, uuid_or_name: str) -> dict:
        data = self.get(f"/v1/presentation/{self.seg(uuid_or_name)}") or {}
        # The real API wraps it as {"presentation": {...}}; handle both shapes.
        return data.get("presentation", data)

    def playlists(self) -> list:
        return self.get("/v1/playlists") or []

    def playlist(self, playlist_id: str) -> dict:
        return self.get(f"/v1/playlist/{self.seg(playlist_id)}") or {}

    def current_playlist(self) -> dict:
        return self.get("/v1/playlist/current") or {}

    def libraries(self) -> list:
        return self.get("/v1/libraries") or []

    def library(self, library_id: str) -> dict:
        return self.get(f"/v1/library/{self.seg(library_id)}") or {}

    def macros(self) -> list:
        return self.get("/v1/macros") or []

    def looks(self) -> list:
        return self.get("/v1/looks") or []

    def current_look(self) -> dict:
        return self.get("/v1/look/current") or {}

    def messages(self) -> list:
        return self.get("/v1/messages") or []

    def timers(self) -> list:
        return self.get("/v1/timers") or []

    def timers_current(self) -> list:
        return self.get("/v1/timers/current") or []

    def layers_status(self) -> dict:
        return self.get("/v1/status/layers") or {}

    def stage_message(self) -> Any:
        return self.get("/v1/stage/message")

    def video_inputs(self) -> list:
        return self.get("/v1/video_inputs") or []

    # ---------- actions (change what's on screen) ----------

    def next(self) -> None:
        self.act("GET", "/v1/trigger/next")

    def previous(self) -> None:
        self.act("GET", "/v1/trigger/previous")

    def trigger_cue(self, index: int) -> None:
        self.act("GET", f"/v1/trigger/cue/{int(index)}")

    def trigger_presentation(self, uuid: str, index: int | None = None) -> None:
        path = f"/v1/presentation/{self.seg(uuid)}/trigger"
        if index is not None:
            path += f"/{int(index)}"
        self.act("GET", path)

    def trigger_playlist_item(self, playlist_id: str, item_id: str, cue_index: int = 0) -> None:
        self.act(
            "GET",
            f"/v1/trigger/playlist/{self.seg(playlist_id)}/{self.seg(item_id)}/{int(cue_index)}",
        )

    def clear_layer(self, layer: str) -> None:
        self.act("GET", f"/v1/clear/layer/{self.seg(layer)}")

    def trigger_macro(self, macro_id: str) -> None:
        self.act("GET", f"/v1/macro/{self.seg(macro_id)}/trigger")

    def trigger_look(self, look_id: str) -> None:
        self.act("GET", f"/v1/look/{self.seg(look_id)}/trigger")

    def show_message(self, message_id: str, tokens: dict[str, str] | None = None) -> None:
        body = [{"name": k, "text": {"text": v}} for k, v in (tokens or {}).items()]
        self.act("POST", f"/v1/message/{self.seg(message_id)}/trigger", json=body)

    def hide_message(self, message_id: str) -> None:
        self.act("GET", f"/v1/message/{self.seg(message_id)}/clear")

    def show_stage_message(self, text: str) -> None:
        self.act("PUT", "/v1/stage/message", json=text)

    def hide_stage_message(self) -> None:
        self.act("DELETE", "/v1/stage/message")

    def timer_operation(self, timer_id: str, operation: str) -> None:
        self.act("GET", f"/v1/timer/{self.seg(timer_id)}/{self.seg(operation)}")

    def trigger_video_input(self, input_id: str) -> None:
        self.act("GET", f"/v1/trigger/video_input/{self.seg(input_id)}")
