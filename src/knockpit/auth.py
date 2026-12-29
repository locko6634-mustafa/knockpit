"""Who may talk to the local server.

The key lives in the data folder, readable only by the user. A page gets in with a one-time ticket from the `knockpit` command and keeps a cookie;
the hook signs its requests with the key and checks the signature of every reply. Another user of the same computer has neither.
Browsers send the cookies of 127.0.0.1 to every port. When Knockpit ends, a program of another user could take its port and be asked by a page that is
still open. So the cookie is made anew at every start: one seen that way opens nothing.
"""
import hashlib
import hmac
import secrets
import threading
import time

from .paths import private_folder, write_private

SKEW = 60


def load_key(folder, create=False):
    """The key, or None if there is none yet."""
    path = folder / "key"
    try:
        key = path.read_text(encoding="ascii").strip()
        if len(key) >= 40:
            return key
    except (OSError, ValueError):
        pass
    if not create:
        return None
    private_folder(folder)
    write_private(path, secrets.token_urlsafe(32))
    return path.read_text(encoding="ascii").strip()


def sign(key, *parts):
    mac = hmac.new(key.encode("ascii"), digestmod=hashlib.sha256)
    for p in parts:
        p = p if isinstance(p, bytes) else p.encode("utf-8")
        mac.update(len(p).to_bytes(8, "big") + p)
    return mac.hexdigest()


def target(port, path):
    """What a request is signed for. With the port in it, a program that took the usual port cannot pass the request on to the real server on another one."""
    return f"127.0.0.1:{port}{path}"


def nonce(now=time.time):
    return f"{int(now())}.{secrets.token_hex(16)}"


class Auth:
    def __init__(self, key, now=time.time):
        self._key, self._now = key, now
        self.cookie = secrets.token_urlsafe(32)
        self._tickets, self._seen = {}, {}
        self._lock = threading.Lock()

    def ticket(self, seconds=600):
        t = secrets.token_urlsafe(24)
        with self._lock:
            now = self._now()
            self._tickets = {hashed: end for hashed, end in self._tickets.items() if end > now}
            self._tickets[self._hash(t)] = now + seconds
        return t

    @staticmethod
    def _hash(ticket):
        return hashlib.sha256(ticket.encode("utf-8", "replace")).digest()

    def redeem(self, ticket):
        """A ticket opens the door once."""
        with self._lock:
            return self._tickets.pop(self._hash(ticket), 0) > self._now()

    def cookie_ok(self, value):
        return hmac.compare_digest(value.encode("utf-8", "replace"), self.cookie.encode("ascii"))

    def signed_ok(self, goal, once, body, signature):
        """A request of the hook or of a second `knockpit` command; `goal`: see `target`."""
        try:
            made = int(once.split(".", 1)[0])
        except ValueError:
            return False
        now = self._now()
        good = hmac.compare_digest(sign(self._key, "ask", goal, once, body).encode("ascii"), signature.encode("utf-8", "replace"))
        if not good or abs(now - made) > SKEW:
            return False
        with self._lock:
            self._seen = {k: z for k, z in self._seen.items() if now - z <= 2 * SKEW}
            if once in self._seen:
                return False
            self._seen[once] = now
        return True

    def reply_signature(self, once, body):
        return sign(self._key, "reply", once, body)
