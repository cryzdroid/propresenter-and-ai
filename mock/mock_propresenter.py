"""A fake ProPresenter API for testing without the church PC.

    python mock/mock_propresenter.py            # listens on 127.0.0.1:1025
    python mock/mock_propresenter.py --port 50001

It keeps track of what's "on screen" so you can watch the AI drive it.
"""

from __future__ import annotations

import argparse
import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse


def _id(name, uuid, index=0):
    return {"name": name, "uuid": uuid, "index": index}


SONGS = {
    "A1": {
        "name": "Amazing Grace",
        "groups": [
            ("Verse 1", ["Amazing grace how sweet the sound\nThat saved a wretch like me",
                         "I once was lost but now am found\nWas blind but now I see"]),
            ("Chorus", ["My chains are gone\nI've been set free",
                        "My God my Savior has ransomed me"]),
            ("Verse 2", ["'Twas grace that taught my heart to fear\nAnd grace my fears relieved"]),
            ("Chorus", ["My chains are gone\nI've been set free",
                        "My God my Savior has ransomed me"]),
        ],
    },
    "G1": {
        "name": "Graves Into Gardens",
        "groups": [
            ("Verse 1", ["I searched the world\nBut it couldn't fill me"]),
            ("Chorus", ["You turn mourning to dancing\nYou give beauty for ashes"]),
            ("Bridge", ["You turn graves into gardens\nYou turn bones into armies"]),
        ],
    },
    "S1": {"name": "Sermon Notes", "groups": [("Point 1", ["Faith over fear"]), ("Point 2", ["Love in action"])]},
}

PLAYLIST = {
    "id": _id("Sunday Service", "P1", 0),
    "items": [
        {"id": _id("Worship", "", 0), "type": "header", "is_hidden": False},
        {"id": _id("Amazing Grace", "A1", 1), "type": "presentation", "is_hidden": False},
        {"id": _id("Graves Into Gardens", "G1", 2), "type": "presentation", "is_hidden": False},
        {"id": _id("Word", "", 3), "type": "header", "is_hidden": False},
        {"id": _id("Sermon Notes", "S1", 4), "type": "presentation", "is_hidden": False},
    ],
}

STATE = {
    "pres": None, "index": None, "stage": "", "look": "Default",
    "layers": {k: False for k in ["video_input", "media", "slide", "announcements", "props", "messages", "audio"]},
    "log": [],
}

MACROS = [{"id": _id("Pre-Service", "M1", 0)}, {"id": _id("Sermon", "M2", 1)}]
LOOKS = [{"id": _id("Default", "L1", 0)}, {"id": _id("Stream Only", "L2", 1)}]
MESSAGES = [{"id": _id("Nursery", "MSG1", 0), "message": "Parent of #{Number}, please come to the nursery",
             "tokens": [{"name": "Number", "text": {"text": ""}}]}]
TIMERS = [{"id": _id("Service Countdown", "T1", 0), "allows_overrun": False, "countdown": {"duration": 300}}]
VIDEO_INPUTS = [_id("Camera 1", "V1", 0), _id("Camera 2", "V2", 1)]


def flat(uuid):
    return [t for _, slides in SONGS[uuid]["groups"] for t in slides]


def pres_json(uuid):
    s = SONGS[uuid]
    return {"presentation": {
        "id": _id(s["name"], uuid),
        "name": s["name"], "has_timeline": False, "presentation_path": "", "destination": "presentation",
        "groups": [{"name": g, "color": None, "slides": [
            {"enabled": True, "notes": "", "text": t, "label": "", "size": {"width": 1920, "height": 1080}}
            for t in slides]} for g, slides in s["groups"]],
    }}


def find(items, key):
    for it in items:
        i = it.get("id", it)
        if key in (i["uuid"], i["name"], str(i["index"])):
            return it
    return None


