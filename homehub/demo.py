"""Fake devices so the app can be tried (and tested) without real hardware.

Run:  python -m homehub --demo
"""

import asyncio
import datetime as dt
import subprocess

from . import config
from .live import _NO_WINDOW, ffmpeg_exe

_PATTERNS = ["testsrc2", "smptebars", "mandelbrot", "rgbtestsrc"]


def _ffmpeg_bytes(args):
    return subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", *args],
                          capture_output=True, check=True, creationflags=_NO_WINDOW).stdout


class DemoKasa:
    def __init__(self, settings):
        self.settings = settings
        self.last_error = None
        self.discovering = False
        self.devices = {
            "a1": {"name": "Living Room Lamp", "type": "bulb", "on": True, "brightness": 80,
                   "color": {"h": 30, "s": 60, "v": 80}, "room": "Living Room"},
            "a2": {"name": "Living Room Ceiling", "type": "dimmer", "on": False, "brightness": 50,
                   "room": "Living Room"},
            "b1": {"name": "Bedroom Strip", "type": "lightstrip", "on": True, "brightness": 40,
                   "color": {"h": 270, "s": 90, "v": 40}, "room": "Bedroom"},
            "c1": {"name": "Porch Light", "type": "wallswitch", "on": False, "room": "Outside"},
            "c2": {"name": "Office Desk", "type": "bulb", "on": True, "brightness": 100,
                   "color_temp": 4000, "room": "Office"},
        }

    async def poll_forever(self):
        while True:
            await asyncio.sleep(3600)

    async def discover(self):
        self.discovering = True
        await asyncio.sleep(1)
        self.discovering = False

    def _describe(self, i, d):
        c = d.get("color")
        if c:
            import colorsys
            r, g, b = colorsys.hsv_to_rgb(c["h"] / 360, c["s"] / 100, 1)
            c = dict(c, hex="#{:02x}{:02x}{:02x}".format(int(r * 255), int(g * 255), int(b * 255)))
        return {"id": i, "name": d["name"], "model": "DEMO", "host": "demo", "type": d["type"],
                "on": d["on"], "online": True,
                "room": self.settings.get("room_names", {}).get(i) or d.get("room", ""),
                "brightness": d.get("brightness"), "color": c,
                "color_temp": d.get("color_temp"),
                "color_temp_range": [2500, 6500] if "color_temp" in d else None}

    def list(self):
        return sorted((self._describe(i, d) for i, d in self.devices.items()),
                      key=lambda x: (x["room"], x["name"]))

    async def set_state(self, i, body):
        d = self.devices[i]
        for k in ("on", "brightness", "color_temp"):
            if body.get(k) is not None:
                d[k] = body[k]
        if body.get("color"):
            d["color"] = {"h": body["color"]["h"], "s": body["color"]["s"], "v": d.get("brightness", 100)}
        return self._describe(i, d)

    async def all_off(self, on):
        for d in self.devices.values():
            d["on"] = on

    async def close(self):
        pass


