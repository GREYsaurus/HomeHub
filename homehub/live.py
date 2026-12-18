"""Turn a Blink MPEG-TS live stream into MJPEG the app window can show.

Blink's live view arrives as MPEG-TS over its own protocol. We pipe it
through a bundled ffmpeg (from the imageio-ffmpeg package, so nothing
extra to install) and send frames to the window as
multipart/x-mixed-replace, which an <img> tag plays natively.
"""

import asyncio
import logging
import os
import subprocess

from aiohttp import web

log = logging.getLogger("homehub.live")

BOUNDARY = "homehubframe"
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0  # hide ffmpeg's console on Windows


def ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:  # noqa: BLE001
        return "ffmpeg"


async def mjpeg_response(request, ts_source, fps=15, max_seconds=600, width=None):
    """Stream `ts_source` (an async iterator factory yielding MPEG-TS bytes)."""
    resp = web.StreamResponse(headers={
        "Content-Type": f"multipart/x-mixed-replace; boundary={BOUNDARY}",
        "Cache-Control": "no-cache, no-store",
        "Pragma": "no-cache",
    })
    await resp.prepare(request)

    proc = await asyncio.create_subprocess_exec(
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
        "-probesize", "500000", "-analyzeduration", "1000000",
        "-f", "mpegts", "-i", "pipe:0",
        "-an", "-vf", f"fps={fps}" + (f",scale={width}:-2" if width else ""), "-q:v", "5" if not width else "7",
        "-f", "image2pipe", "-c:v", "mjpeg", "pipe:1",
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=_NO_WINDOW,
    )

    async def feed():
        try:
            async for chunk in ts_source():
                proc.stdin.write(chunk)
                await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("Live source failed")
        finally:
            try:
                proc.stdin.close()
            except Exception:  # noqa: BLE001
                pass

    feeder = asyncio.create_task(feed())
    frames = 0
    try:
        buf = bytearray()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max_seconds
        while loop.time() < deadline:
            data = await proc.stdout.read(65536)
            if not data:
                break
            buf.extend(data)
            while True:
                start = buf.find(b"\xff\xd8")
                if start < 0:
                    buf.clear()
                    break
                end = buf.find(b"\xff\xd9", start + 2)
                if end < 0:
                    if start:
                        del buf[:start]
                    break
                jpg = bytes(buf[start:end + 2])
                del buf[:end + 2]
                await resp.write(
                    f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpg)}\r\n\r\n".encode() + jpg + b"\r\n"
                )
                frames += 1
    except (ConnectionResetError, asyncio.CancelledError):
        pass
    finally:
        feeder.cancel()
        await asyncio.gather(feeder, return_exceptions=True)
        if proc.returncode is None:
            proc.kill()
        try:
            err = (await asyncio.wait_for(proc.stderr.read(), 2)).decode(errors="ignore").strip()
            if err and frames == 0:
                log.warning("ffmpeg: %s", err[-500:])
        except Exception:  # noqa: BLE001
            pass
        await asyncio.gather(proc.wait(), return_exceptions=True)
    log.info("Live view ended after %d frames", frames)
    return resp
