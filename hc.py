# SPDX-FileCopyrightText: 2026 mpvd
# SPDX-License-Identifier: GPL-3.0-or-later
"""Home Connect: one-time cloud login (fetch the device key) and local connection.

Protocol re-implemented after https://github.com/hcpy2-0/hcpy (MIT): appliances with TLS
(e.g. dishwashers) speak a WebSocket over TLS-PSK on port 443
(identity "HCCOM_Local_App", key from the cloud). Python >= 3.13 supports this natively.
"""
import base64
import hashlib
import io
import json
import os
import re
import secrets
import socket
import ssl
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

import websocket

# --------------------------------------------------------------------------
# One-time cloud login (OAuth with PKCE, like the Home Connect app)

OAUTH = "https://api.home-connect.com/security/oauth/"
ASSET_URLS = ["https://eu.services.home-connect.com/", "https://na.services.home-connect.com/"]
APP_ID = "9B75AC9EC512F36C84256AC47D813E2C1DD0D6520DF774B020E1E6E2EB29B1F3"
REDIRECT = "hcauth://auth/prod"
# Name the client announces to the appliance.
CLIENT_NAME = "cloudless-dishwasher"
# ID the client announces to the appliance. The appliance accepts only one connection per
# ID and drops the older one when a second client uses the same ID, so every simultaneous
# client (a second copy of this container, an hcpy script, ...) needs its own ID.
# Any 8 hex characters work; set HC_DEVICE_ID to change it.
DEVICE_ID = os.environ.get("HC_DEVICE_ID", "5b1e5b1e")


def b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b64decode(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def login_start():
    """Return (login URL, verifier, state)."""
    verifier = b64(secrets.token_bytes(32))
    state = b64(secrets.token_bytes(16))
    query = {
        "response_type": "code",
        "prompt": "login",
        "code_challenge": b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256",
        "client_id": APP_ID,
        "scope": "ReadOrigApi",
        "nonce": b64(secrets.token_bytes(16)),
        "state": state,
        "redirect_uri": REDIRECT,
    }
    return OAUTH + "authorize?" + urllib.parse.urlencode(query), verifier, state


def http(url, data=None, token=None):
    headers = {"User-Agent": CLIENT_NAME}
    if token:
        headers["Authorization"] = "Bearer " + token
    if data is not None:
        data = urllib.parse.urlencode(data).encode()
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read()


def login_finish(pasted, verifier):
    """Exchange the code for a token and download the key + appliance description.

    `pasted` can be any text containing the code: the hcauth:// address, the whole red
    console line ("Failed to launch 'hcauth://...'"), a copied network line, or just the
    code itself. Returns a list of profiles: {haId, brand, type, vib, key, iv?, zip(bytes)}.
    """
    pasted = (pasted or "").strip()
    if not pasted:
        raise RuntimeError("Nothing was pasted. Paste the red console line (or the hcauth:// address).")
    m = re.search(r"code=([^&'\"\s]+)", pasted)
    if m:
        code = m.group(1)
    elif "hcauth" in pasted or re.search(r"\s", pasted):
        raise RuntimeError("No 'code=...' found in the pasted text. Copy the whole line that "
                           "contains hcauth://auth/prod?code=...")
    else:
        code = pasted  # only the bare code
    try:
        tok = json.loads(http(OAUTH + "token", {
            "grant_type": "authorization_code",
            "client_id": APP_ID,
            "code_verifier": verifier,
            "code": urllib.parse.unquote(code),
            "redirect_uri": REDIRECT,
        }))["access_token"]
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Code rejected ({e.code}). It is only valid for a few minutes and "
                           "only once - click 'Open login page' and try again.") from e
    subject = json.loads(b64decode(tok.split(".")[1]))["sub"]

    for base in ASSET_URLS:
        try:
            appliances = json.loads(http(f"{base}api/account/v2/accounts/{subject}/paired-appliances",
                                         token=tok))["appliances"]
            break
        except urllib.error.HTTPError:
            continue
    else:
        raise RuntimeError("Could not fetch the list of appliances of this account.")

    profiles = []
    for app in appliances:
        ha = app["haId"]
        enc = json.loads(http(f"{base}api/appliance/v2/appliances/{ha}/encryption-information", token=tok))
        p = {"haId": ha, "brand": app.get("brand"), "type": app.get("haType"),
             "vib": app.get("vib"), "enc": "tls" if enc.get("tls") else "aes"}
        if enc.get("tls"):
            p["key"] = enc["tls"]["key"]
        else:
            p["key"], p["iv"] = enc["aes"]["key"], enc["aes"]["iv"]
        p["zip"] = http(f"{base}api/iddf/v1/iddf/{ha}", token=tok)
        profiles.append(p)
    return profiles


