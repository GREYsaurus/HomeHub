"""TP-Link Archer router (BE550 / BE9300 and friends) via tplinkrouterc6u.

The router's web admin allows only one signed-in session at a time, so
HomeHub signs in, reads or changes what it needs, and signs out right away.
That keeps it from locking you out of the router's web page or the
Tether app for long.
"""

import asyncio
import logging
import re
import time
import webbrowser

from aiohttp import ClientSession, ClientTimeout

from tplinkrouterc6u import Connection, TplinkRouterProvider

from . import config

log = logging.getLogger("homehub.router")

BAND_LABEL = {
    "host_2g": "Wi-Fi 2.4 GHz", "host_5g": "Wi-Fi 5 GHz", "host_5g_2": "Wi-Fi 5 GHz-2",
    "host_6g": "Wi-Fi 6 GHz", "host_mlo": "Wi-Fi 7 MLO",
    "guest_2g": "Guest 2.4 GHz", "guest_5g": "Guest 5 GHz", "guest_5g_2": "Guest 5 GHz-2",
    "guest_6g": "Guest 6 GHz", "iot_2g": "IoT 2.4 GHz", "iot_5g": "IoT 5 GHz", "iot_6g": "IoT 6 GHz",
    "wired": "Wired", "unknown": "Unknown",
}
GUEST_BANDS = [("guest_2g_enable", Connection.GUEST_2G), ("guest_5g_enable", Connection.GUEST_5G),
               ("guest_5g_2_enable", Connection.GUEST_5G_2), ("guest_6g_enable", Connection.GUEST_6G)]
IOT_BANDS = [("iot_2g_enable", Connection.IOT_2G), ("iot_5g_enable", Connection.IOT_5G),
             ("iot_6g_enable", Connection.IOT_6G)]


