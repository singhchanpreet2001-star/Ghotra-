"""Weather from Open-Meteo (free, no account or key). Only the configured place's coordinates are sent.

Used by the console's HUD around the AURIX core and by the `weather` tool (e.g. for a morning briefing).
Results are cached for 15 minutes. https://open-meteo.com — data CC BY 4.0.
"""

from __future__ import annotations

import time
from typing import Any

import httpx

from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError

URL = "https://api.open-meteo.com/v1/forecast"
CACHE_SECONDS = 15 * 60

# WMO weather codes -> (Dutch, English, icon)
CODES: dict[int, tuple[str, str, str]] = {
    0: ("helder", "clear", "☀"),
    1: ("overwegend helder", "mainly clear", "🌤"),
    2: ("half bewolkt", "partly cloudy", "⛅"),
    3: ("bewolkt", "overcast", "☁"),
    45: ("mist", "fog", "🌫"),
    48: ("rijpmist", "rime fog", "🌫"),
    51: ("lichte motregen", "light drizzle", "🌦"),
    53: ("motregen", "drizzle", "🌦"),
    55: ("dichte motregen", "dense drizzle", "🌧"),
    56: ("ijzel (motregen)", "freezing drizzle", "🌧"),
    57: ("ijzel (motregen)", "freezing drizzle", "🌧"),
    61: ("lichte regen", "light rain", "🌦"),
    63: ("regen", "rain", "🌧"),
    65: ("zware regen", "heavy rain", "🌧"),
    66: ("ijzel", "freezing rain", "🌧"),
    67: ("zware ijzel", "heavy freezing rain", "🌧"),
    71: ("lichte sneeuw", "light snow", "🌨"),
    73: ("sneeuw", "snow", "🌨"),
    75: ("zware sneeuw", "heavy snow", "❄"),
    77: ("sneeuwkorrels", "snow grains", "🌨"),
    80: ("lichte buien", "light showers", "🌦"),
    81: ("buien", "showers", "🌧"),
    82: ("zware buien", "violent showers", "⛈"),
    85: ("sneeuwbuien", "snow showers", "🌨"),
    86: ("zware sneeuwbuien", "heavy snow showers", "❄"),
    95: ("onweer", "thunderstorm", "⛈"),
    96: ("onweer met hagel", "thunderstorm with hail", "⛈"),
    99: ("zwaar onweer met hagel", "severe thunderstorm with hail", "⛈"),
}


def describe_code(code: int | None) -> tuple[str, str, str]:
    return CODES.get(int(code), ("onbekend", "unknown", "·")) if code is not None else ("onbekend", "unknown", "·")


class WeatherService:
    def __init__(self, place: str, latitude: float, longitude: float, timezone: str, enabled: bool = True) -> None:
        self.place, self.latitude, self.longitude, self.timezone = place, latitude, longitude, timezone
        self.enabled = enabled
        self._cache: tuple[float, dict[str, Any]] | None = None
        self._map_cache: dict[tuple[tuple[float, float], ...], tuple[float, list[dict[str, Any]]]] = {}
        self.last_error: str | None = None

    async def current(self, client: httpx.AsyncClient | None = None) -> dict[str, Any] | None:
        """Now and the next 3 days, or None (disabled, or the service could not be reached)."""
        if not self.enabled:
            return None
        if self._cache and time.monotonic() - self._cache[0] < CACHE_SECONDS:
            return self._cache[1]
        params = {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": self.timezone,
            "forecast_days": 3,
        }
        try:
            if client is None:
                async with httpx.AsyncClient(timeout=10) as c:
                    r = await c.get(URL, params=params)
            else:
                r = await client.get(URL, params=params)
            r.raise_for_status()
            data = parse(r.json(), self.place)
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            self.last_error = f"{type(e).__name__}: {e}"
            return self._cache[1] if self._cache else None  # stale is better than nothing
        self.last_error = None
        self._cache = (time.monotonic(), data)
        return data

    async def places(
        self, places: list[dict[str, Any]], client: httpx.AsyncClient | None = None
    ) -> list[dict[str, Any]]:
        """Weather now (and today's min/max) for several places in one request, for the weather map.

        Returns one entry per place, in order; a place without data has temperature None."""
        if not self.enabled or not places:
            return []
        key = tuple((p["lat"], p["lon"]) for p in places)
        hit = self._map_cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
        params = {
            "latitude": ",".join(str(p["lat"]) for p in places),
            "longitude": ",".join(str(p["lon"]) for p in places),
            "current": "temperature_2m,weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": self.timezone,
            "forecast_days": 1,
        }
        try:
            if client is None:
                async with httpx.AsyncClient(timeout=10) as c:
                    r = await c.get(URL, params=params)
            else:
                r = await client.get(URL, params=params)
            r.raise_for_status()
            raw = r.json()
            rows = raw if isinstance(raw, list) else [raw]
            data = [parse_point(row, p) for row, p in zip(rows, places, strict=True)]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
            self.last_error = f"{type(e).__name__}: {e}"
            return hit[1] if hit else []
        if len(self._map_cache) > 32:
            self._map_cache.clear()
        self._map_cache[key] = (time.monotonic(), data)
        return data


