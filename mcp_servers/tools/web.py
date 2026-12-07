"""Network-backed tools: weather (Open-Meteo, no key), web search (Tavily), places (Google Places API)."""

import os
from datetime import date, datetime, timedelta

import httpx

# WMO weather codes used by Open-Meteo, in spoken form.
WMO = {
    0: "clear skies", 1: "mostly clear", 2: "partly cloudy", 3: "overcast",
    45: "foggy", 48: "foggy with frost", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    56: "freezing drizzle", 57: "heavy freezing drizzle", 61: "light rain", 63: "rain", 65: "heavy rain",
    66: "freezing rain", 67: "heavy freezing rain", 71: "light snow", 73: "snow", 75: "heavy snow",
    77: "snow grains", 80: "light rain showers", 81: "rain showers", 82: "violent rain showers",
    85: "snow showers", 86: "heavy snow showers", 95: "thunderstorms", 96: "thunderstorms with hail",
    99: "severe thunderstorms with hail",
}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
TIMEOUT = httpx.Timeout(8.0)


def _resolve_day(day: str, today: date) -> date | None:
    d = (day or "today").strip().lower()
    if d in ("", "today", "now"):
        return today
    if d == "tomorrow":
        return today + timedelta(days=1)
    if d in WEEKDAYS:
        ahead = (WEEKDAYS.index(d) - today.weekday()) % 7
        return today + timedelta(days=ahead)
    try:
        return date.fromisoformat(d)
    except ValueError:
        return None


_geocode_cache: dict[str, tuple[float, float, str]] = {}


async def geocode(client: httpx.AsyncClient, location: str) -> tuple[float, float, str] | None:
    key = location.split(",")[0].strip().lower()
    if key in _geocode_cache:  # cities don't move; saves a round trip on repeat questions
        return _geocode_cache[key]
    r = await client.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": key, "count": 1})
    r.raise_for_status()
    results = r.json().get("results") or []
    if not results:
        return None
    top = results[0]
    _geocode_cache[key] = (top["latitude"], top["longitude"], top["name"])
    return _geocode_cache[key]


async def weather(location: str | None, day: str | None) -> str:
    location = (location or os.getenv("DEFAULT_LOCATION", "")).strip()
    if not location or location.startswith("your-"):
        return "I don't know which city to check. Set DEFAULT_LOCATION in .env or say a city."
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        place = await geocode(client, location)
        if not place:
            return f"I couldn't find a place called {location}."
        lat, lon, name = place
        r = await client.get("https://api.open-meteo.com/v1/forecast", params={
            "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 7,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        })
        r.raise_for_status()
        data = r.json()

    days = [date.fromisoformat(d) for d in data["daily"]["time"]]
    target = _resolve_day(day or "today", days[0])
    if target is None:
        return f"I didn't understand the day {day!r}. Say today, tomorrow, a weekday, or a date."
    if target not in days:
        return f"I only have the forecast for the next 7 days, not {target.strftime('%A, %d %B')}."
    i = days.index(target)
    daily = data["daily"]
    hi, lo = round(daily["temperature_2m_max"][i]), round(daily["temperature_2m_min"][i])
    rain = daily["precipitation_probability_max"][i]
    sky = WMO.get(daily["weather_code"][i], "mixed conditions")
    when = "Today" if i == 0 else "Tomorrow" if i == 1 else f"On {target.strftime('%A')}"
    text = f"{when}{'' if i == 0 else f' in {name}'}: {sky}, high of {hi} and low of {lo} degrees Celsius"
    if rain is not None:
        text += f", {rain} percent chance of rain"
    text += "."
    if i == 0:
        cur = data["current"]
        text = (f"Right now in {name} it's {round(cur['temperature_2m'])} degrees, feels like "
                f"{round(cur['apparent_temperature'])}, {WMO.get(cur['weather_code'], 'mixed conditions')}. "
                + text)
    return text


async def web_search(query: str, max_results: int = 8) -> str:   # FINALv19: 8 results (was 3)
    key = os.getenv("TAVILY_API_KEY", "")
    if not key or key.startswith("your-"):
        return "Web search isn't set up: TAVILY_API_KEY is missing in .env."
    async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
        r = await client.post("https://api.tavily.com/search",
                              headers={"Authorization": f"Bearer {key}"},
                              json={"query": query, "max_results": max_results})   # FINALv20 S4: no Tavily answer
    if r.status_code == 401:
        return "Web search failed: the Tavily API key was rejected."
    r.raise_for_status()
    data = r.json()
    parts = []
    for res in data.get("results", [])[:max_results]:
        snippet = (res.get("content") or "").strip().replace("\n", " ")[:300]
        parts.append(f"- {res.get('title', '')}: {snippet} ({res.get('url', '')})")
    return "\n".join(parts) or f"No results for {query!r}."


# Text Search (New). Name + address are the Pro SKU; rating, review count and opening hours
# make the request Enterprise (smaller free monthly allowance), so only these fields are asked for.
PLACES_FIELDS = ("places.displayName,places.formattedAddress,places.rating,places.userRatingCount,"
                 "places.currentOpeningHours")


async def find_places(query: str, near: str | None, max_results: int = 3) -> str:
    key = os.getenv("GOOGLE_MAPS_API_KEY", "")
    if not key or key.startswith("your-"):
        return "Place search isn't set up: GOOGLE_MAPS_API_KEY is missing in .env."
    near = (near or os.getenv("DEFAULT_LOCATION", "")).strip()
    if near.startswith("your-"):
        near = ""
    text = f"{query} in {near}" if near and near.lower() not in query.lower() else query
    async with httpx.AsyncClient(timeout=TIMEOUT) as client:
        r = await client.post("https://places.googleapis.com/v1/places:searchText",
                              headers={"X-Goog-Api-Key": key, "X-Goog-FieldMask": PLACES_FIELDS},
                              json={"textQuery": text, "maxResultCount": max_results})
    if r.status_code in (400, 403):
        msg = r.json().get("error", {}).get("message", "")[:120]
        return f"Place search failed: Google rejected the request ({msg})."
    r.raise_for_status()
    places = r.json().get("places", [])
    if not places:
        return f"I couldn't find any places for {text}."
    parts = []
    for i, p in enumerate(places, 1):
        name = p.get("displayName", {}).get("text", "a place")
        addr = ", ".join(p.get("formattedAddress", "").split(", ")[:2])  # street and area, not the full address
        item = f"{i}. {name}, {addr}"
        if p.get("rating"):
            item += f", rated {p['rating']} from {p.get('userRatingCount', 0)} reviews"
        is_open = p.get("currentOpeningHours", {}).get("openNow")
        if is_open is not None:
            item += ", open now" if is_open else ", closed now"
        parts.append(item)
    return f"Top {len(parts)} for {text}: " + "; ".join(parts) + "."
