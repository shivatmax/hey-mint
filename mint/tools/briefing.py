# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 shivatmax and the Hey Mint contributors. See LICENSE, NOTICE and TRADEMARKS.md.
"""The daily briefing: "brief me", "what's my day like?", "good morning".

One spoken summary of the day, from what is on this Mac and a little from the web:

* today's calendar and the reminders due today (EventKit),
* the newest mail in Mail.app's inbox (which unread, from whom),
* unfinished tasks and today's meeting notes (tasks.py, meetings.py),
* the weather where the Mac is (wttr.in, no key) and a few headlines (Google News RSS,
  no key) - both skipped quietly when offline.

Everything is gathered in parallel (a few seconds), then Gemini Flash Lite writes it as
something to be SAID: about a minute, the important things first. As an automation
("every weekday at 8:30, brief me") it runs by itself.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from xml.etree import ElementTree

log = logging.getLogger("mint.tools.briefing")

UA = {"User-Agent": "Mozilla/5.0 (Macintosh) Mint"}


def _calendar() -> str:
    from mint.tools import everyday as skills
    return skills.calendar_events(1)


def _reminders() -> str:
    """Incomplete reminders due by the end of today (and overdue ones)."""
    import threading
    import EventKit
    from Foundation import NSDate
    from mint.tools import everyday as skills
    store, problem = skills._event_store(EventKit.EKEntityTypeReminder)
    if problem:
        return ""
    end = dt.datetime.combine(dt.date.today(), dt.time.max)
    predicate = store.predicateForIncompleteRemindersWithDueDateStarting_ending_calendars_(
        None, NSDate.dateWithTimeIntervalSince1970_(end.timestamp()), None)
    found: list = []
    done = threading.Event()

    def got(items):
        found.extend(items or [])
        done.set()
    store.fetchRemindersMatchingPredicate_completion_(predicate, got)
    done.wait(8)
    return "; ".join(str(r.title()) for r in found[:12])


def _mail() -> str:
    from mint.app import email_remote
    from mint.tools import everyday as skills
    if not email_remote.mail_running():
        return ""                     # a briefing never opens Mail (Dec 2026): read only when it is open already
    out = skills.list_emails(10)
    return "" if out.startswith("Could not") else out


def _tasks() -> str:
    from mint.app import tasks
    return "; ".join(tasks.brief(t) for t in tasks.open_tasks()[:3])


def _meetings() -> str:
    try:
        from mint.tools import meeting_context            # today's calendar meetings: recorded or not, open action items
        lines = meeting_context.today()
        if lines:
            return "; ".join(lines)
    except Exception:
        pass
    try:
        from mint.tools import meetings
        today = dt.date.today().strftime("%Y-%m-%d")
        rows = [m for m in meetings.list_meetings()[:10] if str(m.get("started", "")).startswith(today)]
        return "; ".join(str(m.get("title")) for m in rows)
    except Exception:
        return ""


def _weather() -> str:
    data = json.loads(urllib.request.urlopen(urllib.request.Request("https://wttr.in/?format=j1", headers=UA),
                                             timeout=6).read())
    now = data["current_condition"][0]
    today = data["weather"][0]
    place = data.get("nearest_area", [{}])[0].get("areaName", [{}])[0].get("value", "")
    rain = max(int(h.get("chanceofrain", 0)) for h in today.get("hourly", [{"chanceofrain": 0}]))
    return (f"{place}: now {now['temp_C']}°C, {now['weatherDesc'][0]['value'].strip()}; "
            f"today {today['mintempC']}-{today['maxtempC']}°C, rain chance up to {rain}%")


WEATHER_TIMEOUT = 5.0


def _wttr(place: str) -> dict:
    import urllib.parse
    url = f"https://wttr.in/{urllib.parse.quote(place)}?format=j1"
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=WEATHER_TIMEOUT).read())


def _day_index(when: str, days: list) -> int | None:
    """Which of wttr's days (today, tomorrow, the day after) the user means; None when it is none of them."""
    when = " ".join(when.split())
    if when in ("", "now", "today", "tonight", "this evening", "this morning", "this afternoon", "currently"):
        return 0
    if when in ("tomorrow", "tmrw"):
        return 1
    if when in ("day after tomorrow", "the day after tomorrow", "day after"):
        return 2
    for i, day in enumerate(days):
        try:
            if dt.date.fromisoformat(str(day.get("date"))).strftime("%A").lower() == when.removeprefix("on "):
                return i
        except ValueError:
            continue
    return None