def parse_point(raw: dict[str, Any], place: dict[str, Any]) -> dict[str, Any]:
    cur = raw.get("current") or {}
    daily = raw.get("daily") or {}
    nl, _en, icon = describe_code(cur.get("weather_code"))

    def first(name: str) -> Any:
        v = daily.get(name) or [None]
        return v[0]

    return {
        "name": place["name"],
        "lat": place["lat"],
        "lon": place["lon"],
        "temperature": cur.get("temperature_2m"),
        "wind_kmh": cur.get("wind_speed_10m"),
        "description": nl,
        "icon": icon,
        "min": first("temperature_2m_min"),
        "max": first("temperature_2m_max"),
        "rain_chance": first("precipitation_probability_max"),
    }


def parse(raw: dict[str, Any], place: str) -> dict[str, Any]:
    cur = raw["current"]
    nl, en, icon = describe_code(cur.get("weather_code"))
    daily = raw.get("daily") or {}
    days = []
    for i, day in enumerate(daily.get("time") or []):
        dnl, den, dicon = describe_code((daily.get("weather_code") or [None] * 3)[i])
        days.append(
            {
                "date": day,
                "min": (daily.get("temperature_2m_min") or [None] * 3)[i],
                "max": (daily.get("temperature_2m_max") or [None] * 3)[i],
                "rain_chance": (daily.get("precipitation_probability_max") or [None] * 3)[i],
                "description": dnl,
                "description_en": den,
                "icon": dicon,
            }
        )
    return {
        "place": place,
        "temperature": cur.get("temperature_2m"),
        "feels_like": cur.get("apparent_temperature"),
        "wind_kmh": cur.get("wind_speed_10m"),
        "precipitation_mm": cur.get("precipitation"),
        "description": nl,
        "description_en": en,
        "icon": icon,
        "days": days,
        "source": "Open-Meteo",
    }


def make_weather_tool(service: WeatherService) -> Tool:
    async def handler(args: dict[str, Any], ctx: ToolContext) -> str:
        w = await service.current()
        if w is None:
            raise ToolError(f"weather is unavailable ({service.last_error or 'switched off in settings'})")
        lines = [
            f"Weather in {w['place']} now: {w['temperature']}°C (feels like {w['feels_like']}°C), "
            f"{w['description_en']}, wind {w['wind_kmh']} km/h. Source: Open-Meteo."
        ]
        for d in w["days"]:
            lines.append(
                f"- {d['date']}: {d['min']}–{d['max']}°C, {d['description_en']}, chance of rain {d['rain_chance']}%"
            )
        return "\n".join(lines)

    return Tool(
        "weather",
        f"Current weather and a 3-day forecast for the owner's place ({service.place}), from Open-Meteo.",
        {"type": "object", "properties": {}, "additionalProperties": False},
        PermissionLevel.AUTONOMOUS,
        handler,
        "world",
    )