class DemoBlink:
    def __init__(self, settings):
        self.settings = settings
        self.state = "logged_out"
        self.message = ""
        self.live_sessions = {}
        self.cams = {
            "Front Door": {"type": "doorbell", "armed": True, "battery": "ok", "temp": 41},
            "Driveway": {"type": "catalina", "armed": True, "battery": "ok", "temp": 39},
            "Back Yard": {"type": "catalina", "armed": False, "battery": "low", "temp": 38},
            "Living Room": {"type": "owl", "armed": False, "battery": None, "temp": 70},
        }
        self.system_armed = True
        self._snaps = {}
        self._clips = []

    def status(self):
        return {"state": self.state, "message": self.message}

    async def refresh_forever(self):
        while True:
            await asyncio.sleep(3600)

    async def refresh(self, force=False):
        pass

    async def login(self, username, password):
        self.state = "needs_2fa"
        self.message = "Demo: enter any 6 digits."
        return self.status()

    async def verify_2fa(self, code):
        self.state, self.message = "ready", ""
        return self.status()

    async def logout(self):
        self.state = "logged_out"
        return self.status()

    def camera(self, name):
        if self.state != "ready":
            raise KeyError(name)
        return self.cams[name]

    def cameras(self):
        if self.state != "ready":
            return []
        return [{"id": str(n), "name": name, "type": c["type"], "online": True, "armed": c["armed"],
                 "system": "Home", "system_armed": self.system_armed, "battery": c["battery"],
                 "temperature": c["temp"], "wifi": -55, "motion": name == "Driveway",
                 "last_record": dt.datetime.now().isoformat(), "has_image": True,
                 "live": name in self.live_sessions}
                for n, (name, c) in enumerate(self.cams.items())]

    def systems(self):
        return [{"name": "Home", "armed": self.system_armed, "usb": True, "usb_full": False}] if self.state == "ready" else []

    async def snapshot_bytes(self, name):
        if name not in self._snaps:
            idx = list(self.cams).index(name) % len(_PATTERNS)
            self._snaps[name] = await asyncio.to_thread(_ffmpeg_bytes, [
                "-f", "lavfi", "-i", f"{_PATTERNS[idx]}=size=640x360", "-frames:v", "1",
                "-f", "image2", "-c:v", "mjpeg", "pipe:1"])
        return self._snaps[name]

    async def snap_new(self, name):
        await asyncio.sleep(1)

    async def set_camera_armed(self, name, armed):
        self.cams[name]["armed"] = bool(armed)

    async def set_system_armed(self, name, armed):
        self.system_armed = bool(armed)

    async def clips(self, force=False):
        if self.state != "ready":
            return []
        if not self._clips:
            now = dt.datetime.now()
            names = list(self.cams)
            self._clips = [{"id": f"demo{i}", "camera": names[i % len(names)],
                            "created_at": (now - dt.timedelta(hours=i * 5 + 1)).isoformat(timespec="seconds"),
                            "media": "", "thumbnail": "x", "watched": i > 2, "source": "pir"}
                           for i in range(9)]
            self._clips += [{"id": f"usb-1-{i}", "camera": names[i % len(names)],
                             "created_at": (now - dt.timedelta(hours=i * 7 + 3)).isoformat(timespec="seconds"),
                             "media": "", "thumbnail": None, "watched": True, "source": "usb",
                             "cached": (config.clips_cache_dir() / f"usb-1-{i}.mp4").exists()}
                            for i in range(4)]
            self._clips.sort(key=lambda c: c["created_at"], reverse=True)
        return self._clips

    async def clip_file(self, clip_id):
        path = config.clips_cache_dir() / f"{clip_id}.mp4"
        if not path.exists():
            if clip_id.startswith("usb"):
                await asyncio.sleep(3)  # pretend the Sync Module is uploading
            idx = int(clip_id.split("-")[-1].replace("demo", "")) % len(_PATTERNS)
            await asyncio.to_thread(_ffmpeg_bytes, [
                "-y", "-f", "lavfi", "-i", f"{_PATTERNS[idx]}=size=640x360:rate=15", "-t", "6",
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                "-movflags", "+faststart", str(path)])
        return path

    async def clip_thumbnail(self, clip_id):
        if clip_id.startswith("usb"):
            path = config.clips_cache_dir() / f"{clip_id}.mp4"
            if not path.exists():
                return None
        idx = int(clip_id.split("-")[-1].replace("demo", "")) % len(self.cams)
        return await self.snapshot_bytes(list(self.cams)[idx])

    async def save_clip(self, clip_id):
        src = await self.clip_file(clip_id)
        dest = config.saved_clips_dir() / src.name
        dest.write_bytes(src.read_bytes())
        return dest

    async def demo_ts(self, name):
        idx = list(self.cams).index(name) % len(_PATTERNS)
        proc = await asyncio.create_subprocess_exec(
            ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-re",
            "-f", "lavfi", "-i", f"{_PATTERNS[idx]}=size=640x360:rate=15",
            "-t", "30", "-c:v", "libx264", "-preset", "ultrafast", "-tune", "zerolatency",
            "-f", "mpegts", "pipe:1",
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        try:
            while True:
                chunk = await proc.stdout.read(188 * 64)
                if not chunk:
                    break
                yield chunk
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()

    async def stop_all_live(self):
        pass

    async def close(self):
        pass


class DemoRouter:
    def __init__(self, settings):
        self.settings = settings
        self.error = None
        self.updated_at = None
        self.guest = False
        self.blocked = {"5C-AA-01-00-00-07"}
        self.names = {}
        self.devs = [
            ("Office-PC", "192.168.0.100", "D8-5E-D3-00-00-01", "wired", None),
            ("Living-Room-TV", "192.168.0.112", "A4-77-33-00-00-02", "host_5g", -48),
            ("Bedroom-TV", "192.168.0.113", "A4-77-33-00-00-03", "host_5g", -61),
            ("Phone", "192.168.0.120", "F0-99-B6-00-00-04", "host_mlo", -42),
            ("Blink-Sync-Module", "192.168.0.130", "B0-09-DA-00-00-05", "host_2g", -55),
            ("KL130-Lamp", "192.168.0.141", "50-C7-BF-00-00-06", "host_2g", -63),
            ("Galaxy-Tab", "192.168.0.150", "5C-AA-01-00-00-07", "host_5g", -58),
            ("Kobra-3-Max", "192.168.0.160", "28-6D-CD-00-00-08", "host_2g", -66),
            ("", "192.168.0.199", "3E-11-22-00-00-09", "guest_2g", -70),
        ]

    @property
    def configured(self):
        return True

    async def poll_forever(self):
        while True:
            await asyncio.sleep(3600)

    async def refresh(self):
        pass

    def _data(self):
        devices = []
        for i, (h, ip, mac, band, sig) in enumerate(self.devs):
            if band.startswith("guest") and not self.guest:
                continue
            from .router_service import BAND_LABEL
            devices.append({"mac": mac, "ip": ip, "name": self.names.get(mac) or h or "Unknown device",
                            "hostname": h, "band": band, "band_label": BAND_LABEL[band],
                            "wired": band == "wired", "guest": band.startswith("guest"), "signal": sig,
                            "down": [2400000, 850000, 0, 12000, 3000, 100, 0, 500, 0][i],
                            "up": [300000, 20000, 0, 4000, 9000, 50, 0, 200, 0][i],
                            "online_time": 3600 * (i + 2), "active": mac not in self.blocked,
                            "new": band.startswith("guest"), "blocked": mac in self.blocked})
        return {"internet": "connected", "conn_type": "dhcp", "wan_ip": "203.0.113.42",
                "lan_ip": "192.168.0.1", "uptime": 86400 * 6 + 5000, "cpu": 0.12, "mem": 0.41,
                "clients_total": len(devices), "wired_total": 1, "wifi_total": len(devices) - 1,
                "guest_total": 1 if self.guest else 0, "down": 3270000, "up": 333000,
                "guest_wifi": {"guest_2g_enable": self.guest, "guest_5g_enable": self.guest},
                "guest_on": self.guest, "iot_wifi": {}, "iot_on": None, "devices": devices,
                "blocked_offline": []}

    def status(self):
        return {"configured": True, "error": None, "updated_at": None, "data": self._data(),
                "host": "192.168.0.1"}

    async def test_login(self):
        return self.status()

    async def set_guest(self, enable):
        self.guest = enable

    async def set_blocked(self, mac, block, name=""):
        (self.blocked.add if block else self.blocked.discard)(mac)

    async def reboot(self):
        pass

    def rename(self, mac, name):
        self.names[mac] = name

    async def firmware(self, force=False):
        return {"model": "Archer BE550", "hardware": "Archer BE550 v1.0",
                "installed": "1.1.2 Build 20250317 rel.61214(5553)", "latest": "1.2.1",
                "latest_build": "2025-08-13", "update_available": True,
                "page": "https://www.tp-link.com/us/support/download/archer-be550/v1/", "check_error": None}

    def open_update_page(self):
        pass


class DemoTV:
    def __init__(self, settings):
        from .tv_service import APPS
        self.apps = APPS
        self.tvs = {
            "lr": {"id": "lr", "name": "Living Room TV", "host": "192.168.0.112", "available": True,
                   "on": True, "app": "com.netflix.ninja", "app_name": "Netflix", "volume": 18,
                   "volume_max": 100, "muted": False, "model": "Google Chromecast HD",
                   "needs_pairing": False, "error": None},
            "br": {"id": "br", "name": "Bedroom TV", "host": "192.168.0.113", "available": True,
                   "on": False, "app": None, "app_name": None, "volume": 10, "volume_max": 100,
                   "muted": False, "model": "TCL Google TV", "needs_pairing": False, "error": None},
        }
        self.pairing = None

    async def poll_forever(self):
        while True:
            await asyncio.sleep(3600)

    def list(self):
        return {"tvs": list(self.tvs.values()),
                "discovered": [{"host": "192.168.0.114", "name": "Office TV"}],
                "apps": [{k: a[k] for k in ("id", "name", "color")} for a in self.apps],
                "pairing": self.pairing}

    async def start_pairing(self, host):
        self.pairing = host
        return {"name": "Office TV"}

    async def finish_pairing(self, code):
        self.pairing = None
        self.tvs["of"] = dict(self.tvs["br"], id="of", name="Office TV", host="192.168.0.114")
        return self.tvs["of"]

    def cancel_pairing(self):
        self.pairing = None

    def remove(self, tv_id):
        self.tvs.pop(tv_id)

    def rename(self, tv_id, name):
        self.tvs[tv_id]["name"] = name

    async def key(self, tv_id, key):
        t = self.tvs[tv_id]
        if key == "POWER":
            t["on"] = not t["on"]
            t["app"] = t["app_name"] = None
        elif key == "VOLUME_UP":
            t["volume"] = min(100, t["volume"] + 1)
        elif key == "VOLUME_DOWN":
            t["volume"] = max(0, t["volume"] - 1)
        elif key == "VOLUME_MUTE":
            t["muted"] = not t["muted"]
        elif key == "HOME":
            t["app"], t["app_name"] = "com.google.android.apps.tv.launcherx", "Home screen"

    async def launch(self, tv_id, app_id):
        a = next(x for x in self.apps if x["id"] == app_id)
        t = self.tvs[tv_id]
        t.update(on=True, app=a["pkg"], app_name=a["name"])

    async def text(self, tv_id, text):
        pass

    async def all_off(self):
        for t in self.tvs.values():
            t["on"] = False

    async def close(self):
        pass


class DemoWeather:
    def __init__(self, settings):
        self.loc = None

    async def search(self, text):
        return [{"name": "Springfield", "label": "Springfield, Illinois, US", "lat": 39.80, "lon": -89.64},
                {"name": "Springfield", "label": "Springfield, Missouri, US", "lat": 37.21, "lon": -93.29}]

    def set_location(self, loc):
        self.loc = loc

    async def current(self, force=False):
        if not self.loc:
            return {"configured": False}
        today = dt.date.today()
        days = [("Partly cloudy", "⛅", 58, 39, 10), ("Rain", "🌧️", 52, 44, 80), ("Showers", "🌦️", 55, 41, 45),
                ("Clear", "☀️", 61, 37, 0), ("Mostly clear", "🌤️", 63, 40, 5)]
        return {"configured": True, "location": self.loc["name"], "label": self.loc.get("label"),
                "temp": 54, "feels": 51, "condition": "Partly cloudy", "icon": "⛅", "wind": 8, "humidity": 62,
                "days": [{"date": (today + dt.timedelta(days=i)).isoformat(), "label": d[0], "icon": d[1],
                          "hi": d[2], "lo": d[3], "rain": d[4]} for i, d in enumerate(days)]}