# --------------------------------------------------------------------------
# Appliance description (XML from the cloud) in a handy form

def local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_profile(zip_bytes):
    """Return {"description": {...}, "features": {uid: {...}}} with uid as int."""
    z = zipfile.ZipFile(io.BytesIO(zip_bytes))
    names = z.namelist()
    fm = ET.fromstring(z.read(next(n for n in names if n.endswith("_FeatureMapping.xml"))))
    dd = ET.fromstring(z.read(next(n for n in names if n.endswith("_DeviceDescription.xml"))))

    features, enums = {}, {}
    for el in fm.iter():
        t = local(el.tag)
        if t == "feature" and "refUID" in el.attrib:
            features[int(el.attrib["refUID"], 16)] = {"name": el.text}
        elif t == "enumDescription" and "refENID" in el.attrib:
            enums[int(el.attrib["refENID"], 16)] = {
                int(m.attrib["refValue"]): m.text for m in el if "refValue" in m.attrib}

    description = {}
    for el in dd.iter():
        t = local(el.tag)
        if t == "description":
            description = {local(c.tag): c.text for c in el if local(c.tag) != "pairableDeviceTypes"}
        if "uid" not in el.attrib:
            continue
        uid = int(el.attrib["uid"], 16)
        f = features.setdefault(uid, {"name": str(uid)})
        f["kind"] = t
        for k, v in el.attrib.items():
            if k in ("uid", "enumerationType"):
                continue
            f[k] = v
        if "enumerationType" in el.attrib:
            f["values"] = enums.get(int(el.attrib["enumerationType"], 16), {})
        if t == "program":
            f["options"] = [int(c.attrib.get("refUID") or c.attrib["uid"], 16)
                            for c in el if local(c.tag) == "option"
                            and (c.attrib.get("refUID") or c.attrib.get("uid"))]
    for f in features.values():
        for k in ("available",):
            if k in f:
                f[k] = f[k].lower() == "true"
    return {"description": description, "features": features}


# --------------------------------------------------------------------------
# Local connection

