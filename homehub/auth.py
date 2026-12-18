"""Phone access sign-in: password hashing, sessions and login rate limiting."""

import hashlib
import hmac
import secrets
import socket
import time

from . import config

SESSION_DAYS = 30
COOKIE = "hh_session"
MAX_FAILS = 5
LOCK_SECONDS = 15 * 60


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str | None) -> bool:
    if not stored or not stored.startswith("scrypt$"):
        return False
    _, salt_hex, digest_hex = stored.split("$")
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt_hex), n=2 ** 14, r=8, p=1, dklen=32)
    return hmac.compare_digest(digest.hex(), digest_hex)


class PhoneAuth:
    def __init__(self, settings):
        self.settings = settings
        self._fails: dict[str, list[float]] = {}

    # ---- password ----------------------------------------------------
    @property
    def password_set(self):
        return bool(self.settings.get("phone_password_hash"))

    def set_password(self, password: str):
        self.settings["phone_password_hash"] = hash_password(password)
        self.settings["phone_sessions"] = {}       # sign out every phone
        config.save_settings(self.settings)

    # ---- rate limiting -----------------------------------------------
    def locked_for(self, ip) -> int:
        now = time.time()
        fails = [t for t in self._fails.get(ip, []) if now - t < LOCK_SECONDS]
        self._fails[ip] = fails
        if len(fails) >= MAX_FAILS:
            return int(LOCK_SECONDS - (now - fails[0]))
        return 0

    def login(self, ip, password) -> str | None:
        if self.locked_for(ip):
            return None
        if check_password(password, self.settings.get("phone_password_hash")):
            self._fails.pop(ip, None)
            sid = secrets.token_urlsafe(32)
            sessions = self._sessions()
            sessions[_h(sid)] = int(time.time() + SESSION_DAYS * 86400)
            config.save_settings(self.settings)
            return sid
        self._fails.setdefault(ip, []).append(time.time())
        return None

    # ---- sessions ----------------------------------------------------
    def _sessions(self):
        sessions = self.settings.setdefault("phone_sessions", {})
        now = time.time()
        for k in [k for k, exp in sessions.items() if exp < now]:
            del sessions[k]
        return sessions

    def valid(self, sid) -> bool:
        return bool(sid) and _h(sid) in self._sessions()

    def logout(self, sid):
        self._sessions().pop(_h(sid or ""), None)
        config.save_settings(self.settings)

    def sign_out_all(self):
        self.settings["phone_sessions"] = {}
        config.save_settings(self.settings)

    def session_count(self):
        return len(self._sessions())


def _h(sid: str) -> str:
    return hashlib.sha256(sid.encode()).hexdigest()


def local_addresses():
    """This PC's addresses: Tailscale (100.64.0.0/10) first, then LAN."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:  # the address used for outbound traffic (usually the LAN one)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    ips.discard("127.0.0.1")

    def is_tailscale(ip):
        a, b = (int(x) for x in ip.split(".")[:2])
        return a == 100 and 64 <= b <= 127
    tail = sorted(ip for ip in ips if is_tailscale(ip))
    lan = sorted(ip for ip in ips if not is_tailscale(ip))
    return {"tailscale": tail, "lan": lan, "hostname": socket.gethostname()}