def weather(place: str = "", when: str = "now") -> str:
    """A short plain weather answer from wttr.in (no key): the temperature now, a day's high and low (today,
    tomorrow or the day after), the sky and the chance of rain. One request with a small timeout; on any failure a
    one-line answer that says so (the model then tells the user, or tries web_search) - never a long wait."""
    place = " ".join(str(place or "").split())[:80]
    when = str(when or "now").strip().lower()
    try:
        data = _wttr(place)
        now = data["current_condition"][0]
        days = data["weather"]
        day = _day_index(when, days)
        if day is None or day >= len(days):
            return (f"FAILED: the weather service only gives today, tomorrow and the day after, not '{when}'. "
                    "Say so in one sentence, or try web_search once.")
        target = days[day]
        area = data.get("nearest_area", [{}])[0].get("areaName", [{}])[0].get("value", "")
        where = place or area or "your area"
        hours = target.get("hourly") or [{}]
        rain = max(int(h.get("chanceofrain") or 0) for h in hours)
        high, low = target["maxtempC"], target["mintempC"]
        if day:
            sky = (hours[len(hours) // 2].get("weatherDesc") or now["weatherDesc"])[0]["value"].strip().lower()
            label = "Tomorrow" if day == 1 and when in ("tomorrow", "tmrw") else \
                dt.date.fromisoformat(str(target["date"])).strftime("%A") if target.get("date") else "That day"
            return f"{label} in {where}: {low} to {high}°C, {sky}, rain chance up to {rain}%."
        sky = now["weatherDesc"][0]["value"].strip().lower()
        return (f"{where} now: {now['temp_C']}°C (feels like {now.get('FeelsLikeC', now['temp_C'])}°C), "
                f"{sky}. Today: high {high}°C, low {low}°C, rain chance up to {rain}%.")
    except Exception as error:
        log.info("weather %r: %s", place, str(error)[:120])
        return (f"FAILED: the weather service did not answer for {place or 'this place'}. Say so in one sentence, "
                "or try web_search once.")


def _news(topic: str = "") -> str:
    import urllib.parse
    region = "hl=en-IN&gl=IN&ceid=IN:en"
    url = (f"https://news.google.com/rss/search?q={urllib.parse.quote(topic)}&{region}" if topic
           else f"https://news.google.com/rss?{region}")
    root = ElementTree.fromstring(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=6).read())
    titles = [re.sub(r"\s+-\s+[^-]+$", "", item.findtext("title") or "") for item in root.iter("item")]
    return "; ".join(t for t in titles[:6] if t)


def gather(news_topic: str = "") -> dict:
    jobs = {"calendar": _calendar, "reminders": _reminders, "mail": _mail, "tasks": _tasks,
            "meetings": _meetings, "weather": _weather, "news": lambda: _news(news_topic)}
    out: dict = {}
    with ThreadPoolExecutor(len(jobs)) as pool:
        futures = {name: pool.submit(fn) for name, fn in jobs.items()}
        for name, future in futures.items():
            try:
                out[name] = future.result(timeout=25) or ""
            except Exception as error:
                log.info("briefing %s: %s", name, str(error)[:120])
                out[name] = ""
    return out


_WEATHER_SYMBOLS = (("thunder", "cloud.bolt.rain.fill"), ("snow", "snowflake"), ("sleet", "cloud.sleet.fill"),
                    ("rain", "cloud.rain.fill"), ("drizzle", "cloud.drizzle.fill"), ("shower", "cloud.rain.fill"),
                    ("fog", "cloud.fog.fill"), ("mist", "cloud.fog.fill"), ("haze", "sun.haze.fill"),
                    ("smoke", "smoke.fill"), ("partly", "cloud.sun.fill"), ("overcast", "cloud.fill"),
                    ("cloud", "cloud.fill"), ("sun", "sun.max.fill"), ("clear", "sun.max.fill"))


def card(parts: dict) -> dict:
    """The day as data for the island's schedule card: calendar rows, reminders, weather, headlines."""
    from mint.tools import everyday as skills
    now = dt.datetime.now()
    data: dict = {"day": f"{now:%A}", "date": f"{now:%-d %B}", "events": [], "reminders": [], "news": [],
                  "weather": None}
    try:
        data["events"] = skills.calendar_rows()
    except Exception as error:
        log.info("card calendar: %s", error)
    data["reminders"] = [r.strip() for r in (parts.get("reminders") or "").split(";") if r.strip()][:4]
    data["news"] = [n.strip() for n in (parts.get("news") or "").split(";") if n.strip()][:3]
    weather = parts.get("weather") or ""
    found = re.search(r"now (-?\d+)°C,\s*([^;]+)", weather)
    if found:
        desc = found.group(2).strip()
        symbol = next((s for word, s in _WEATHER_SYMBOLS if word in desc.lower()), "thermometer.medium")
        high = re.search(r"today (-?\d+)-(-?\d+)°C", weather)
        data["weather"] = {"temp": int(found.group(1)), "desc": desc, "symbol": symbol,
                           "range": f"{high.group(1)}–{high.group(2)}°" if high else ""}
    return data


def brief(focus: str = "", news_topic: str = "") -> str:
    from mint.core import llm
    from mint.core import prefs
    parts = gather(news_topic)
    try:
        from mint.ui.island import island
        island.show_schedule(card(parts))
    except Exception as error:
        log.info("schedule card: %s", error)
    now = dt.datetime.now()
    name = prefs.get("user_name") or ""
    facts = "\n".join(f"{k.upper()}: {v}" for k, v in parts.items() if v)
    if not facts:
        return "FAILED: could not read the calendar, mail or the web just now."
    prompt = (f"It is {now:%A %d %B, %-I:%M %p}. Write a spoken briefing for {name or 'the user'} from the facts below"
              + (f", focusing on: {focus}" if focus else "") + ". About 45-70 seconds when read aloud. Order: "
              "a one-line greeting with the weather; what is on the calendar (times in 12-hour form, next thing "
              "first); reminders due; which emails look like they need them (unread ones from people, not "
              "newsletters); unfinished tasks; two or three headlines. Skip any section with nothing in it - "
              "never say 'no data'. Plain sentences, no lists, no Markdown.\n\n" + facts)
    try:
        text = llm.think(prompt, kind="briefing")
    except Exception as error:
        return f"FAILED: could not write the briefing: {error}"
    return ("Say this briefing to the user, as it is:\n" + text.strip()
            + "\n\n(Sources read: " + ", ".join(k for k, v in parts.items() if v) + ".)")


PROMPT = """Briefing: "brief me", "what's my day like?", "good morning, what's up today?" -> briefing (one call \
reads the calendar, reminders, mail, tasks, weather and headlines; then say what it returns). For every \
morning, make an automation whose `do` is "give me my daily briefing".
Weather or temperature ("how hot is it in Lisbon?", "will it rain tomorrow?") -> weather(place, when) straight away, \
no find_tools or web_search; say its answer in one sentence."""


def declarations():
    from google.genai import types
    S = types.Type.STRING
    return [types.FunctionDeclaration(
        name="briefing",
        description=("The user's day in one spoken summary: today's calendar, reminders due, the newest mail "
                     "(what needs them), unfinished tasks, today's meetings, the weather and a few headlines."),
        parameters=types.Schema(type=types.Type.OBJECT, properties={
            "focus": types.Schema(type=S, description="optional: what to focus on, e.g. 'just work'"),
            "news_topic": types.Schema(type=S, description="optional: headlines about this, e.g. 'AI'")})),
        types.FunctionDeclaration(
            name="weather",
            description=("The weather, one quick call: temperature now, today's high and low, the sky and the chance "
                         "of rain. Use it for any weather or temperature question - no search needed."),
            parameters=types.Schema(type=types.Type.OBJECT, properties={
                "place": types.Schema(type=S, description="city or town, e.g. 'Lisbon'; empty = where the user is"),
                "when": types.Schema(type=S, description="'now' (default, also today), 'tomorrow', 'day after tomorrow' "
                                                         "or a weekday within three days")}))]


HANDLERS = {"briefing": lambda a: brief(str(a.get("focus") or ""), str(a.get("news_topic") or "")),
            "weather": lambda a: weather(str(a.get("place") or ""), str(a.get("when") or "now"))}
