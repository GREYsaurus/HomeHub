"""Local web server that the desktop window talks to.

It only listens on 127.0.0.1 and every API call must carry a random
per-launch token, so other websites open in your browser can't poke
your lights or cameras through it.
"""

import asyncio
import io
import logging
import os
import secrets
import subprocess
from pathlib import Path

from aiohttp import web

from . import auth as phone_auth
from . import config
from .live import mjpeg_response

log = logging.getLogger("homehub.server")
WEB_DIR = Path(__file__).parent / "web"
MOBILE_DIR = WEB_DIR / "m"
PHONE_PORT_DEFAULT = 8420
# things a phone may not do remotely (change passwords/settings, open windows on the PC)
PHONE_BLOCKED = ("/api/settings", "/api/phone", "/api/clips/open-folder", "/api/router/firmware/open")

LOCKS = [{
    "name": "Tapo DLW10",
    "supported": False,
    "note": "TP-Link hasn't opened Tapo locks to third-party apps, and the open-source "
            "library doesn't support them yet. Use the Tapo app for now. This panel "
            "will light up once support exists.",
}]


def build_app(kasa, blink, settings, demo=False, router=None, tv=None, weather=None):
    token = secrets.token_urlsafe(24)
    pauth = phone_auth.PhoneAuth(settings)
    app = web.Application(middlewares=[_guard(token, pauth)])
    app["token"] = token
    app["pauth"] = pauth
    app["phone_site"] = None
    r = app.router

    # ---------- page ----------
    async def index(_):
        html = (WEB_DIR / "index.html").read_text("utf-8")
        html = html.replace("__TOKEN__", token).replace("__DEMO__", "true" if demo else "false")
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    r.add_get("/", index)
    r.add_static("/static", WEB_DIR)

    # ---------- phone web app ----------
    async def m_index(req):
        html = (MOBILE_DIR / "index.html").read_text("utf-8")
        html = html.replace("__DEMO__", "true" if demo else "false")
        return web.Response(text=html, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def m_session(req):
        return web.json_response({"signed_in": pauth.valid(req.cookies.get(phone_auth.COOKIE))
                                  or _is_desktop(req), "demo": demo})

    async def m_login(req):
        ip = req.remote or "?"
        wait = pauth.locked_for(ip)
        if wait:
            return web.json_response({"error": f"Too many tries. Wait {wait // 60 + 1} minutes."}, status=429)
        body = await req.json()
        await asyncio.sleep(0.4)  # slow down guessing
        sid = await asyncio.to_thread(pauth.login, ip, body.get("password", ""))
        if not sid:
            log.warning("Phone sign-in failed from %s", ip)
            return web.json_response({"error": "Wrong password."}, status=401)
        log.info("Phone signed in from %s", ip)
        resp = web.json_response({"ok": True})
        resp.set_cookie(phone_auth.COOKIE, sid, max_age=phone_auth.SESSION_DAYS * 86400,
                        httponly=True, samesite="Strict", secure=req.secure, path="/")
        return resp

    async def m_logout(req):
        pauth.logout(req.cookies.get(phone_auth.COOKIE))
        resp = web.json_response({"ok": True})
        resp.del_cookie(phone_auth.COOKIE, path="/")
        return resp

    r.add_get("/m", m_index)
    r.add_get("/m/", m_index)
    r.add_get("/m/session", m_session)
    r.add_post("/m/login", m_login)
    r.add_post("/m/logout", m_logout)
    r.add_static("/m/static", MOBILE_DIR)

    # ---------- phone access settings (desktop only) ----------
    async def phone_status(req):
        return web.json_response(_phone_status(req.app, settings))

    async def phone_set(req):
        b = await req.json()
        if b.get("password"):
            if len(b["password"]) < 8:
                return _err("Use at least 8 characters.", 400)
            await asyncio.to_thread(pauth.set_password, b["password"])
        if b.get("sign_out_all"):
            pauth.sign_out_all()
        if "enabled" in b:
            settings["phone_enabled"] = bool(b["enabled"])
            config.save_settings(settings)
            try:
                if settings["phone_enabled"]:
                    await start_phone_site(req.app, settings)
                else:
                    await stop_phone_site(req.app)
            except OSError as exc:
                settings["phone_enabled"] = False
                config.save_settings(settings)
                return _err(f"Couldn't turn on phone access: {exc}", 400)
        return web.json_response(_phone_status(req.app, settings))

    r.add_get("/api/phone", phone_status)
    r.add_post("/api/phone", phone_set)

    # ---------- status / settings ----------
    async def status(_):
        return web.json_response({
            "demo": demo,
            "kasa": {"error": kasa.last_error, "discovering": kasa.discovering,
                     "count": len(kasa.devices)},
            "blink": blink.status(),
            "settings": _public_settings(settings),
            "locks": LOCKS,
            "router": {"configured": router.configured, "error": router.error} if router else None,
        })

    async def save_settings(req):
        body = await req.json()
        for key in ("tplink_username", "kasa_poll_seconds", "blink_refresh_seconds", "clip_days"):
            if key in body:
                settings[key] = body[key]
        if "kasa_hosts" in body:
            hosts = body["kasa_hosts"]
            if isinstance(hosts, str):
                hosts = [h.strip() for h in hosts.replace(",", "\n").splitlines() if h.strip()]
            settings["kasa_hosts"] = hosts
        if body.get("tplink_password"):
            config.set_secret("tplink_password", body["tplink_password"])
        if "router_host" in body:
            settings["router_host"] = body["router_host"].strip()
        if body.get("router_password"):
            config.set_secret("router_password", body["router_password"])
        if body.get("clear_tplink_password"):
            config.set_secret("tplink_password", None)
        if "room" in body and "device_id" in body:
            settings.setdefault("room_names", {})[body["device_id"]] = body["room"].strip()
        config.save_settings(settings)
        if router and (body.get("router_password") or "router_host" in body):
            await router.test_login()
        if any(k in body for k in ("tplink_username", "tplink_password", "kasa_hosts")):
            asyncio.create_task(kasa.discover())
        return web.json_response(_public_settings(settings))

    r.add_get("/api/status", status)
    r.add_post("/api/settings", save_settings)

    # ---------- lights ----------
    async def lights(_):
        return web.json_response({"lights": kasa.list(), "discovering": kasa.discovering,
                                  "error": kasa.last_error})

    async def light_set(req):
        try:
            return web.json_response(await kasa.set_state(req.match_info["id"], await req.json()))
        except KeyError:
            raise web.HTTPNotFound(text="Unknown device")
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't change that light: {exc}")

    async def lights_all(req):
        await kasa.all_off((await req.json()).get("on", False))
        return web.json_response({"lights": kasa.list()})

    async def everything_off(_):
        await kasa.all_off(False)
        if tv:
            await tv.all_off()
        return web.json_response({"ok": True})

    r.add_post("/api/everything-off", everything_off)

    async def discover(_):
        asyncio.create_task(kasa.discover())
        return web.json_response({"ok": True})

    r.add_get("/api/lights", lights)
    r.add_post("/api/lights/all", lights_all)
    r.add_post("/api/lights/discover", discover)
    r.add_post("/api/lights/{id}", light_set)

    # ---------- blink auth ----------
    async def blink_login(req):
        b = await req.json()
        return web.json_response(await blink.login(b.get("username", ""), b.get("password", "")))

    async def blink_2fa(req):
        return web.json_response(await blink.verify_2fa((await req.json()).get("code", "")))

    async def blink_logout(_):
        await blink.logout()
        return web.json_response(blink.status())

    r.add_post("/api/blink/login", blink_login)
    r.add_post("/api/blink/2fa", blink_2fa)
    r.add_post("/api/blink/logout", blink_logout)

    # ---------- cameras ----------
    async def cameras(req):
        if req.query.get("refresh"):
            await blink.refresh(force=True)
        return web.json_response({"cameras": blink.cameras(), "systems": blink.systems(),
                                  "status": blink.status()})

    async def snapshot(req):
        try:
            data = await blink.snapshot_bytes(req.match_info["name"])
        except KeyError:
            raise web.HTTPNotFound()
        if not data:
            raise web.HTTPNotFound()
        return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "no-store"})

    async def snap(req):
        try:
            await blink.snap_new(req.match_info["name"])
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't take a new picture: {exc}")
        return web.json_response({"ok": True})

    async def cam_arm(req):
        try:
            await blink.set_camera_armed(req.match_info["name"], (await req.json()).get("armed"))
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't change motion detection: {exc}")
        return web.json_response({"cameras": blink.cameras()})

    async def sys_arm(req):
        try:
            await blink.set_system_armed(req.match_info["name"], (await req.json()).get("armed"))
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't arm/disarm: {exc}")
        return web.json_response({"systems": blink.systems()})

    async def live(req):
        name = req.match_info["name"]
        try:
            cam = blink.camera(name)
        except KeyError:
            raise web.HTTPNotFound()
        if not _is_desktop(req):
            log.info("Live view of %s requested from phone %s", name, req.remote)
        old = blink.live_sessions.pop(name, None)
        if old:
            old.cancel()
            await asyncio.sleep(0.5)
        blink.live_sessions[name] = asyncio.current_task()

        async def source():
            if demo:
                async for chunk in blink.demo_ts(name):
                    yield chunk
                return
            async with cam.liveview() as stream:
                async for chunk in stream.iter_mpegts():
                    yield chunk
        try:
            fps = max(4, min(15, int(req.query.get("fps", 15))))
            width = max(320, min(1280, int(req.query.get("w", 0) or 0))) if req.query.get("w") else None
            return await mjpeg_response(req, source, fps=fps, width=width)
        finally:
            if blink.live_sessions.get(name) is asyncio.current_task():
                blink.live_sessions.pop(name, None)

    async def live_stop(req):
        task = blink.live_sessions.pop(req.match_info["name"], None)
        if task:
            task.cancel()
        return web.json_response({"ok": True})

    r.add_get("/api/cameras", cameras)
    r.add_get("/api/cameras/{name}/snapshot.jpg", snapshot)
    r.add_post("/api/cameras/{name}/snap", snap)
    r.add_post("/api/cameras/{name}/arm", cam_arm)
    r.add_get("/api/cameras/{name}/live", live)
    r.add_post("/api/cameras/{name}/live/stop", live_stop)
    r.add_post("/api/systems/{name}/arm", sys_arm)

    # ---------- clips ----------
    async def clips(req):
        try:
            items = await blink.clips(force=bool(req.query.get("force")))
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't load clips: {exc}")
        return web.json_response({"clips": items})

    async def clip_video(req):
        try:
            path = await blink.clip_file(req.match_info["id"])
        except KeyError:
            raise web.HTTPNotFound()
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))
        return web.FileResponse(path, headers={"Content-Type": "video/mp4"})

    async def clip_thumb(req):
        try:
            data = await blink.clip_thumbnail(req.match_info["id"])
        except Exception:  # noqa: BLE001
            data = None
        if not data:
            raise web.HTTPNotFound()
        return web.Response(body=data, content_type="image/jpeg",
                            headers={"Cache-Control": "max-age=86400"})

    async def clip_save(req):
        try:
            dest = await blink.save_clip(req.match_info["id"])
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't save clip: {exc}")
        return web.json_response({"path": str(dest)})

    async def open_folder(_):
        folder = config.saved_clips_dir()
        if os.name == "nt":
            os.startfile(folder)  # noqa: S606
        else:
            subprocess.Popen(["xdg-open", str(folder)])
        return web.json_response({"path": str(folder)})

    r.add_get("/api/clips", clips)
    r.add_get("/api/clips/{id}/video", clip_video)
    r.add_get("/api/clips/{id}/thumb", clip_thumb)
    r.add_post("/api/clips/{id}/save", clip_save)
    r.add_post("/api/clips/open-folder", open_folder)

    # ---------- router ----------
    async def router_status(req):
        if req.query.get("refresh") and router.configured:
            await router.refresh()
        return web.json_response(router.status())

    async def router_guest(req):
        try:
            await router.set_guest(bool((await req.json()).get("enable")))
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't change guest Wi-Fi: {exc}")
        return web.json_response(router.status())

    async def router_block(req):
        b = await req.json()
        try:
            await router.set_blocked(b["mac"], bool(b.get("block")), b.get("name", ""))
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))
        return web.json_response(router.status())

    async def router_rename(req):
        b = await req.json()
        router.rename(b["mac"], b.get("name", ""))
        return web.json_response(router.status())

    async def router_reboot(_):
        try:
            await router.reboot()
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't restart the router: {exc}")
        return web.json_response(router.status())

    async def router_fw(req):
        try:
            return web.json_response(await router.firmware(force=bool(req.query.get("force"))))
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't read the router's firmware: {exc}")

    async def router_fw_open(_):
        router.open_update_page()
        return web.json_response({"ok": True})

    # ---------- weather ----------
    async def weather_now(req):
        return web.json_response(await weather.current(force=bool(req.query.get("force"))))

    async def weather_search(req):
        try:
            return web.json_response({"results": await weather.search((await req.json()).get("q", ""))})
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't look up that place: {exc}")

    async def weather_set(req):
        weather.set_location(await req.json())
        return web.json_response(await weather.current(force=True))

    if weather:
        r.add_get("/api/weather", weather_now)
        r.add_post("/api/weather/search", weather_search)
        r.add_post("/api/weather/location", weather_set)

    if router:
        r.add_get("/api/router/firmware", router_fw)
        r.add_post("/api/router/firmware/open", router_fw_open)
        r.add_get("/api/router", router_status)
        r.add_post("/api/router/guest", router_guest)
        r.add_post("/api/router/block", router_block)
        r.add_post("/api/router/rename", router_rename)
        r.add_post("/api/router/reboot", router_reboot)

    # ---------- TVs ----------
    async def tvs(_):
        return web.json_response(tv.list())

    async def tv_pair_start(req):
        try:
            res = await tv.start_pairing((await req.json())["host"])
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))
        return web.json_response(res)

    async def tv_pair_finish(req):
        try:
            res = await tv.finish_pairing((await req.json())["code"])
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc))
        return web.json_response(res)

    async def tv_pair_cancel(_):
        tv.cancel_pairing()
        return web.json_response({"ok": True})

    async def tv_cmd(req):
        tv_id, b = req.match_info["id"], await req.json()
        try:
            if "key" in b:
                await tv.key(tv_id, b["key"])
            elif "app" in b:
                await tv.launch(tv_id, b["app"])
            elif "text" in b:
                await tv.text(tv_id, b["text"])
            elif "rename" in b:
                tv.rename(tv_id, b["rename"])
            elif b.get("remove"):
                tv.remove(tv_id)
        except KeyError:
            raise web.HTTPNotFound()
        except Exception as exc:  # noqa: BLE001
            return _err(str(exc), 409)
        await asyncio.sleep(0.25)
        return web.json_response(tv.list())

    if tv:
        r.add_get("/api/tvs", tvs)
        r.add_post("/api/tvs/pair/start", tv_pair_start)
        r.add_post("/api/tvs/pair/finish", tv_pair_finish)
        r.add_post("/api/tvs/pair/cancel", tv_pair_cancel)
        r.add_post("/api/tvs/{id}", tv_cmd)

    return app