class RouterService:
    def __init__(self, settings):
        self.settings = settings
        self._client_cls = None
        self._lock = asyncio.Lock()
        self.data: dict | None = None
        self.error: str | None = None
        self.updated_at: float | None = None
        self._fw: dict | None = None
        self._fw_at = 0.0

    # ---- config ------------------------------------------------------
    @property
    def configured(self):
        return bool(self.settings.get("router_host") and config.get_secret("router_password"))

    def _host(self):
        host = (self.settings.get("router_host") or "").strip()
        if host and not host.startswith("http"):
            host = "http://" + host
        return host.rstrip("/")

    # ---- session helper (runs in a worker thread) --------------------
    def _with_router(self, fn):
        host, pwd = self._host(), config.get_secret("router_password")
        if not host or not pwd:
            raise RuntimeError("Router isn't set up yet")
        if self._client_cls is None:
            router = TplinkRouterProvider.get_client(host, pwd)
            self._client_cls = type(router)
            log.info("Router client: %s", self._client_cls.__name__)
        else:
            router = self._client_cls(host, pwd)
        router.authorize()
        try:
            return fn(router)
        finally:
            try:
                router.logout()
            except Exception:  # noqa: BLE001
                pass

    async def _run(self, fn):
        async with self._lock:
            return await asyncio.to_thread(self._with_router, fn)

    # ---- polling -----------------------------------------------------
    async def poll_forever(self):
        while True:
            if self.configured:
                await self.refresh()
            await asyncio.sleep(max(30, int(self.settings.get("router_poll_seconds", 60))))

    async def refresh(self):
        def read(router):
            status = router.get_status()
            blocked = []
            try:
                blocked = [d.macaddr.upper() for d in router.get_blocked_devices()]
            except Exception:  # noqa: BLE001
                pass
            return status, blocked
        try:
            status, blocked = await self._run(read)
            self.data = self._describe(status, blocked)
            self.error = None
            self.updated_at = time.time()
        except Exception as exc:  # noqa: BLE001
            self._client_cls = None if "support" in str(exc).lower() else self._client_cls
            self.error = _friendly(exc)
            log.warning("Router refresh failed: %s", exc)

    def _describe(self, s, blocked):
        known = self.settings.setdefault("known_devices", {})
        names = self.settings.get("device_names", {})
        now = int(time.time())
        first_run = not known
        devices = []
        changed = False
        for d in s.devices:
            mac = d.macaddr.upper()
            first = known.get(mac)
            if first is None:
                # on the very first scan everything is "already known"
                known[mac] = first = (0 if first_run else now)
                changed = True
            band = getattr(d.type, "value", str(d.type))
            devices.append({
                "mac": mac,
                "ip": d.ipaddr,
                "name": names.get(mac) or d.hostname or "Unknown device",
                "hostname": d.hostname,
                "band": band,
                "band_label": BAND_LABEL.get(band, band),
                "wired": band == "wired",
                "guest": band.startswith("guest"),
                "signal": d.signal,
                "down": d.down_speed,
                "up": d.up_speed,
                "online_time": d.online_time,
                "active": bool(d.active),
                "new": first > 0 and now - first < 24 * 3600,
                "blocked": mac in blocked,
            })
        if changed:
            config.save_settings(self.settings)
        devices.sort(key=lambda x: (not x["active"], x["name"].lower()))
        guest = {k: getattr(s, k) for k, _ in GUEST_BANDS if getattr(s, k, None) is not None}
        iot = {k: getattr(s, k) for k, _ in IOT_BANDS if getattr(s, k, None) is not None}
        return {
            "internet": s.internet_status,
            "conn_type": s.conn_type,
            "wan_ip": s.wan_ipv4_addr,
            "lan_ip": getattr(s, "lan_ipv4_addr", None),
            "uptime": s.wan_ipv4_uptime,
            "cpu": s.cpu_usage,
            "mem": s.mem_usage,
            "clients_total": s.clients_total,
            "wired_total": s.wired_total,
            "wifi_total": s.wifi_clients_total,
            "guest_total": s.guest_clients_total,
            "down": s.clients_down_speed,
            "up": s.clients_up_speed,
            "guest_wifi": guest,
            "guest_on": any(guest.values()) if guest else None,
            "iot_wifi": iot,
            "iot_on": any(iot.values()) if iot else None,
            "devices": devices,
            "blocked_offline": [m for m in blocked if m not in {d["mac"] for d in devices}],
        }

    def status(self):
        return {"configured": self.configured, "error": self.error, "updated_at": self.updated_at,
                "data": self.data, "host": self.settings.get("router_host", "")}

    # ---- actions -----------------------------------------------------
    async def test_login(self):
        self._client_cls = None
        await self.refresh()
        return self.status()

    async def set_guest(self, enable: bool):
        bands = [c for key, c in GUEST_BANDS if (self.data or {}).get("guest_wifi", {}).get(key) is not None]
        if not bands:
            bands = [Connection.GUEST_2G, Connection.GUEST_5G]

        def act(router):
            for band in bands:
                try:
                    router.set_wifi(band, enable)
                except Exception as exc:  # noqa: BLE001
                    log.info("set_wifi %s failed: %s", band, exc)
        await self._run(act)
        await asyncio.sleep(2)
        await self.refresh()

    async def set_blocked(self, mac: str, block: bool, name: str = ""):
        def act(router):
            if block:
                ac = router.get_access_control()
                if ac.enable and ac.mode == "whitelist":
                    raise RuntimeError(
                        "Your router's Access Control is in allow-list mode, so blocking from "
                        "HomeHub would do nothing. Switch it to block-list mode in the router settings.")
                router.block_device(mac, name)
                if not ac.enable:
                    router.set_access_control(enable=True, mode="blacklist")
            else:
                router.unblock_device(mac)
        await self._run(act)
        await asyncio.sleep(1)
        await self.refresh()

    async def reboot(self):
        await self._run(lambda router: router.reboot())
        self.data = None
        self.error = "Router is restarting. This takes about 2 minutes."

    def rename(self, mac, name):
        self.settings.setdefault("device_names", {})[mac.upper()] = name.strip()
        config.save_settings(self.settings)
        if self.data:
            for d in self.data["devices"]:
                if d["mac"] == mac.upper():
                    d["name"] = name.strip() or d["hostname"] or "Unknown device"


    # ---- firmware ----------------------------------------------------
    async def firmware(self, force=False):
        """Installed firmware (from the router) and the newest one on TP-Link's US download page."""
        if not force and self._fw and time.time() - self._fw_at < 6 * 3600:
            return self._fw
        fw = await self._run(lambda router: router.get_firmware())
        info = {"model": fw.model, "hardware": fw.hardware_version, "installed": fw.firmware_version,
                "latest": None, "latest_build": None, "update_available": None, "page": None,
                "check_error": None}
        try:
            latest = await _latest_firmware(fw.model, fw.hardware_version)
            if latest:
                info.update(latest)
                info["update_available"] = _ver(latest["latest"]) > _ver(fw.firmware_version)
            else:
                info["check_error"] = "Couldn't find this model's firmware on TP-Link's site."
        except Exception as exc:  # noqa: BLE001
            log.info("Firmware check failed: %s", exc)
            info["check_error"] = "Couldn't reach TP-Link's site to check for updates."
        self._fw, self._fw_at = info, time.time()
        return info

    def open_update_page(self):
        """Open the router's own admin page, where it downloads and installs the update itself."""
        webbrowser.open(self._host() or "http://192.168.0.1")


def _ver(text):
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", text or "")
    return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)


async def _latest_firmware(model, hardware):
    hw = re.search(r"v?\s*(\d+)(?:\.\d+)?\s*$", (hardware or "").strip(), re.I)
    hw_major = hw.group(1) if hw else "1"
    slug = re.sub(r"[^a-z0-9]+", "-", (model or "").lower()).strip("-")
    page = f"https://www.tp-link.com/us/support/download/{slug}/v{hw_major}/"
    async with ClientSession(timeout=ClientTimeout(total=15),
                             headers={"User-Agent": "Mozilla/5.0 HomeHub"}) as s:
        async with s.get(page) as r:
            if r.status != 200:
                return None
            html = await r.text()
    name = r"\s*".join(re.escape(part) for part in (model or "").split())
    pat = re.compile(name + r"\s*\(US\)_V" + hw_major + r"_(\d+\.\d+\.\d+)\s*Build\s*(\d{8})", re.I)
    found = pat.findall(html)
    if not found:
        return None
    ver, build = max(found, key=lambda vb: (_ver(vb[0]), vb[1]))
    return {"latest": ver, "latest_build": f"{build[:4]}-{build[4:6]}-{build[6:]}", "page": page}


def _friendly(exc):
    text = str(exc)
    low = text.lower()
    if "password" in low or "authoriz" in low or "login" in low:
        return ("Couldn't sign in to the router. Check the local admin password (the one for "
                "the router's web page, not your TP-Link ID). If you're signed in to the router's "
                "web page or Tether right now, sign out and try again.")
    if "timed out" in low or "connection" in low or "max retries" in low:
        return "Couldn't reach the router. Check the router address in Settings."
    return f"Router error: {text[:200]}"
