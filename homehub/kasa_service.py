"""Kasa / Tapo lights, plugs and switches over the local network (python-kasa)."""

import asyncio
import colorsys
import logging
import time

from kasa import Credentials, Device, Discover, Module

log = logging.getLogger("homehub.kasa")

ROOM_WORDS = [
    "living room", "family room", "dining room", "great room", "game room", "bonus room", "sunroom",
    "master bedroom", "guest bedroom", "guest room", "bedroom", "nursery", "kitchen", "office",
    "bathroom", "master bath", "bath", "laundry", "hallway", "hall", "foyer", "entry", "stairs",
    "basement", "attic", "garage", "den", "loft", "closet", "front porch", "back porch", "porch", "patio", "deck", "backyard",
    "back yard", "front yard", "driveway", "yard", "outside", "outdoor",
]


def guess_room(name):
    """'Living Room Lamp' -> 'Living Room', 'Sam's Bedroom Light' -> 'Sam's Bedroom'."""
    low = (name or "").lower()
    for word in sorted(ROOM_WORDS, key=len, reverse=True):
        i = low.find(word)
        if i >= 0:
            start = low.rfind(" ", 0, i - 1) + 1 if i > 0 and low[i - 2:i] == "s " else i
            room = name[start:i + len(word)].strip()
            return room[:1].upper() + room[1:]
    return ""


def _hsv_to_hex(h, s, v):
    r, g, b = colorsys.hsv_to_rgb((h or 0) / 360, (s or 0) / 100, max(v or 0, 1) / 100)
    return "#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255))


class KasaService:
    def __init__(self, settings, get_password):
        self.settings = settings
        self._get_password = get_password
        self.devices: dict[str, Device] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.last_error: str | None = None
        self.last_discovery: float | None = None
        self.discovering = False

    # ---- setup -------------------------------------------------------
    def _credentials(self):
        user = self.settings.get("tplink_username")
        pwd = self._get_password()
        if user and pwd:
            return Credentials(user, pwd)
        return None

    async def discover(self):
        if self.discovering:
            return
        self.discovering = True
        self.last_error = None
        creds = self._credentials()
        found: dict[str, Device] = {}
        try:
            result = await Discover.discover(credentials=creds, discovery_timeout=5)
            for dev in result.values():
                found[dev.host] = dev
            for host in self.settings.get("kasa_hosts", []):
                host = host.strip()
                if host and host not in found:
                    try:
                        dev = await Discover.discover_single(host, credentials=creds)
                        if dev:
                            found[host] = dev
                    except Exception as exc:  # noqa: BLE001
                        log.warning("Could not reach %s: %s", host, exc)
            for dev in found.values():
                try:
                    await dev.update()
                except Exception as exc:  # noqa: BLE001
                    log.warning("Update failed for %s: %s", dev.host, exc)
            # close connections for devices that disappeared
            for old in self.devices.values():
                if found.get(old.host) is not old:
                    await _safe_disconnect(old)
            self.devices = {self._id(d): d for d in found.values()}
            if not self.devices:
                self.last_error = (
                    "No Kasa devices found. Check that this PC is on the same "
                    "network, or add device IPs in Settings."
                )
        except Exception as exc:  # noqa: BLE001
            log.exception("Discovery failed")
            self.last_error = f"Discovery failed: {exc}"
        finally:
            self.discovering = False
            self.last_discovery = time.time()

    @staticmethod
    def _id(dev: Device) -> str:
        return (dev.mac or dev.host).replace(":", "").lower()

    def _lock(self, dev_id):
        return self._locks.setdefault(dev_id, asyncio.Lock())

    # ---- polling -----------------------------------------------------
    async def poll_forever(self):
        await self.discover()
        while True:
            await asyncio.sleep(max(2, int(self.settings.get("kasa_poll_seconds", 5))))
            # nothing found yet (PC just woke up, Wi-Fi blip): try again every 2 minutes
            if not self.devices and time.time() - (self.last_discovery or 0) > 120:
                await self.discover()
                continue
            for dev_id, dev in list(self.devices.items()):
                async with self._lock(dev_id):
                    try:
                        await dev.update()
                    except Exception as exc:  # noqa: BLE001
                        log.debug("Poll failed for %s: %s", dev.host, exc)

    # ---- state -------------------------------------------------------
    def describe(self, dev_id: str, dev: Device) -> dict:
        info = {
            "id": dev_id,
            "name": dev.alias or dev.model,
            "model": dev.model,
            "host": dev.host,
            "type": str(getattr(dev.device_type, "value", dev.device_type)),
            "on": bool(dev.is_on),
            "online": True,
            "room": self.settings.get("room_names", {}).get(dev_id) or guess_room(dev.alias or ""),
            "brightness": None,
            "color": None,
            "color_temp": None,
            "color_temp_range": None,
        }
        light = dev.modules.get(Module.Light) if hasattr(dev, "modules") else None
        if light is not None:
            try:
                if light.has_feature("brightness"):
                    info["brightness"] = light.brightness
                if light.has_feature("hsv"):
                    h, s, v = light.hsv
                    info["color"] = {"h": h, "s": s, "v": v, "hex": _hsv_to_hex(h, s, v)}
                if light.has_feature("color_temp"):
                    info["color_temp"] = light.color_temp
                    feat = light.get_feature("color_temp")
                    if feat is not None:
                        info["color_temp_range"] = [feat.minimum_value, feat.maximum_value]
            except Exception as exc:  # noqa: BLE001
                log.debug("Light read failed for %s: %s", dev.host, exc)
        return info

    def list(self) -> list[dict]:
        hidden = set(self.settings.get("hidden_devices", []))
        out = []
        for dev_id, dev in self.devices.items():
            if dev_id in hidden:
                continue
            try:
                out.append(self.describe(dev_id, dev))
            except Exception as exc:  # noqa: BLE001
                out.append({"id": dev_id, "name": dev.host, "online": False, "error": str(exc)})
        return sorted(out, key=lambda d: (d.get("room") or "~", d.get("name") or ""))

    # ---- control -----------------------------------------------------
    async def set_state(self, dev_id: str, body: dict) -> dict:
        dev = self.devices[dev_id]
        async with self._lock(dev_id):
            light = dev.modules.get(Module.Light)
            if "on" in body:
                await (dev.turn_on() if body["on"] else dev.turn_off())
            if light is not None:
                if body.get("brightness") is not None and light.has_feature("brightness"):
                    await light.set_brightness(int(body["brightness"]))
                if body.get("color") and light.has_feature("hsv"):
                    c = body["color"]
                    await light.set_hsv(int(c["h"]), int(c["s"]), int(c.get("v") or light.brightness or 100))
                if body.get("color_temp") and light.has_feature("color_temp"):
                    await light.set_color_temp(int(body["color_temp"]))
            await dev.update()
            return self.describe(dev_id, dev)

    async def all_off(self, on: bool):
        tasks = [self.set_state(i, {"on": on}) for i in self.devices]
        await asyncio.gather(*tasks, return_exceptions=True)

    async def close(self):
        for dev in self.devices.values():
            await _safe_disconnect(dev)


async def _safe_disconnect(dev):
    try:
        await dev.disconnect()
    except Exception:  # noqa: BLE001
        pass