def _is_desktop(request) -> bool:
    """True when the request came in on the desktop listener (127.0.0.1 only)."""
    return request.app.get("desktop_port") == _local_port(request)


def _local_port(request):
    try:
        return request.transport.get_extra_info("sockname")[1]
    except Exception:  # noqa: BLE001
        return None


def _guard(token, pauth):
    @web.middleware
    async def guard(request, handler):
        path = request.path
        if _is_desktop(request):
            if path.startswith("/api/"):
                supplied = request.headers.get("X-HomeHub-Token") or request.query.get("t")
                if not supplied or not secrets.compare_digest(supplied, token):
                    raise web.HTTPForbidden(text="Missing app token")
            return await handler(request)

        # ---- phone listener: never the desktop page or token, cookie sign-in only ----
        if path == "/" or path.startswith("/static"):
            raise web.HTTPFound("/m")
        if path in ("/m", "/m/", "/m/session", "/m/login", "/m/logout") or path.startswith("/m/static/"):
            if request.method == "POST" and request.headers.get("X-HomeHub") != "1":
                raise web.HTTPForbidden(text="Bad request")
            return await handler(request)
        if path.startswith("/api/"):
            if any(path.startswith(p) for p in PHONE_BLOCKED):
                raise web.HTTPForbidden(text="Not available from the phone")
            if not pauth.valid(request.cookies.get(phone_auth.COOKIE)):
                raise web.HTTPUnauthorized(text="Sign in first")
            if request.method != "GET" and request.headers.get("X-HomeHub") != "1":
                raise web.HTTPForbidden(text="Bad request")
            return await handler(request)
        raise web.HTTPNotFound()
    return guard


