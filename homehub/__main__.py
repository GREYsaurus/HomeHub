"""HomeHub entry point: starts the local server, then opens the app window.

    python -m homehub            normal start (desktop window)
    python -m homehub --demo     try it with fake devices
    python -m homehub --browser  open in your web browser instead of a window
"""

import argparse
import asyncio
import logging
import socket
import threading
import webbrowser

from aiohttp import web

from . import config


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main():
    parser = argparse.ArgumentParser(prog="homehub")
    parser.add_argument("--demo", action="store_true", help="use fake devices")
    parser.add_argument("--browser", action="store_true", help="open in a browser tab")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--no-window", action="store_true", help="server only (for testing)")
    args = parser.parse_args()

    log_file = config.cache_dir() / "homehub.log"
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(log_file, encoding="utf-8"), logging.StreamHandler()],
    )
    logging.getLogger("blinkpy").setLevel(logging.WARNING)
    logging.getLogger("kasa").setLevel(logging.WARNING)
    logging.getLogger("androidtvremote2").setLevel(logging.WARNING)
    logging.getLogger("tplinkrouterc6u").setLevel(logging.WARNING)

    settings = config.load_settings()
    if args.demo:
        from .demo import DemoBlink, DemoKasa, DemoRouter, DemoTV
        kasa, blink = DemoKasa(settings), DemoBlink(settings)
        router, tv = DemoRouter(settings), DemoTV(settings)
    else:
        from .blink_service import BlinkService
        from .kasa_service import KasaService
        from .router_service import RouterService
        from .tv_service import TVService
        kasa = KasaService(settings, lambda: config.get_secret("tplink_password"))
        blink = BlinkService(settings)
        router, tv = RouterService(settings), TVService(settings)

    if args.demo:
        from .demo import DemoWeather
        weather = DemoWeather(settings)
    else:
        from .weather_service import WeatherService
        weather = WeatherService(settings)

    from .server import build_app
    app = build_app(kasa, blink, settings, demo=args.demo, router=router, tv=tv, weather=weather)
    port = args.port or _free_port()
    url = f"http://127.0.0.1:{port}/"

    loop = asyncio.new_event_loop()
    ready = threading.Event()
    runner_box = {}

    async def start():
        runner = web.AppRunner(app, access_log=None)
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", port).start()
        app["runner"], app["desktop_port"] = runner, port
        runner_box["runner"] = runner
        if settings.get("phone_enabled"):
            from .server import start_phone_site
            try:
                await start_phone_site(app, settings)
            except OSError as exc:
                logging.warning("Phone access not started: %s", exc)
        runner_box["tasks"] = [asyncio.create_task(kasa.poll_forever()),
                               asyncio.create_task(blink.refresh_forever()),
                               asyncio.create_task(router.poll_forever()),
                               asyncio.create_task(tv.poll_forever())]
        ready.set()

    async def stop():
        for t in runner_box.get("tasks", []):
            t.cancel()
        await blink.close()
        await kasa.close()
        await tv.close()
        await runner_box["runner"].cleanup()

    def run_loop():
        asyncio.set_event_loop(loop)
        loop.run_until_complete(start())
        loop.run_forever()

    thread = threading.Thread(target=run_loop, daemon=True)
    thread.start()
    ready.wait(15)
    logging.info("HomeHub running at %s (log: %s)", url, log_file)

    try:
        if args.no_window:
            thread.join()
        elif args.browser:
            webbrowser.open(url)
            thread.join()
        else:
            try:
                import webview
            except ImportError:
                logging.warning("pywebview not installed, opening in browser instead")
                webbrowser.open(url)
                thread.join()
            else:
                from . import win_icon
                win_icon.set_app_id()
                window = webview.create_window("HomeHub", url, width=1400, height=900,
                                               min_size=(900, 600), background_color="#0f1115")

                def on_shown():
                    hwnd = 0
                    try:
                        hwnd = int(window.native.Handle.ToInt64())
                    except Exception:  # noqa: BLE001
                        hwnd = win_icon.find_window("HomeHub")
                    win_icon.apply_to_window(hwnd)

                window.events.shown += on_shown
                webview.start(icon=str(win_icon.ICON_PATH))
    except KeyboardInterrupt:
        pass
    finally:
        fut = asyncio.run_coroutine_threadsafe(stop(), loop)
        try:
            fut.result(10)
        except Exception:  # noqa: BLE001
            pass
        loop.call_soon_threadsafe(loop.stop)


if __name__ == "__main__":
    main()
