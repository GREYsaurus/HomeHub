# HomeHub

A Windows desktop app that controls a whole smart home from one window. It covers TP-Link Kasa/Tapo lights, Blink cameras (live view and clips), Google TVs and a TP-Link Archer router. It also includes a phone web app for when you're away from home.

Everything runs locally on your PC. There's no HomeHub cloud and no account to create.

![Overview](docs/screenshots/overview.png)

| Network | TVs |
|---|---|
| ![Network](docs/screenshots/network.png) | ![TVs](docs/screenshots/tvs.png) |

| Phone (folded) | Phone (unfolded) |
|---|---|
| ![Phone, folded](docs/screenshots/phone-closed-home.png) | ![Phone, unfolded](docs/screenshots/phone-open-home.png) |

*Screenshots are from demo mode, with fake devices.*

## Supported devices

| Device | Status | Library |
|---|---|---|
| Kasa / Tapo bulbs, light strips, plugs, switches | ✅ Local network control | [python-kasa](https://github.com/python-kasa/python-kasa) |
| Blink cameras (cloud clips, Sync Module 2 USB clips, live view) | ✅ Unofficial API | [blinkpy](https://github.com/fronzbot/blinkpy) |
| Google TV / Android TV | ✅ Same protocol as the Google TV phone app | [androidtvremote2](https://github.com/tronikos/androidtvremote2) |
| TP-Link Archer routers (built and tested against the Archer BE550 / BE9300) | ✅ | [tplinkrouterc6u](https://github.com/AlexandrErohin/TP-Link-Archer-C6U) |
| Tapo smart locks (DL100 / DLW10) | ⏳ Placeholder: no open library supports them yet | — |
| Weather | ✅ Free, no key | [Open-Meteo](https://open-meteo.com) |

## What it does

- **Lights**: finds your Kasa (and Tapo-branded) lights, plugs and switches on your home network. Turn them on and off, dim them, and change color or warmth. You can group them by room (hover a card and click ✎), and there are All on / All off buttons.
- **Cameras**: shows a snapshot for each Blink camera, battery, temperature and motion status. You can take a new snapshot, turn motion detection on or off per camera, and arm or disarm the whole system.
- **Live view**: click any camera to watch it live inside the app.
- **Clips**: browse your Blink motion clips by day and camera, play them, and save any clip to `Videos\HomeHub Clips`. This includes clips from Blink's cloud and clips on a Sync Module 2 USB drive (marked **USB**).
- **TVs**: control your Google TVs. Turn them on and off, change the volume, use the remote pad (or your keyboard's arrow keys), open apps (YouTube, Netflix, Disney+ and more) and type into search boxes. The card shows what's playing.
- **Network**: for TP-Link Archer routers. Shows internet status, live traffic and every connected device with its signal. You can turn guest Wi-Fi on or off, block or unblock a device, rename devices and restart the router. Devices that joined in the last 24 hours get a **NEW** tag.
- **Everything off**: one button on the Overview page turns off all lights and TVs.
- **Weather**: current conditions and a 5-day forecast at the top of the Overview page, from Open-Meteo (free, no account needed). Click it to set or change your city or ZIP.
- **Router firmware**: the Network page shows your installed firmware and checks TP-Link's site for a newer version. **Update firmware** opens your router's own update page, where the router downloads and installs the update safely.
- **Locks**: a placeholder for Tapo locks (see "Known limits" below).

## Install (one time)

Requirements: Windows 10 or 11. Setup installs Python 3.12 for you if it's missing.

1. Download this repository (**Code → Download ZIP**) and unzip it somewhere permanent, for example `Documents\HomeHub`. Or `git clone` it.
2. Double-click **Setup.bat**. It installs Python 3.12 if you don't have it, installs HomeHub's parts into a private folder (`.venv`), and puts a **HomeHub** shortcut on your desktop.
3. Open HomeHub from the shortcut.

To look around before connecting anything, run **HomeHub-Demo.bat**. It uses fake lights and cameras.

## First run

- **Lights**: HomeHub scans your network automatically. If some lights don't show up, go to **Settings** and enter your TP-Link/Tapo account email and password, then click **Save and rescan**. Newer Kasa models need this; older ones don't. If a light still won't appear, give it a reserved IP in your router and add that IP in Settings.
- **Blink**: open **Cameras**, sign in with your Blink email and password, then type the code Blink emails or texts you. After that HomeHub stays signed in.

- **TVs**: open **TVs → Add a TV**. Your Google TVs should appear on their own. Click one and type the code the TV shows. Do this once per TV. If a TV doesn't appear, enter its IP address from the TV's Settings → Network & Internet. To turn a TV on from HomeHub, leave the TV's network standby on (Settings → System → Power & Energy, the exact name varies by brand).
- **Router**: go to **Settings → Router** and enter the router address (usually `192.168.0.1`) and the router's local admin password. That's the password for its web page, not your TP-Link ID.

## Phone access

HomeHub includes a phone web app with two layouts: a single column with bottom tabs for regular phone screens, and a side-rail layout for wide screens like unfolded foldables and small tablets. It works on iPhone and Android.

1. **On this PC and your iPhone**, install the free **Tailscale** app (tailscale.com) and sign in to both with the same account. This gives your phone a private, encrypted link to your PC from anywhere, with no router port forwarding and nothing exposed to the internet.
2. In HomeHub, go to **Settings → Phone access**, set a phone password (8+ characters), and click **Turn on phone access**.
3. Scan the QR code with your iPhone camera and sign in.
4. Add it to the home screen. On iPhone: Safari or Chrome → **Share → Add to Home Screen**. On Android: Chrome → **⋮ → Add to Home screen**.

From the phone you can control lights, cameras (snapshots, live view, clips, arming), TVs (full remote and apps), guest Wi-Fi, blocking devices and restarting the router. To keep things safe, passwords, settings and firmware installs can only be changed on the PC.

**Security details:** the phone app runs on port 8420 and needs your phone password. After 5 wrong tries, that device is locked out for 15 minutes. Sign-ins last 30 days. **Sign out all phones** in Settings ends every phone session, and so does changing the phone password. The desktop window's own access key is never available on that port.

**Your PC needs to be on, awake and running HomeHub** for the phone app to work. Consider setting Windows to never sleep while plugged in.

If your phone can't connect, allow Python through Windows Firewall when asked, including for Tailscale's network. Also check that Tailscale shows "Connected" on both devices.

**Don't** forward port 8420 on your router to reach HomeHub from the internet. Use Tailscale instead.

## Where things are stored

| What | Where |
|---|---|
| Settings | `%APPDATA%\HomeHub\settings.json` |
| TP-Link and router passwords | Windows Credential Manager (entry "HomeHub") |
| Google TV pairing certificate | `%APPDATA%\HomeHub\tv_cert.pem`, `tv_key.pem` |
| Blink login token (no password) | `%APPDATA%\HomeHub\blink_tokens.json` |
| Clip cache and log file | `%LOCALAPPDATA%\HomeHub\` |
| Clips you save | `Videos\HomeHub Clips` |

HomeHub only listens on your own PC (127.0.0.1), and every request needs a key that changes on each launch. Other devices and websites can't control your home through it.

## Known limits

- **Tapo locks** (DL100 / DLW10): not supported yet. TP-Link doesn't offer a public API, and the open-source library HomeHub uses can't talk to Tapo locks so far. Keep using the Tapo app for the lock. When support arrives, it can be added to the Locks page.
- **Blink is unofficial.** Blink has no public API, so HomeHub uses the community library *blinkpy*. If a Blink app update breaks something, run `Setup.bat` again later to pick up the library's fix.
- **Live view length**: Blink ends live view after a few minutes, as in its own app. Click **Watch again** to continue. Starting live view wakes a battery camera, which uses some battery.
- **USB clips** load slower than cloud clips. The Sync Module has to upload each one to Blink first, which takes about 10–30 seconds. Blink makes no thumbnails for USB clips, so a clip gets one after you play it once. HomeHub reads the list of USB clips when it refreshes your cameras, so a new USB clip can take a minute or two to show up.

- **Router sign-in**: TP-Link routers allow one admin sign-in at a time. HomeHub signs in for a moment each minute and then signs out. If you're on the router's web page or in the Tether app at that moment, one of you may get signed out. Just sign in again.
- **Blocking a device** uses the router's Access Control block list. If Access Control is off, HomeHub turns it on in block-list mode, which only affects the devices you block. If you've set Access Control to allow-list mode yourself, HomeHub won't change it.

## Troubleshooting

- Run **HomeHub-Debug.bat** to see errors in a console window, or open `%LOCALAPPDATA%\HomeHub\homehub.log`.
- **Window doesn't open**: install Microsoft's free "WebView2 Runtime". It comes with Windows 11 and most Windows 10 PCs. You can also start in your browser with `HomeHub.bat --browser`.
- **TVs not found**: allow Python through Windows Firewall when Windows asks. Discovery and the remote both need it.
- **Lights not found**: make sure the PC is on the same network as the lights (not a guest network), and allow Python through Windows Firewall when Windows asks.

## Project layout

```
homehub/
  __main__.py        start-up: local server + desktop window (pywebview)
  server.py          local API, sign-in and phone access
  kasa_service.py    lights      blink_service.py  cameras and clips
  tv_service.py      Google TVs  router_service.py TP-Link router
  weather_service.py weather     live.py           Blink live view to MJPEG (ffmpeg)
  auth.py            phone passwords and sessions
  demo.py            fake devices for --demo
  web/               desktop UI      web/m/  phone UI
tools/make_icon.py   regenerates the app icon
```

Run `python -m homehub --demo` to try it without any devices, or add `--browser` to open it in a browser tab.

## Disclaimer

HomeHub isn't affiliated with or endorsed by TP-Link, Amazon/Blink, Google or Tailscale. Blink and Tapo/Kasa cloud features rely on unofficial, community-maintained libraries that can stop working when those companies change their services.

## License

[MIT](LICENSE)
