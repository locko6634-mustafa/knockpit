"""Signed requests to the running server, for the hook and for a second `knockpit` command."""
import hmac
import http.client
import json

from .auth import load_key, nonce, sign, target
from .paths import data_folder


def running_port(folder=None):
    """Port in `server.json`, or None."""
    try:
        port = json.loads(((folder or data_folder()) / "server.json").read_text(encoding="utf-8"))["port"]
        return port if type(port) is int and 0 < port < 65536 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def health(port, timeout=1.0):
    """Is the program on this port Knockpit?"""
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request("GET", "/api/health")
        r = c.getresponse()
        return r.status == 200 and json.loads(r.read(4096)).get("app") == "knockpit"
    except (OSError, ValueError, AttributeError, http.client.HTTPException):
        return False
    finally:
        c.close()


def known(port, folder=None, timeout=3):
    """Is a server with our key on this port? Asked before anything private is sent: another program may have taken the port of a server that was killed."""
    return (ask(port, "/hook/hello", {}, timeout, folder) or {}).get("state") == "here"


def ask(port, path, data, timeout, folder=None):
    """Reply of the server, or None if there is no server that knows the key."""
    key = load_key(folder or data_folder())
    if not key:
        return None
    body, once = json.dumps(data).encode("utf-8"), nonce()
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    try:
        c.request("POST", path, body, {"Content-Type": "application/json", "X-Knockpit-Nonce": once, "X-Knockpit-Signature": sign(key, "ask", target(port, path), once, body)})
        r = c.getresponse()
        raw = r.read(1 << 20)
        if r.status != 200 or not hmac.compare_digest(r.getheader("X-Knockpit-Signature") or "", sign(key, "reply", once, raw)):
            return None
        reply = json.loads(raw)
        return reply if isinstance(reply, dict) else None
    except (OSError, ValueError, TypeError, http.client.HTTPException):
        return None
    finally:
        c.close()
