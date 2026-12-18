"""Google TV / Android TV control over the local network (androidtvremote2).

It uses the same protocol as the Google TV phone app: no developer mode and
no ADB. Pairing happens once per TV: the TV shows a code and you type it into HomeHub.
"""

import asyncio
import logging

from androidtvremote2 import AndroidTVRemote, CannotConnect, ConnectionClosed, InvalidAuth

from . import config

log = logging.getLogger("homehub.tv")

CERT = str(config.data_dir() / "tv_cert.pem")
KEY = str(config.data_dir() / "tv_key.pem")
SERVICE = "_androidtvremote2._tcp.local."

APPS = [
    {"id": "youtube", "name": "YouTube", "pkg": "com.google.android.youtube.tv", "color": "#ff0033"},
    {"id": "netflix", "name": "Netflix", "pkg": "com.netflix.ninja", "color": "#e50914"},
    {"id": "disney", "name": "Disney+", "pkg": "com.disney.disneyplus", "color": "#113ccf"},
    {"id": "prime", "name": "Prime Video", "pkg": "com.amazon.amazonvideo.livingroom", "color": "#00a8e1"},
    {"id": "max", "name": "Max", "pkg": "com.wbd.stream", "color": "#002be7"},
    {"id": "hulu", "name": "Hulu", "pkg": "com.hulu.livingroomplus", "color": "#1ce783"},
    {"id": "plex", "name": "Plex", "pkg": "com.plexapp.android", "color": "#e5a00d"},
    {"id": "spotify", "name": "Spotify", "pkg": "com.spotify.tv.android", "color": "#1db954"},
    {"id": "youtubetv", "name": "YouTube TV", "pkg": "com.google.android.youtube.tvunplugged", "color": "#ff0033"},
    {"id": "twitch", "name": "Twitch", "pkg": "tv.twitch.android.app", "color": "#9146ff"},
]
PKG_NAMES = {a["pkg"]: a["name"] for a in APPS}
PKG_NAMES.update({
    "com.google.android.apps.tv.launcherx": "Home screen",
    "com.google.android.tvlauncher": "Home screen",
    "com.android.tv.settings": "Settings",
    "com.google.android.katniss": "Google Assistant",
    "com.google.android.videos": "Google TV",
    "com.peacocktv.peacockandroid": "Peacock",
    "com.cbs.ott": "Paramount+",
    "com.crunchyroll.crunchyroid": "Crunchyroll",
})
ALLOWED_KEYS = {
    "POWER", "VOLUME_UP", "VOLUME_DOWN", "VOLUME_MUTE", "DPAD_UP", "DPAD_DOWN", "DPAD_LEFT",
    "DPAD_RIGHT", "DPAD_CENTER", "BACK", "HOME", "MEDIA_PLAY_PAUSE", "MEDIA_NEXT",
    "MEDIA_PREVIOUS", "MEDIA_REWIND", "MEDIA_FAST_FORWARD", "MEDIA_STOP", "CHANNEL_UP",
    "CHANNEL_DOWN", "SETTINGS", "SEARCH", "TV_INPUT", "MENU", "CAPTIONS", "GUIDE", "DEL",
}


class TV:
    def __init__(self, info):
        self.info = info            # {"host","name","mac"}
        self.remote: AndroidTVRemote | None = None
        self.available = False
        self.needs_pairing = False
        self.error = None
        self._task = None

    @property
    def id(self):
        return (self.info.get("mac") or self.info["host"]).replace(":", "").lower()

    def describe(self):
        r = self.remote
        vol = r.volume_info if r and self.available else None
        app = r.current_app if r and self.available else None
        dev = r.device_info if r and self.available else None
        return {
            "id": self.id,
            "name": self.info.get("name") or self.info["host"],
            "host": self.info["host"],
            "available": self.available,
            "on": bool(r.is_on) if r and self.available else False,
            "app": app,
            "app_name": PKG_NAMES.get(app or "", (app or "").split(".")[-1].title() if app else None),
            "volume": vol["level"] if vol else None,
            "volume_max": vol["max"] if vol else None,
            "muted": vol["muted"] if vol else None,
            "model": f"{dev['manufacturer']} {dev['model']}" if dev else None,
            "needs_pairing": self.needs_pairing,
            "error": self.error,
        }


