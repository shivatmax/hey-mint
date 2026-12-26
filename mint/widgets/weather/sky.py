# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""Open-Meteo's weather (open-meteo.com, free, no account, CC BY 4.0). It is told the city's name and place, nothing else."""

import datetime as dt
import json
import threading
import time
import urllib.parse
import urllib.request

FRESH = 20 * 60.0                                       # s a reading is good for
AGAIN = 60.0                                            # s after a try that failed
_kept: dict = {}                                        # (city, unit) -> (when, reading)
_places: dict = {}
_lock = threading.Lock()

# WMO weather codes -> (symbol by day, by night, words)
CODES = ((0, "sun.max.fill", "moon.stars.fill", "Clear"), (2, "cloud.sun.fill", "cloud.moon.fill", "Some clouds"),
         (3, "cloud.fill", "cloud.fill", "Cloudy"), (48, "cloud.fog.fill", "cloud.fog.fill", "Fog"),
         (57, "cloud.drizzle.fill", "cloud.drizzle.fill", "Drizzle"), (67, "cloud.rain.fill", "cloud.rain.fill", "Rain"),
         (77, "cloud.snow.fill", "cloud.snow.fill", "Snow"), (82, "cloud.heavyrain.fill", "cloud.heavyrain.fill", "Showers"),
         (86, "cloud.snow.fill", "cloud.snow.fill", "Snow showers"), (99, "cloud.bolt.rain.fill", "cloud.bolt.rain.fill", "Thunder"))


def picture(code: int, day: bool) -> tuple[str, str]:
    for most, light, dark, words in CODES:
        if code <= most:
            return (light if day else dark), words
    return "cloud.fill", "Cloudy"


def _ask(host: str, path: str, **query):
    request = urllib.request.Request(f"https://{host}{path}?{urllib.parse.urlencode(query)}", headers={"User-Agent": "HeyMint"})
    with urllib.request.urlopen(request, timeout=10) as answer:         # nosec: https to a fixed host
        return json.loads(answer.read(400_000))


def _fahrenheit() -> bool:
    from Foundation import NSMeasurementFormatter, NSUnitTemperature, NSMeasurement
    try:
        warm = NSMeasurement.alloc().initWithDoubleValue_unit_(20.0, NSUnitTemperature.celsius())
        return "F" in str(NSMeasurementFormatter.alloc().init().stringFromMeasurement_(warm))
    except Exception:
        return False


SHORT = {"uk": "gb", "usa": "us", "uae": "ae", "england": "gb", "scotland": "gb", "wales": "gb", "america": "us"}


STATES = {short: name for short, _, name in (pair.partition(" ") for pair in (
    "al alabama|ak alaska|az arizona|ar arkansas|ca california|co colorado|ct connecticut|de delaware|fl florida|ga georgia|hi hawaii|"
    "id idaho|il illinois|in indiana|ia iowa|ks kansas|ky kentucky|la louisiana|me maine|md maryland|ma massachusetts|mi michigan|"
    "mn minnesota|ms mississippi|mo missouri|mt montana|ne nebraska|nv nevada|nh new hampshire|nj new jersey|nm new mexico|ny new york|"
    "nc north carolina|nd north dakota|oh ohio|ok oklahoma|or oregon|pa pennsylvania|ri rhode island|sc south carolina|sd south dakota|"
    "tn tennessee|tx texas|ut utah|vt vermont|va virginia|wa washington|wv west virginia|wi wisconsin|wy wyoming").split("|"))}


def _search(name: str, count: int) -> list:
    return _ask("geocoding-api.open-meteo.com", "/v1/search", name=name, count=count, format="json").get("results") or []


def _best(found: list, where: str) -> list:
    """The places in the country or region that was typed after the comma, the likeliest first. "CA" is California and Canada: the
    state, unless its town is tiny next to the other one ("London, CA" is the big one in Canada)."""
    asked = " ".join(where.lower().replace(".", "").split())

    def people(place) -> int:
        return int(place.get("population") or 0)
    state = [f for f in found if f.get("country_code") == "US" and str(f.get("admin1") or "").lower() == STATES.get(asked)]
    others = [f for f in found if {asked, SHORT.get(asked)} & {str(f.get(k) or "").lower() for k in ("country_code", "country", "admin1", "admin2")}]
    if state and others and people(state[0]) * 20 < people(others[0]):
        return others
    return state or others


def _place(city: str):
    """(name, latitude, longitude), or None when there is no such city."""
    key = " ".join(city.lower().split())
    if key not in _places:
        found = _search(city.strip(), 1)
        name, comma, rest = city.partition(",")
        if not found and comma and name.strip():                    # "London, UK": the search knows it only as "London"
            found = _best(_search(name.strip(), 20), rest)
            found = [{**f, "name": f"{f['name']}, {f.get('admin1') or f.get('country') or ''}".strip(", ")} for f in found[:1]]     # (so it says which)
        _places[key] = (str(found[0]["name"]), float(found[0]["latitude"]), float(found[0]["longitude"])) if found else None
    return _places[key]


def look(city: str, unit: str = "") -> dict:
    """The newest reading, asked for only when the last is old. {"city", "problem"} when there is none."""
    key = (" ".join(city.lower().split()), unit)
    with _lock:
        at, kept = _kept.get(key, (-1e9, None))
        age = time.monotonic() - at
        if kept is not None and age < (AGAIN if kept.get("problem") else FRESH):
            return kept
        try:
            fresh = _look(city, unit)
        except Exception:
            if kept is not None and not kept.get("problem") and age < 3 * 3600:
                return kept                             # no internet for a moment: what it was
            fresh = {"city": city.strip(), "problem": "No answer from the weather service. Trying again soon."}
        _kept.clear() if len(_kept) > 20 else None
        _kept[key] = (time.monotonic(), fresh)
        return fresh


def _look(city: str, unit: str) -> dict:
    place = _place(city)
    if place is None:
        return {"city": city.strip(), "problem": f"Couldn’t find “{city.strip()[:30]}”. Try only the city’s name."}
    name, lat, lon = place
    hot = unit == "f" or not unit and _fahrenheit()
    data = _ask("api.open-meteo.com", "/v1/forecast", latitude=lat, longitude=lon, current="temperature_2m,weather_code,is_day",
                daily="weather_code,temperature_2m_max,temperature_2m_min", timezone="auto", forecast_days=5,
                temperature_unit="fahrenheit" if hot else "celsius")
    now, daily = data["current"], data["daily"]
    days = [(f"{dt.date.fromisoformat(day):%a}", int(code), round(high), round(low)) for day, code, high, low in zip(
        daily["time"], daily["weather_code"], daily["temperature_2m_max"], daily["temperature_2m_min"])]
    return {"city": name, "now": round(now["temperature_2m"]), "code": int(now["weather_code"]), "day": bool(now["is_day"]),
            "high": days[0][2], "low": days[0][3], "days": days[1:]}