def lookup_song(key):
    if key in SONGS:
        return key
    for u, s in SONGS.items():
        if s["name"] == key:
            return u
    return None


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code=200, body=None):
        data = b"" if body is None else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def show(self, uuid, index):
        STATE.update(pres=uuid, index=index)
        STATE["layers"]["slide"] = True
        STATE["log"].append(f"SHOW {SONGS[uuid]['name']} #{index}")
        print(f"[screen] {SONGS[uuid]['name']} #{index}: {flat(uuid)[index].splitlines()[0]}")

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n)) if n else None

    def do_GET(self):
        self.route("GET")

    def do_PUT(self):
        self.route("PUT")

    def do_POST(self):
        self.route("POST")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method):
        p = [unquote(x) for x in urlparse(self.path).path.strip("/").split("/")]
        path = "/".join(p)
        S = STATE

        if path == "version":
            return self.send(body={"name": "MOCK-PC", "platform": "win", "os_version": "10",
                                   "host_description": "ProPresenter 7 (mock)", "api_version": "v1"})
        if path == "v1/status/slide":
            if S["pres"] is None or not S["layers"]["slide"]:
                return self.send(body={"current": {"text": "", "notes": "", "uuid": ""},
                                       "next": {"text": "", "notes": "", "uuid": ""}})
            sl = flat(S["pres"])
            nxt = sl[S["index"] + 1] if S["index"] + 1 < len(sl) else ""
            return self.send(body={"current": {"text": sl[S["index"]], "notes": "", "uuid": "x"},
                                   "next": {"text": nxt, "notes": "", "uuid": "y"}})
        if path == "v1/presentation/slide_index":
            if S["pres"] is None:
                return self.send(body={"presentation": None, "announcements": None})
            return self.send(body={"presentation": {"index": S["index"],
                                                    "presentation_id": _id(SONGS[S["pres"]]["name"], S["pres"])}})
        if path == "v1/presentation/current":
            return self.send(body=pres_json(S["pres"]) if S["pres"] else {})
        if path == "v1/status/layers":
            return self.send(body=S["layers"])
        if path == "v1/playlists":
            return self.send(body=[{"id": PLAYLIST["id"], "type": "playlist"}])
        if path in ("v1/playlist/current", "v1/playlist/P1", "v1/playlist/Sunday Service"):
            return self.send(body=PLAYLIST)
        if path == "v1/libraries":
            return self.send(body=[{"id": _id("Default", "LIB1")}])
        if path == "v1/library/LIB1":
            return self.send(body={"updateType": "all",
                                   "items": [{"id": _id(s["name"], u, i)} for i, (u, s) in enumerate(SONGS.items())]})
        if len(p) == 3 and p[:2] == ["v1", "presentation"] and lookup_song(p[2]):
            return self.send(body=pres_json(lookup_song(p[2])))
        if len(p) in (4, 5) and p[:2] == ["v1", "presentation"] and p[3] == "trigger":
            u = lookup_song(p[2])
            if not u:
                return self.send(404)
            self.show(u, int(p[4]) if len(p) == 5 else 0)
            return self.send(204)
        if path in ("v1/trigger/next", "v1/trigger/previous"):
            if S["pres"] is None:
                return self.send(404)
            step = 1 if path.endswith("next") else -1
            self.show(S["pres"], max(0, min(len(flat(S["pres"])) - 1, S["index"] + step)))
            return self.send(204)
        if p[:3] == ["v1", "trigger", "cue"]:
            if S["pres"] is None:
                return self.send(404)
            self.show(S["pres"], int(p[3]))
            return self.send(204)
        if p[:3] == ["v1", "trigger", "playlist"]:
            it = find(PLAYLIST["items"], p[4])
            if not it:
                return self.send(404)
            self.show(it["id"]["uuid"], int(p[5]))
            return self.send(204)
        if p[:3] == ["v1", "clear", "layer"]:
            S["layers"][p[3]] = False
            S["log"].append(f"CLEAR {p[3]}")
            print(f"[screen] cleared {p[3]}")
            return self.send(204)
        if path == "v1/macros":
            return self.send(body=MACROS)
        if p[:2] == ["v1", "macro"] and p[-1] == "trigger":
            if not find(MACROS, p[2]):
                return self.send(404)
            S["log"].append(f"MACRO {p[2]}")
            return self.send(204)
        if path == "v1/looks":
            return self.send(body=LOOKS)
        if p[:2] == ["v1", "look"] and p[-1] == "trigger":
            lk = find(LOOKS, p[2])
            if not lk:
                return self.send(404)
            S["look"] = lk["id"]["name"]
            return self.send(204)
        if path == "v1/messages":
            return self.send(body=MESSAGES)
        if p[:2] == ["v1", "message"] and p[-1] in ("trigger", "clear"):
            if not find(MESSAGES, p[2]):
                return self.send(404)
            S["layers"]["messages"] = p[-1] == "trigger"
            S["log"].append(f"MESSAGE {p[-1]} {p[2]} {self.body() if method == 'POST' else ''}")
            return self.send(204)
        if path == "v1/stage/message":
            if method == "PUT":
                S["stage"] = self.body()
            elif method == "DELETE":
                S["stage"] = ""
            else:
                return self.send(body=S["stage"])
            return self.send(204)
        if path == "v1/timers":
            return self.send(body=TIMERS)
        if p[:2] == ["v1", "timer"] and len(p) == 4:
            if not find(TIMERS, p[2]):
                return self.send(404)
            S["log"].append(f"TIMER {p[2]} {p[3]}")
            return self.send(204)
        if path == "v1/video_inputs":
            return self.send(body=VIDEO_INPUTS)
        if p[:3] == ["v1", "trigger", "video_input"]:
            if not find(VIDEO_INPUTS, p[3]):
                return self.send(404)
            S["layers"]["video_input"] = True
            return self.send(204)
        if path == "_mock/state":
            return self.send(body=S)
        return self.send(404)


def serve(port: int = 1025, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), H)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=1025)
    args = ap.parse_args()
    print(f"Mock ProPresenter on http://127.0.0.1:{args.port}")
    serve(args.port).serve_forever()