class TVService:
    def __init__(self, settings):
        self.settings = settings
        self.tvs: dict[str, TV] = {}
        self.discovered: dict[str, dict] = {}   # host -> {"host","name"}
        self._pairing: AndroidTVRemote | None = None
        self._pairing_host = None
        self._zc = None
        self._browser = None

    # ---- lifecycle ---------------------------------------------------
    async def poll_forever(self):
        await self._make_cert()
        for info in self.settings.get("tvs", []):
            self._add(info)
        await self._start_discovery()
        while True:
            for tv in list(self.tvs.values()):
                if not tv.available and not tv.needs_pairing and (tv._task is None or tv._task.done()):
                    tv._task = asyncio.create_task(self._connect(tv))
            await asyncio.sleep(30)

    async def _make_cert(self):
        tmp = AndroidTVRemote("HomeHub", CERT, KEY, "127.0.0.1")
        await tmp.async_generate_cert_if_missing()

    def _add(self, info):
        tv = TV(info)
        self.tvs[tv.id] = tv
        tv._task = asyncio.create_task(self._connect(tv))
        return tv

    async def _connect(self, tv: TV):
        remote = AndroidTVRemote("HomeHub", CERT, KEY, tv.info["host"])
        try:
            await remote.async_connect()
        except InvalidAuth:
            tv.needs_pairing, tv.available = True, False
            tv.error = "This TV needs to be paired again."
            return
        except (CannotConnect, ConnectionClosed, OSError) as exc:
            tv.available = False
            tv.error = "TV is off or unreachable. Turn on its network standby to control it while it's off."
            log.debug("TV %s connect failed: %s", tv.info["host"], exc)
            return
        tv.remote, tv.available, tv.needs_pairing, tv.error = remote, True, False, None

        def on_avail(ok):
            tv.available = ok
        remote.add_is_available_updated_callback(on_avail)
        remote.keep_reconnecting(lambda: setattr(tv, "needs_pairing", True))

    async def close(self):
        for tv in self.tvs.values():
            if tv.remote:
                tv.remote.disconnect()
        if self._browser:
            await self._browser.async_cancel()
        if self._zc:
            await self._zc.async_close()

    # ---- discovery ---------------------------------------------------
    async def _start_discovery(self):
        try:
            from zeroconf import ServiceStateChange
            from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo, AsyncZeroconf
        except ImportError:
            return
        self._zc = AsyncZeroconf()

        def on_change(zeroconf, service_type, name, state_change):
            if state_change is ServiceStateChange.Added:
                asyncio.ensure_future(resolve(name))

        async def resolve(name):
            info = AsyncServiceInfo(SERVICE, name)
            if await info.async_request(self._zc.zeroconf, 3000):
                addrs = info.parsed_addresses()
                if addrs:
                    host = next((a for a in addrs if ":" not in a), addrs[0])
                    self.discovered[host] = {"host": host, "name": name.replace("." + SERVICE, "")}
        try:
            self._browser = AsyncServiceBrowser(self._zc.zeroconf, SERVICE, handlers=[on_change])
        except Exception as exc:  # noqa: BLE001
            log.warning("TV discovery unavailable: %s", exc)

    def list(self):
        paired = {tv.info["host"] for tv in self.tvs.values()}
        return {
            "tvs": [tv.describe() for tv in self.tvs.values()],
            "discovered": [d for h, d in self.discovered.items() if h not in paired],
            "apps": [{k: a[k] for k in ("id", "name", "color")} for a in APPS],
            "pairing": self._pairing_host,
        }

    # ---- pairing -----------------------------------------------------
    async def start_pairing(self, host):
        host = host.strip()
        if self._pairing:
            self._pairing.disconnect()
        self._pairing = AndroidTVRemote("HomeHub", CERT, KEY, host)
        try:
            name, mac = await self._pairing.async_get_name_and_mac()
        except CannotConnect:
            self._pairing = None
            raise RuntimeError(f"Couldn't reach a Google TV at {host}. Make sure it's on.")
        self._pairing_info = {"host": host, "name": name, "mac": mac}
        await self._pairing.async_start_pairing()
        self._pairing_host = host
        return {"name": name}

    async def finish_pairing(self, code):
        if not self._pairing:
            raise RuntimeError("Start pairing first.")
        try:
            await self._pairing.async_finish_pairing(code.strip().upper())
        except InvalidAuth:
            raise RuntimeError("That code didn't match. Check the code on the TV and try again.")
        except ConnectionClosed:
            self._pairing = None
            self._pairing_host = None
            raise RuntimeError("The TV cancelled pairing. Start again.")
        info = self._pairing_info
        self._pairing, self._pairing_host = None, None
        tvs = [t for t in self.settings.get("tvs", []) if t["host"] != info["host"]
               and t.get("mac") != info["mac"]]
        tvs.append(info)
        self.settings["tvs"] = tvs
        config.save_settings(self.settings)
        old = [k for k, tv in self.tvs.items() if tv.info["host"] == info["host"]]
        for k in old:
            if self.tvs[k].remote:
                self.tvs[k].remote.disconnect()
            del self.tvs[k]
        tv = self._add(info)
        await asyncio.sleep(1.5)
        return tv.describe()

    def cancel_pairing(self):
        if self._pairing:
            self._pairing.disconnect()
        self._pairing, self._pairing_host = None, None

    def remove(self, tv_id):
        tv = self.tvs.pop(tv_id, None)
        if tv and tv.remote:
            tv.remote.disconnect()
        self.settings["tvs"] = [t for t in self.settings.get("tvs", [])
                                if TV(t).id != tv_id]
        config.save_settings(self.settings)

    def rename(self, tv_id, name):
        tv = self.tvs[tv_id]
        tv.info["name"] = name.strip() or tv.info["name"]
        for t in self.settings.get("tvs", []):
            if TV(t).id == tv_id:
                t["name"] = tv.info["name"]
        config.save_settings(self.settings)

    # ---- control -----------------------------------------------------
    def _remote(self, tv_id):
        tv = self.tvs[tv_id]
        if not tv.available or not tv.remote:
            raise RuntimeError(f"{tv.info.get('name')} isn't connected right now.")
        return tv.remote

    async def key(self, tv_id, key):
        key = key.upper()
        if key not in ALLOWED_KEYS:
            raise ValueError("Unknown key")
        self._remote(tv_id).send_key_command(key)

    async def launch(self, tv_id, app_id):
        app = next((a for a in APPS if a["id"] == app_id), None)
        if not app:
            raise ValueError("Unknown app")
        self._remote(tv_id).send_launch_app_command(app["pkg"])

    async def text(self, tv_id, text):
        self._remote(tv_id).send_text(text)

    async def all_off(self):
        for tv in self.tvs.values():
            if tv.available and tv.remote and tv.remote.is_on:
                tv.remote.send_key_command("POWER")
