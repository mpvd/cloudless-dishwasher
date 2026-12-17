# SPDX-FileCopyrightText: 2026 mpvd
# SPDX-License-Identifier: GPL-3.0-or-later
"""Control a Home Connect dishwasher locally: a small web interface, no cloud."""
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import hc

PORT = int(os.environ.get("PORT", "8080"))
DATA = os.environ.get("DATA_DIR", "/data")
HOST = os.environ.get("DEVICE_HOST", "")
PUBLIC = os.path.join(os.path.dirname(__file__), "public")
PROFILE = os.path.join(DATA, "device.json")
LAST = os.path.join(DATA, "last-settings.json")

device = None
login = {}  # verifier of the login in progress


def log(*args):
    print(time.strftime("%H:%M:%S"), *args, flush=True)


def load_device():
    """Load the saved profile and open the connection."""
    global device
    if not os.path.exists(PROFILE):
        return
    with open(PROFILE) as f:
        p = json.load(f)
    with open(os.path.join(DATA, p["haId"] + ".zip"), "rb") as f:
        p.update(hc.parse_profile(f.read()))
    device = hc.Device(HOST or f"{p['brand']}-{p['type']}-{p['haId']}", p, log)
    log(f"Profile {p['brand']} {p['type']} {p['haId']} loaded, connecting to {device.host}")


def save_profiles(profiles):
    """Store all appliances of the account and remember the dishwasher as the active one."""
    dish = [p for p in profiles if (p["type"] or "").lower() == "dishwasher"] or profiles
    if not dish:
        raise RuntimeError("No appliance is paired with this account.")
    for p in profiles:
        with open(os.path.join(DATA, p["haId"] + ".zip"), "wb") as f:
            f.write(p.pop("zip"))
    old = os.umask(0o077)  # the key must only be readable by the owner
    try:
        for p in profiles:
            with open(os.path.join(DATA, p["haId"] + ".json"), "w") as f:
                json.dump(p, f, indent=2)
        with open(PROFILE, "w") as f:
            json.dump(dish[0], f, indent=2)
    finally:
        os.umask(old)
    return dish[0]


def last_settings():
    try:
        with open(LAST) as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_last(body):
    """Remember the last started program with its options and delayed start."""
    with open(LAST, "w") as f:
        json.dump({"program": body["program"], "options": body.get("options") or {}}, f, indent=2)


def status():
    if device is None:
        return {"setup": True}
    feats = device.features
    programs = [{"name": f["name"], "available": f.get("available", True),
                 "options": [feats[o]["name"] for o in f.get("options", []) if o in feats]}
                for f in feats.values() if f.get("kind") == "program"]
    options = {f["name"]: {k: f[k] for k in ("access", "available", "min", "max", "stepSize",
                                              "default", "values") if k in f}
               for f in feats.values() if f.get("kind") == "option"}
    settings = [{"name": f["name"], **{k: f[k] for k in ("access", "available", "min", "max", "stepSize", "values")
                                       if k in f}}
                for f in feats.values() if f.get("kind") == "setting"]
    return {
        "setup": False,
        "connected": device.connected,
        "error": device.last_error,
        "host": device.host,
        "info": device.info,
        "values": device.values(),
        "programs": programs,
        "options": options,
        "settings": settings,
        "last": last_settings(),
    }


def action(body):
    if device is None or not device.connected:
        raise RuntimeError("Not connected to the dishwasher")
    a = body.get("action")
    log("Action:", json.dumps(body, ensure_ascii=False))
    if a == "power":
        device.set("BSH.Common.Setting.PowerState", "On" if body.get("on") else "Off")
    elif a == "start":
        device.start(body["program"], body.get("options") or {})
        save_last(body)
    elif a == "select":
        device.select(body["program"], body.get("options") or {})
    elif a == "abort":
        device.set("BSH.Common.Command.AbortProgram", True)
    elif a == "set":
        device.set(body["name"], body["value"])
    else:
        raise ValueError("unknown action")
    time.sleep(0.5)  # the machine sends the new values shortly afterwards


# icons for the browser tab and the home screen
STATIC = {
    "/favicon.ico": ("favicon.png", "image/png"),
    "/favicon.png": ("favicon.png", "image/png"),
    "/apple-touch-icon.png": ("icon-180.png", "image/png"),
    "/icon-180.png": ("icon-180.png", "image/png"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable-512.png": ("icon-maskable-512.png", "image/png"),
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    # sketches on the setup page
    "/setup/step1.svg": ("setup/step1.svg", "image/svg+xml"),
    "/setup/step2.svg": ("setup/step2.svg", "image/svg+xml"),
    "/setup/step3.svg": ("setup/step3.svg", "image/svg+xml"),
}


class Handler(BaseHTTPRequestHandler):
    def send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False, default=str)
        if isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        path = self.path.split("?")[0]
        if path in ("/", "/index.html"):
            with open(os.path.join(PUBLIC, "index.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path in STATIC:
            name, ctype = STATIC[path]
            with open(os.path.join(PUBLIC, name), "rb") as f:
                return self.send(200, f.read(), ctype)
        if path == "/api/status":
            return self.send(200, status())
        self.send(404, {"error": "not found"})

    def do_POST(self):
        try:
            if self.path == "/api/login/start":
                url, login["verifier"], _ = hc.login_start()
                return self.send(200, {"url": url})
            if self.path == "/api/login/finish":
                if "verifier" not in login:
                    raise RuntimeError("Please start the login first (Open login page)")
                p = save_profiles(hc.login_finish(self.body().get("code", ""), login["verifier"]))
                login.pop("verifier", None)  # keep it on errors, so a corrected paste works
                log(f"Login ok, appliance {p['brand']} {p['type']} {p['haId']} saved")
                if device is None:
                    load_device()
                return self.send(200, status())
            if self.path == "/api/action":
                action(self.body())
                return self.send(200, status())
            return self.send(404, {"error": "not found"})
        except Exception as e:
            log(f"{self.path}: {e}")
            return self.send(400, {"error": str(e)})

    def log_message(self, fmt, *args):
        # broken requests have no self.path yet
        if not getattr(self, "path", "").startswith("/api/status"):
            super().log_message(fmt, *args)


if __name__ == "__main__":
    try:
        load_device()
    except Exception as e:
        log(f"Could not load the profile: {e}")
    if device is None:
        log("No device profile yet - one-time login via the web interface required")
    log(f"Web interface on port {PORT}")
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
