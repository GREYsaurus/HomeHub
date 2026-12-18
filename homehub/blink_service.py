"""Blink cameras: login (with 2FA), status, snapshots, clips and live view."""

import asyncio
import datetime as dt
import hashlib
import logging
import re
import time

from aiohttp import ClientSession
from blinkpy import api as blink_api
from blinkpy.auth import Auth, BlinkTwoFARequiredError
from blinkpy.blinkpy import Blink

from . import config
from .live import _NO_WINDOW, ffmpeg_exe

log = logging.getLogger("homehub.blink")


class BlinkService:
    def __init__(self, settings):
        self.settings = settings
        self.session: ClientSession | None = None
        self.blink: Blink | None = None
        self.state = "logged_out"   # logged_out | needs_2fa | ready | error
        self.message = ""
        self._refresh_lock = asyncio.Lock()
        self._clips: list[dict] = []
        self._clips_at = 0.0
        self._usb_items: dict[str, tuple] = {}   # clip id -> (sync module, manifest item)
        self.live_sessions: dict[str, asyncio.Task] = {}

    # ---- auth ---------------------------------------------------------
    async def _new_blink(self, login_data):
        if self.session is None or self.session.closed:
            self.session = ClientSession()
        blink = Blink(session=self.session, refresh_rate=int(self.settings.get("blink_refresh_seconds", 30)))
        blink.auth = Auth(login_data, no_prompt=True, session=self.session,
                          callback=self._on_token_refresh)
        return blink

    def _on_token_refresh(self, *args, **kwargs):
        if self.blink:
            config.save_blink_tokens(self.blink.auth.login_attributes)

    async def resume(self):
        """Log in with saved tokens, if any."""
        tokens = config.load_blink_tokens()
        if not tokens:
            return
        try:
            self.blink = await self._new_blink(tokens)
            ok = await self.blink.start()
        except BlinkTwoFARequiredError:
            ok = False
        except Exception as exc:  # noqa: BLE001
            log.warning("Saved Blink login failed: %s", exc)
            ok = False
        if ok:
            self._ready()
        else:
            self.state = "logged_out"
            self.message = "Your Blink session expired. Please sign in again."

    async def login(self, username, password):
        self.blink = await self._new_blink({"username": username, "password": password})
        try:
            ok = await self.blink.start()
        except BlinkTwoFARequiredError:
            self.state = "needs_2fa"
            self.message = "Blink sent you a verification code by email or text."
            return self.status()
        except Exception as exc:  # noqa: BLE001
            ok = False
            self.message = str(exc)
        if ok:
            self._ready()
        else:
            self.state = "logged_out"
            self.message = self.message or "Blink sign-in failed. Check your email and password."
        return self.status()

    async def verify_2fa(self, code):
        if not self.blink or self.state != "needs_2fa":
            return self.status()
        ok = await self.blink.send_2fa_code(code.strip())
        if ok:
            self._ready()
        else:
            self.message = "That code didn't work. Try again, or sign in again for a new code."
        return self.status()

    def _ready(self):
        self.state = "ready"
        self.message = ""
        config.save_blink_tokens(self.blink.auth.login_attributes)
        # drop the password from memory once we have tokens
        self.blink.auth.data.pop("password", None)

    async def logout(self):
        await self.stop_all_live()
        config.save_blink_tokens(None)
        self.blink = None
        self.state = "logged_out"
        self.message = ""
        self._clips = []

    def status(self):
        return {"state": self.state, "message": self.message}

    # ---- refresh -----------------------------------------------------
    async def refresh_forever(self):
        await self.resume()
        while True:
            await asyncio.sleep(max(15, int(self.settings.get("blink_refresh_seconds", 30))))
            if self.state == "ready":
                await self.refresh()

    async def refresh(self, force=False):
        if self.state != "ready":
            return
        async with self._refresh_lock:
            try:
                await self.blink.refresh(force=force)
            except Exception as exc:  # noqa: BLE001
                log.warning("Blink refresh failed: %s", exc)

    # ---- cameras -----------------------------------------------------
    def cameras(self) -> list[dict]:
        if self.state != "ready":
            return []
        out = []
        for name, cam in self.blink.cameras.items():
            sync = cam.sync
            out.append({
                "id": str(cam.camera_id),
                "name": name,
                "type": cam.product_type or cam.camera_type or "camera",
                "online": _safe(lambda: cam.online, True),
                "armed": bool(cam.arm),
                "system": sync.name,
                "system_armed": bool(_safe(lambda: sync.arm, False)),
                "battery": cam.battery,
                "temperature": cam.temperature,
                "wifi": cam.wifi_strength,
                "motion": bool(cam.motion_detected),
                "last_record": cam.last_record,
                "has_image": cam.image_from_cache is not None,
                "live": name in self.live_sessions,
            })
        return sorted(out, key=lambda c: c["name"].lower())

    def systems(self) -> list[dict]:
        if self.state != "ready":
            return []
        return [{"name": n, "armed": bool(_safe(lambda: s.arm, False)),
                 "usb": bool(_safe(lambda: s.local_storage, False)),
                 "usb_full": bool(_safe(lambda: s.local_storage_full, False))}
                for n, s in self.blink.sync.items()]

    def camera(self, name):
        if self.state != "ready":
            raise KeyError(name)
        return self.blink.cameras[name]

    async def snapshot_bytes(self, name):
        return self.camera(name).image_from_cache

    async def snap_new(self, name):
        cam = self.camera(name)
        await cam.snap_picture()
        await asyncio.sleep(5)  # camera needs a moment to upload
        await self.refresh(force=True)

    async def set_camera_armed(self, name, armed):
        await self.camera(name).async_arm(bool(armed))
        await asyncio.sleep(2)
        await self.refresh(force=True)

    async def set_system_armed(self, name, armed):
        await self.blink.sync[name].async_arm(bool(armed))
        await asyncio.sleep(2)
        await self.refresh(force=True)

    # ---- clips -------------------------------------------------------
    async def clips(self, force=False) -> list[dict]:
        if self.state != "ready":
            return []
        if not force and time.time() - self._clips_at < 60:
            return self._clips
        days = int(self.settings.get("clip_days", 7))
        since = (dt.datetime.now() - dt.timedelta(days=days)).strftime("%Y/%m/%d %H:%M:%S")
        items = await self.blink.get_videos_metadata(since=since, stop=6)
        clips = []
        for it in items:
            if it.get("deleted") or not it.get("media"):
                continue
            clips.append({
                "id": str(it.get("id") or _hash(it["media"])),
                "camera": it.get("device_name", ""),
                "created_at": it.get("created_at"),
                "media": it["media"],
                "thumbnail": it.get("thumbnail"),
                "watched": bool(it.get("watched")),
                "source": it.get("source", ""),
            })
        clips.extend(self._usb_clips(dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)))
        clips.sort(key=lambda c: _ts(c.get("created_at")), reverse=True)
        self._clips = clips
        self._clips_at = time.time()
        return clips

    def _usb_clips(self, since_utc):
        """Clips stored on a Sync Module's USB drive (from its local-storage manifest)."""
        out = []
        self._usb_items = {}
        for sync in self.blink.sync.values():
            if not _safe(lambda: sync.local_storage, False):
                continue
            manifest = sync._local_storage.get("manifest") or []  # blinkpy keeps it here
            for item in manifest:
                created = item.created_at
                if created.tzinfo is None:
                    created = created.replace(tzinfo=dt.timezone.utc)
                if created < since_utc:
                    continue
                clip_id = f"usb-{sync.network_id}-{item.id}"
                self._usb_items[clip_id] = (sync, item)
                path = config.clips_cache_dir() / f"{_slug(item.name)}-{clip_id}.mp4"
                out.append({
                    "id": clip_id,
                    "camera": item.name,
                    "created_at": created.isoformat(),
                    "media": "",
                    "thumbnail": None,
                    "watched": True,
                    "source": "usb",
                    "cached": path.exists(),
                    "size_kb": item.size,
                })
        return out

    def _find_clip(self, clip_id):
        for c in self._clips:
            if c["id"] == clip_id:
                return c
        raise KeyError(clip_id)

    async def clip_file(self, clip_id):
        """Download a clip once into the local cache and return its path."""
        clip = self._find_clip(clip_id)
        path = config.clips_cache_dir() / f"{_slug(clip['camera'])}-{clip['id']}.mp4"
        if (not path.exists() or path.stat().st_size == 0) and clip.get("source") == "usb":
            await self._download_usb(clip_id, path)
        elif not path.exists() or path.stat().st_size == 0:
            resp = await self.blink.do_http_get(clip["media"])
            if resp is None or resp.status != 200:
                raise RuntimeError(f"Blink returned {getattr(resp, 'status', 'nothing')} for this clip")
            tmp = path.with_suffix(".part")
            tmp.write_bytes(await resp.read())
            tmp.replace(path)
        return path

    async def _download_usb(self, clip_id, path):
        """Ask the Sync Module to upload a USB clip to Blink, then download it."""
        sync, item = self._usb_items[clip_id]
        url = self.blink.urls.base_url + item.url()
        last_status = None
        for attempt in range(3):
            await item.prepare_download(self.blink)   # sync module uploads the clip
            resp = await blink_api.http_get(self.blink, url=url, stream=True, json=False)
            last_status = getattr(resp, "status", None)
            if resp is not None and last_status == 200:
                data = await resp.read()
                if data:
                    tmp = path.with_suffix(".part")
                    tmp.write_bytes(data)
                    tmp.replace(path)
                    return
            await asyncio.sleep(3 * (attempt + 1))
        raise RuntimeError(
            f"The Sync Module didn't hand over this clip (status {last_status}). "
            "It may be busy or offline. Try again in a minute."
        )

    async def clip_thumbnail(self, clip_id):
        clip = self._find_clip(clip_id)
        if clip.get("source") == "usb":
            # no thumbnail from Blink for USB clips; make one once the clip is downloaded
            path = config.clips_cache_dir() / f"{_slug(clip['camera'])}-{clip_id}.mp4"
            return await asyncio.to_thread(_frame_from_video, path) if path.exists() else None
        thumb = clip.get("thumbnail")
        if not thumb:
            return None
        for addr in (thumb, thumb + ".jpg"):
            resp = await self.blink.do_http_get(addr)
            if resp is not None and resp.status == 200:
                return await resp.read()
        return None

    async def save_clip(self, clip_id):
        clip = self._find_clip(clip_id)
        src = await self.clip_file(clip_id)
        stamp = (clip.get("created_at") or "")[:19].replace(":", "-").replace("T", " ")
        dest = config.saved_clips_dir() / f"{_slug(clip['camera'])} {stamp}.mp4"
        dest.write_bytes(src.read_bytes())
        return dest

    # ---- live view ---------------------------------------------------
    async def stop_all_live(self):
        for task in list(self.live_sessions.values()):
            task.cancel()
        self.live_sessions.clear()

    async def close(self):
        await self.stop_all_live()
        if self.session and not self.session.closed:
            await self.session.close()


def _safe(fn, default):
    try:
        return fn()
    except Exception:  # noqa: BLE001
        return default


def _ts(iso):
    try:
        d = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.astimezone()
        return d.timestamp()
    except (TypeError, ValueError):
        return 0.0


def _frame_from_video(path):
    import subprocess
    thumb = path.with_suffix(".jpg")
    if not thumb.exists():
        subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", "-ss", "1",
                        "-i", str(path), "-frames:v", "1", "-vf", "scale=480:-2", str(thumb)],
                       capture_output=True, creationflags=_NO_WINDOW)
    return thumb.read_bytes() if thumb.exists() else None


def _hash(s):
    return hashlib.sha1(s.encode()).hexdigest()[:12]


def _slug(s):
    return re.sub(r"[^A-Za-z0-9 _-]+", "", s or "camera").strip() or "camera"
