"""Weather (Open-Meteo, faked with httpx.MockTransport) and the HUD endpoint around the AURIX core."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from fastapi.testclient import TestClient

from aurix.tools.base import ToolContext, ToolError
from aurix.world.weather import WeatherService, describe_code, make_weather_tool

RAW = {
    "current": {
        "temperature_2m": 6.4,
        "apparent_temperature": 3.1,
        "weather_code": 61,
        "wind_speed_10m": 18.2,
        "precipitation": 0.3,
    },
    "daily": {
        "time": ["2026-12-12", "2026-12-13", "2026-12-14"],
        "weather_code": [61, 3, 0],
        "temperature_2m_max": [7.0, 8.5, 5.0],
        "temperature_2m_min": [2.0, 3.5, -1.0],
        "precipitation_probability_max": [80, 30, 5],
    },
}


def _client(calls: list[httpx.Request], status: int = 200) -> httpx.AsyncClient:
    def handle(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(status, json=RAW if status == 200 else {"error": True})

    return httpx.AsyncClient(transport=httpx.MockTransport(handle))


def test_parse_cache_and_only_coordinates_are_sent() -> None:
    calls: list[httpx.Request] = []
    svc = WeatherService("Gent", 51.05, 3.72, "Europe/Brussels")

    async def go() -> tuple[Any, Any]:
        async with _client(calls) as c:
            return await svc.current(c), await svc.current(c)

    first, second = asyncio.run(go())
    assert len(calls) == 1  # second call came from the 15-minute cache
    q = dict(calls[0].url.params)
    assert calls[0].url.host == "api.open-meteo.com"
    assert q["latitude"] == "51.05" and q["longitude"] == "3.72" and q["timezone"] == "Europe/Brussels"
    assert first is second
    assert first["place"] == "Gent" and first["temperature"] == 6.4 and first["description"] == "lichte regen"
    assert [d["max"] for d in first["days"]] == [7.0, 8.5, 5.0] and first["days"][2]["icon"] == "☀"
    assert describe_code(None)[0] == "onbekend" and describe_code(999)[1] == "unknown"


def test_errors_keep_stale_data_or_return_none() -> None:
    calls: list[httpx.Request] = []
    svc = WeatherService("Gent", 51.05, 3.72, "Europe/Brussels")

    async def go() -> Any:
        async with _client(calls, status=503) as c:
            return await svc.current(c)

    assert asyncio.run(go()) is None and "503" in (svc.last_error or "")
    assert asyncio.run(WeatherService("x", 0, 0, "UTC", enabled=False).current()) is None


def test_weather_tool() -> None:
    svc = WeatherService("Gent", 51.05, 3.72, "Europe/Brussels")
    tool = make_weather_tool(svc)
    assert tool.name == "weather" and int(tool.level) == 1

    async def go() -> str:
        async with _client([]) as c:
            await svc.current(c)  # fill the cache
        return await tool.handler({}, ToolContext.__new__(ToolContext))

    out = asyncio.run(go())
    assert "Gent" in out and "6.4°C" in out and "chance of rain 80%" in out

    broken = make_weather_tool(WeatherService("x", 0, 0, "UTC", enabled=False))
    try:
        asyncio.run(broken.handler({}, ToolContext.__new__(ToolContext)))
        raise AssertionError("expected ToolError")
    except ToolError as e:
        assert "switched off" in str(e)


class FakeWeather:
    last_error = None

    async def current(self) -> dict[str, Any]:
        return {"place": "Brussel", "temperature": 5.0, "icon": "☁", "description": "bewolkt", "days": []}


def test_hud(client: TestClient) -> None:
    h = client.get("/api/hud").json()
    assert h["weather"] is None and h["weather_error"] == "off"  # weather is off in tests
    assert h["upcoming"] == [] and h["notifications"] == [] and h["memory_items"] == 0
    assert h["budget"]["monthly_eur"] == 10.0 and h["voice"]["phase"] in {"off", "idle"}

    soon = (datetime.now(ZoneInfo("Europe/Brussels")) + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M")
    client.post("/api/jobs", json={"kind": "reminder", "text": "Bellen", "start": soon})
    client.post("/api/jobs", json={"kind": "task", "text": "Nieuws samenvatten", "start": soon, "repeat": "daily"})
    client.post("/api/memory", json={"kind": "fact", "content": "Woont in Brussel"})
    client.app.state.weather = FakeWeather()  # type: ignore[attr-defined]
    h = client.get("/api/hud").json()
    assert {j["title"] for j in h["upcoming"]} == {"Bellen", "Nieuws samenvatten"}
    assert [t["title"] for t in h["tasks"]] == ["Nieuws samenvatten"]
    assert h["weather"]["temperature"] == 5.0 and h["weather_error"] is None
    assert h["memory_items"] == 1 and h["jobs_active"] == 2
    assert client.get("/api/hud", headers={"Authorization": "Bearer wrong"}).status_code == 401


def _point(t: float, code: int) -> dict[str, Any]:
    return {
        "current": {"temperature_2m": t, "weather_code": code, "wind_speed_10m": 10.0},
        "daily": {"temperature_2m_max": [t + 2], "temperature_2m_min": [t - 3], "precipitation_probability_max": [40]},
    }


def test_many_places_in_one_request() -> None:
    calls: list[httpx.Request] = []

    def handle(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        n = len(req.url.params["latitude"].split(","))
        return httpx.Response(200, json=[_point(5.0 + i, 3) for i in range(n)])

    svc = WeatherService("Gent", 51.05, 3.72, "Europe/Brussels")
    places = [{"name": "Gent", "lat": 51.054, "lon": 3.717}, {"name": "Zelzate", "lat": 51.2, "lon": 3.809}]

    async def go() -> tuple[Any, Any]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as c:
            return await svc.places(places, c), await svc.places(places, c)

    first, second = asyncio.run(go())
    assert len(calls) == 1 and calls[0].url.params["longitude"] == "3.717,3.809"
    assert [p["name"] for p in first] == ["Gent", "Zelzate"] and first[1]["temperature"] == 6.0
    assert first[1]["max"] == 8.0 and first[1]["description"] == "bewolkt" and second is first


def test_places_cover_belgium() -> None:
    from aurix.world.places import REGIONS

    assert {r["name"] for r in REGIONS} >= {"Gent", "Antwerpen", "Brussel", "Luik", "Brugge"}
    gent = next(r for r in REGIONS if r["id"] == "gent")
    assert "Zelzate" in {t["name"] for t in gent["towns"]}
    for r in REGIONS:  # every place lies in or right at Belgium
        for p in [r, *r["towns"]]:
            assert 49.4 < p["lat"] < 51.6 and 2.5 < p["lon"] < 6.5, p["name"]


class FakeMapWeather:
    enabled = True
    last_error = None

    async def places(self, places: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"name": p["name"], "lat": p["lat"], "lon": p["lon"], "temperature": 4.0} for p in places]


def test_weather_map_api(client: TestClient) -> None:
    assert client.get("/api/weather/map").json()["error"] == "off"
    client.app.state.weather = FakeMapWeather()  # type: ignore[attr-defined]
    m = client.get("/api/weather/map").json()
    assert m["region"] is None and len(m["places"]) == 8 and m["places"][0]["id"] == "brugge"
    g = client.get("/api/weather/map?region=gent").json()
    assert g["region"]["name"] == "Gent" and g["places"][0]["id"] == "gent"
    assert "Zelzate" in [p["name"] for p in g["places"]]
    assert client.get("/api/weather/map?region=atlantis").status_code == 404


def test_weather_map_europe(client: TestClient) -> None:
    client.app.state.weather = FakeMapWeather()  # type: ignore[attr-defined]
    e = client.get("/api/weather/map?region=europe").json()
    names = [p["name"] for p in e["places"]]
    assert e["region"]["name"] == "Europa" and {"Brussel", "Parijs", "Londen", "Berlijn"} <= set(names)
    assert len(names) <= 50  # one Open-Meteo request