class Device:
    """Holds the WebSocket connection to the machine and its current state."""

    def __init__(self, host, profile, log=print):
        self.host = host
        self.psk = b64decode(profile["key"])
        if profile.get("enc") != "tls":
            raise RuntimeError("This appliance uses the older AES/HTTP encryption - not supported.")
        self.features = profile["features"]
        self.by_name = {f["name"]: uid for uid, f in self.features.items()}
        self.log = log
        self.state = {}          # uid -> raw value
        self.info = {}
        self.connected = False
        self.last_error = None
        self.ws = None
        self.sid = None
        self.msg_id = 0
        self.services = {}
        self.lock = threading.Lock()
        self.waiting = {}        # msgID -> [Event, reply]
        self.changed = threading.Condition()
        threading.Thread(target=self.loop, daemon=True).start()

    # ---- Connection -------------------------------------------------------
    def open(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        ctx.set_ciphers("PSK")
        ctx.set_psk_client_callback(lambda hint: ("HCCOM_Local_App", self.psk))
        sock = socket.create_connection((self.host, 443), timeout=15)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        sock = ctx.wrap_socket(sock)
        ws = websocket.WebSocket()
        ws.connect(f"wss://{self.host}:443/homeconnect", socket=sock)
        ws.settimeout(30)
        return ws

    def loop(self):
        delay = 2
        while True:
            try:
                self.ws = self.open()
                self.log(f"connected to {self.host}")
                idle = 0
                while True:
                    try:
                        # Keepalive: after 30 s of silence send a ping, after 3 silent
                        # periods give up and reconnect.
                        # also read control frames, so that a pong counts as a sign of life
                        opcode, msg = self.ws.recv_data(control_frame=True)
                        idle = 0
                    except websocket.WebSocketTimeoutException:
                        idle += 1
                        if idle > 2:
                            raise ConnectionError("no more answer")
                        self.ws.ping()
                        continue
                    if opcode == websocket.ABNF.OPCODE_CLOSE:
                        raise ConnectionError("connection closed")
                    if opcode not in (websocket.ABNF.OPCODE_TEXT, websocket.ABNF.OPCODE_BINARY):
                        continue
                    self.handle(json.loads(msg))
                    delay = 2
            except Exception as e:
                self.last_error = str(e) or type(e).__name__
                self.log(f"Connection: {self.last_error}")
            self.connected = False
            self.notify()
            try:
                self.ws and self.ws.close()
            except Exception:
                pass
            time.sleep(delay)
            delay = min(delay * 2, 60)

    def notify(self):
        with self.changed:
            self.changed.notify_all()

    # ---- Messages ------------------------------------------------------
    def send(self, resource, action="GET", data=None, version=None, wait=False):
        with self.lock:
            if version is None:
                version = self.services.get(resource.split("/")[1], 1)
            msg = {"sID": self.sid, "msgID": self.msg_id, "resource": resource,
                   "version": version, "action": action}
            if data is not None:
                msg["data"] = data if isinstance(data, list) else [data]
            slot = None
            if wait:
                slot = self.waiting[self.msg_id] = [threading.Event(), None]
            self.msg_id += 1
            self.ws.send(json.dumps(msg, separators=(",", ":")))
        if slot:
            if not slot[0].wait(8):
                raise TimeoutError("The machine did not answer")
            reply = slot[1]
            if "code" in reply:
                raise RuntimeError(f"The machine refused (error code {reply['code']})")
            return reply

    def handle(self, msg):
        res, action = msg.get("resource"), msg.get("action")
        slot = self.waiting.pop(msg.get("msgID"), None) if action == "RESPONSE" else None
        if slot:
            slot[1] = msg
            slot[0].set()
        if res == "/ei/initialValues" and action == "POST":
            self.sid = msg["sID"]
            self.msg_id = msg["data"][0]["edMsgID"]
            self.ws.send(json.dumps({
                "sID": msg["sID"], "msgID": msg["msgID"], "resource": res,
                "version": msg["version"], "action": "RESPONSE",
                "data": [{"deviceType": 2 if msg["version"] == 1 else "Application",
                          "deviceName": CLIENT_NAME, "deviceID": DEVICE_ID}]}))
            # the service versions are negotiated again for every session (reset them),
            # otherwise a reconnect would use stale versions
            self.services = {}
            # /ci/services must be asked with version 1; it then tells us the version of every
            # other service, which send() uses from now on
            self.send("/ci/services", version=1)
            return
        if "code" in msg:
            self.log(f"Error {msg['code']} on {res}")
            return
        data = msg.get("data") or []
        if res == "/ci/services":
            self.services = {s["service"]: s["version"] for s in data}
            if "iz" in self.services:
                self.send("/iz/info")
            else:
                self.send("/ci/authentication", data={"nonce": b64(secrets.token_bytes(32))}, version=2)
                self.send("/ci/info")
            self.send("/ei/deviceReady", action="NOTIFY", version=2)
            if "ni" in self.services:
                self.send("/ni/info")
            self.send("/ro/allMandatoryValues")
            self.send("/ro/allDescriptionChanges")
            self.connected = True
            self.last_error = None
        elif res in ("/iz/info", "/ci/info", "/ni/info") and data:
            self.info.update(data[0])
        elif res in ("/ro/values", "/ro/allMandatoryValues"):
            for v in data:
                if "uid" in v and "value" in v:
                    self.state[v["uid"]] = v["value"]
        elif res in ("/ro/descriptionChange", "/ro/allDescriptionChanges"):
            for c in data:
                f = self.features.setdefault(c["uid"], {"name": str(c["uid"])})
                for k in ("access", "available", "min", "max", "stepSize", "default"):
                    if k in c:
                        f[k] = c[k]
                if "value" in c:
                    self.state[c["uid"]] = c["value"]
        self.notify()

    # ---- Reading/writing values -------------------------------------------
    def decode(self, uid, value):
        f = self.features.get(uid, {})
        if "values" in f:
            return f["values"].get(int(value), value) if str(value).lstrip("-").isdigit() else value
        if f.get("name", "").endswith(("Root.SelectedProgram", "Root.ActiveProgram")):
            return self.features.get(value, {}).get("name", value) if value else None
        return value

    def values(self):
        """State as {name: value}."""
        return {self.features.get(uid, {}).get("name", str(uid)): self.decode(uid, v)
                for uid, v in list(self.state.items())}

    def uid(self, name):
        if name not in self.by_name:
            raise KeyError(f"{name} does not exist on this appliance")
        return self.by_name[name]

    def encode(self, uid, value):
        values = self.features[uid].get("values")
        if values and isinstance(value, str):
            for k, v in values.items():
                if v == value:
                    return k
            raise ValueError(f"{value} is not a valid value ({', '.join(values.values())})")
        return value

    def set(self, name, value):
        uid = self.uid(name)
        self.send("/ro/values", "POST", {"uid": uid, "value": self.encode(uid, value)}, wait=True)

    def start(self, program, options):
        opts = [{"uid": self.uid(n), "value": self.encode(self.uid(n), v)} for n, v in options.items()]
        self.send("/ro/activeProgram", "POST", {"program": self.uid(program), "options": opts}, wait=True)

    def select(self, program, options=None):
        """Preselect a program (and options) on the machine without starting it."""
        opts = [{"uid": self.uid(n), "value": self.encode(self.uid(n), v)} for n, v in (options or {}).items()]
        self.send("/ro/selectedProgram", "POST", {"program": self.uid(program), "options": opts}, wait=True)
