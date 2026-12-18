"""Weather for the Overview header, from Open-Meteo (free, no account or key)."""

import logging
import time

from aiohttp import ClientSession, ClientTimeout

from . import config

log = logging.getLogger("homehub.weather")

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather codes -> (label, day icon, night icon)
CODES = {
    0: ("Clear", "☀️", "🌙"), 1: ("Mostly clear", "🌤️", "🌙"), 2: ("Partly cloudy", "⛅", "☁️"),
    3: ("Cloudy", "☁️", "☁️"), 45: ("Fog", "🌫️", "🌫️"), 48: ("Freezing fog", "🌫️", "🌫️"),
    51: ("Light drizzle", "🌦️", "🌧️"), 53: ("Drizzle", "🌦️", "🌧️"), 55: ("Heavy drizzle", "🌧️", "🌧️"),
    56: ("Freezing drizzle", "🌧️", "🌧️"), 57: ("Freezing drizzle", "🌧️", "🌧️"),
    61: ("Light rain", "🌦️", "🌧️"), 63: ("Rain", "🌧️", "🌧️"), 65: ("Heavy rain", "🌧️", "🌧️"),
    66: ("Freezing rain", "🌧️", "🌧️"), 67: ("Freezing rain", "🌧️", "🌧️"),
    71: ("Light snow", "🌨️", "🌨️"), 73: ("Snow", "🌨️", "🌨️"), 75: ("Heavy snow", "❄️", "❄️"),
    77: ("Snow grains", "🌨️", "🌨️"), 80: ("Showers", "🌦️", "🌧️"), 81: ("Showers", "🌧️", "🌧️"),
    82: ("Heavy showers", "⛈️", "⛈️"), 85: ("Snow showers", "🌨️", "🌨️"), 86: ("Snow showers", "❄️", "❄️"),
    95: ("Thunderstorms", "⛈️", "⛈️"), 96: ("Storms with hail", "⛈️", "⛈️"), 99: ("Storms with hail", "⛈️", "⛈️"),
}


def describe_code(code, is_day=True):
    label, day, night = CODES.get(int(code or 0), ("—", "🌡️", "🌡️"))
    return label, (day if is_day else night)


class WeatherService:
    def __init__(self, settings):
        self.settings = settings
        self._cache = None
        self._cache_at = 0.0
        self.error = None

    async def _get(self, url, params):
        async with ClientSession(timeout=ClientTimeout(total=12)) as s:
            async with s.get(url, params=params) as r:
                r.raise_for_status()
                return await r.json()

    async def search(self, text):
        text = text.strip()
        params = {"name": text, "count": 6, "language": "en", "format": "json"}
        if text.isdigit() and len(text) == 5:      # US ZIP code
            params["countryCode"] = "US"
        data = await self._get(GEO_URL, params)
        out = []
        for r in data.get("results") or []:
            parts = [r.get("name"), r.get("admin1"), r.get("country_code")]
            out.append({"name": r.get("name"), "label": ", ".join(p for p in parts if p),
                        "lat": r["latitude"], "lon": r["longitude"]})
        return out

    def set_location(self, loc):
        self.settings["weather"] = {"name": loc["name"], "label": loc.get("label", loc["name"]),
                                    "lat": float(loc["lat"]), "lon": float(loc["lon"])}
        config.save_settings(self.settings)
        self._cache = None

    async def current(self, force=False):
        loc = self.settings.get("weather")
        if not loc:
            return {"configured": False}
        if not force and self._cache and time.time() - self._cache_at < 900:
            return self._cache
        try:
            d = await self._get(FORECAST_URL, {
                "latitude": loc["lat"], "longitude": loc["lon"],
                "current": "temperature_2m,apparent_temperature,weather_code,is_day,"
                           "wind_speed_10m,relative_humidity_2m",
                "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                         "precipitation_probability_max,sunrise,sunset",
                "temperature_unit": "fahrenheit", "wind_speed_unit": "mph",
                "timezone": "auto", "forecast_days": 5,
            })
        except Exception as exc:  # noqa: BLE001
            log.warning("Weather fetch failed: %s", exc)
            self.error = "Weather is unavailable right now."
            return self._cache or {"configured": True, "error": self.error, "location": loc["name"]}
        cur, day = d["current"], d["daily"]
        label, icon = describe_code(cur["weather_code"], bool(cur.get("is_day", 1)))
        days = []
        for i, date in enumerate(day["time"]):
            dl, di = describe_code(day["weather_code"][i])
            days.append({"date": date, "label": dl, "icon": di,
                         "hi": round(day["temperature_2m_max"][i]), "lo": round(day["temperature_2m_min"][i]),
                         "rain": day["precipitation_probability_max"][i]})
        self._cache = {
            "configured": True, "location": loc["name"], "label": loc.get("label"),
            "temp": round(cur["temperature_2m"]), "feels": round(cur["apparent_temperature"]),
            "condition": label, "icon": icon, "wind": round(cur["wind_speed_10m"]),
            "humidity": cur.get("relative_humidity_2m"), "days": days,
        }
        self._cache_at = time.time()
        self.error = None
        return self._cache