async def start_phone_site(app, settings):
    await stop_phone_site(app)
    if not app["pauth"].password_set:
        raise OSError("set a phone password first")
    port = int(settings.get("phone_port", PHONE_PORT_DEFAULT))
    site = web.TCPSite(app["runner"], "0.0.0.0", port)
    await site.start()
    app["phone_site"] = site
    log.info("Phone access on port %s", port)


async def stop_phone_site(app):
    site = app.get("phone_site")
    if site:
        await site.stop()
        app["phone_site"] = None


def _phone_status(app, settings):
    port = int(settings.get("phone_port", PHONE_PORT_DEFAULT))
    addrs = phone_auth.local_addresses()
    urls = [f"http://{ip}:{port}/m" for ip in addrs["tailscale"]]
    lan_urls = [f"http://{ip}:{port}/m" for ip in addrs["lan"]]
    best = urls[0] if urls else (lan_urls[0] if lan_urls else None)
    qr = None
    if best:
        try:
            import segno
            buf = io.BytesIO()
            segno.make(best, error="m").save(buf, kind="svg", scale=5, dark="#0f1115", light="#ffffff", border=2)
            qr = buf.getvalue().decode()
        except Exception:  # noqa: BLE001
            qr = None
    return {"enabled": bool(settings.get("phone_enabled")), "running": app.get("phone_site") is not None,
            "password_set": app["pauth"].password_set, "port": port, "tailscale_urls": urls,
            "lan_urls": lan_urls, "magicdns_url": f"http://{addrs['hostname'].lower()}:{port}/m",
            "best_url": best, "qr_svg": qr, "sessions": app["pauth"].session_count()}


def _public_settings(settings):
    s = {k: v for k, v in settings.items()}
    s["tplink_password_set"] = bool(config.get_secret("tplink_password"))
    s["router_password_set"] = bool(config.get_secret("router_password"))
    for k in ("known_devices", "device_names", "tvs", "weather", "phone_password_hash", "phone_sessions"):
        s.pop(k, None)
    return s


def _err(msg, status=502):
    log.warning(msg)
    return web.json_response({"error": msg}, status=status)
