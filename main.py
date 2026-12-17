"""Daily Weather + News Agent.

Algorithm:
1. Get the city's latitude/longitude (Open-Meteo geocoding).
2. Get today's weather and convert the weather code to a condition.
3. Get the top 2 international and top 2 Indian news (free RSS).
4. Print the report in the console.
5. Email the report, if Gmail details are set.
"""

import html
import os
import re
import smtplib
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from email.message import EmailMessage
from zoneinfo import ZoneInfo

import requests

def load_env():
    """Read settings from the .env file next to main.py, if it exists."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env")
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8-sig") as file:
        for line in file:
            key, sep, value = line.strip().partition("=")
            if sep and not key.startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("\"'"))


load_env()

CITY = os.getenv("CITY") or "Coimbatore"
TIMEZONE = "Asia/Kolkata"
HEADERS = {"User-Agent": "Mozilla/5.0 (weather-news-agent)"}

# Each list has a main feed and a backup feed
WORLD_FEEDS = [
    "https://feeds.bbci.co.uk/news/world/rss.xml",
    "https://news.google.com/rss/headlines/section/topic/WORLD?hl=en-IN&gl=IN&ceid=IN:en",
]
INDIA_FEEDS = [
    "https://www.thehindu.com/news/national/feeder/default.rss",
    "https://indianexpress.com/section/india/feed/",
]

# WMO weather codes used by Open-Meteo
CONDITIONS = {
    0: "Clear sky ☀️",
    1: "Mainly clear 🌤️",
    2: "Partly cloudy ⛅",
    3: "Overcast ☁️",
    45: "Fog 🌫️",
    48: "Rime fog 🌫️",
    51: "Light drizzle 🌦️",
    53: "Moderate drizzle 🌦️",
    55: "Dense drizzle 🌧️",
    56: "Light freezing drizzle 🌧️",
    57: "Dense freezing drizzle 🌧️",
    61: "Slight rain 🌦️",
    63: "Moderate rain 🌧️",
    65: "Heavy rain 🌧️",
    66: "Light freezing rain 🌧️",
    67: "Heavy freezing rain 🌧️",
    71: "Slight snowfall 🌨️",
    73: "Moderate snowfall 🌨️",
    75: "Heavy snowfall ❄️",
    77: "Snow grains ❄️",
    80: "Slight rain showers 🌦️",
    81: "Moderate rain showers 🌧️",
    82: "Violent rain showers ⛈️",
    85: "Slight snow showers 🌨️",
    86: "Heavy snow showers ❄️",
    95: "Thunderstorm ⛈️",
    96: "Thunderstorm with slight hail ⛈️",
    99: "Thunderstorm with heavy hail ⛈️",
}


def fetch(url, params=None, retries=3):
    """GET a URL, retrying on temporary failures."""
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, params=params, headers=HEADERS, timeout=20)
            response.raise_for_status()
            return response
        except requests.RequestException:
            if attempt == retries:
                raise
            time.sleep(attempt * 3)


def get_weather(city):
    places = fetch(
        "https://geocoding-api.open-meteo.com/v1/search",
        {"name": city, "count": 1},
    ).json().get("results")
    if not places:
        raise ValueError(f"City not found: {city}")
    place = places[0]

    data = fetch(
        "https://api.open-meteo.com/v1/forecast",
        {
            "latitude": place["latitude"],
            "longitude": place["longitude"],
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,"
                       "weather_code,wind_speed_10m",
            "daily": "temperature_2m_max,temperature_2m_min,"
                     "precipitation_probability_max,weather_code",
            "timezone": TIMEZONE,
            "forecast_days": 1,
        },
    ).json()
    now, day = data["current"], data["daily"]

    return [
        f"City        : {place['name']}, {place.get('country', '')}",
        f"Condition   : {CONDITIONS.get(now['weather_code'], 'Unknown')}",
        f"Temperature : {now['temperature_2m']}°C "
        f"(feels like {now['apparent_temperature']}°C)",
        f"Today       : {CONDITIONS.get(day['weather_code'][0], 'Unknown')}",
        f"Min / Max   : {day['temperature_2m_min'][0]}°C / "
        f"{day['temperature_2m_max'][0]}°C",
        f"Rain chance : {day['precipitation_probability_max'][0]}%",
        f"Humidity    : {now['relative_humidity_2m']}%",
        f"Wind        : {now['wind_speed_10m']} km/h",
    ]


def clean_summary(text, limit=280):
    """Remove HTML tags from a feed description and keep it short."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "..."
    return text


def get_news(feeds, count=2):
    """Return the first `count` stories from the first working feed."""
    for url in feeds:
        try:
            root = ET.fromstring(fetch(url).content.strip())
            news = []
            for item in root.findall("./channel/item")[:count]:
                title = clean_summary(item.findtext("title", ""), 200)
                summary = clean_summary(item.findtext("description", ""))
                news.append({
                    "title": title,
                    "summary": summary or "Summary not available.",
                    "link": item.findtext("link", "").strip(),
                })
            if news:
                return news
        except (requests.RequestException, ET.ParseError) as error:
            print(f"Feed failed: {url} -> {error}", file=sys.stderr)
    return []


def format_news(heading, news):
    """Plain text version for the console."""
    lines = [heading]
    if not news:
        lines.append("News not available right now.")
    for number, story in enumerate(news, 1):
        lines.append(f"{number}. {story['title']}\n   {story['summary']}")
    return lines


def weather_table(weather):
    """Turn the "Label : value" weather lines into an HTML table."""
    rows = ""
    for index, line in enumerate(weather):
        label, sep, value = line.partition(":")
        if not sep:
            label, value = "Status", line
        shade = "#f2f7fc" if index % 2 == 0 else "#ffffff"
        rows += (
            f"<tr style='background:{shade}'>"
            f"<td style='padding:10px 14px;border:1px solid #d6e2ee;"
            f"font-weight:bold;width:35%'>{html.escape(label.strip())}</td>"
            f"<td style='padding:10px 14px;border:1px solid #d6e2ee'>"
            f"{html.escape(value.strip())}</td></tr>"
        )
    return f"<table style='border-collapse:collapse;width:100%'>{rows}</table>"


def news_cards(news):
    if not news:
        return "<p>News not available right now.</p>"
    cards = ""
    for story in news:
        cards += (
            "<div style='border-left:4px solid #1f6fb2;background:#f7f9fb;"
            "padding:12px 14px;margin-bottom:12px'>"
            f"<a href='{html.escape(story['link'])}' style='color:#1f6fb2;"
            f"font-weight:bold;font-size:16px'>{html.escape(story['title'])}</a>"
            f"<p style='margin:6px 0;color:#444'>{html.escape(story['summary'])}</p>"
            "</div>"
        )
    return cards


def build_html(today, weather, world, india):
    heading = "<h3 style='color:#1f6fb2;margin:22px 0 10px'>"
    return (
        "<div style='font-family:Arial,sans-serif;max-width:600px;margin:auto;"
        "color:#222;background:#ffffff'>"
        "<div style='background:#1f6fb2;color:#ffffff;padding:18px'>"
        "<div style='font-size:20px;font-weight:bold'>Daily Weather &amp; News</div>"
        f"<div>{today}</div></div>"
        f"<div style='padding:4px 16px 16px'>"
        f"{heading}Weather</h3>{weather_table(weather)}"
        f"{heading}Top 2 International News</h3>{news_cards(world)}"
        f"{heading}Top 2 Indian News</h3>{news_cards(india)}"
        "</div></div>"
    )


def send_email(subject, text_body, html_body):
    sender = os.getenv("EMAIL_ADDRESS")
    password = os.getenv("EMAIL_APP_PASSWORD")
    receiver = os.getenv("RECIPIENT_EMAIL") or sender

    if not sender or not password:
        print("\nEmail details not set, so email skipped.")
        return

    message = EmailMessage()
    message["Subject"] = subject
    message["From"] = sender
    message["To"] = receiver
    message.set_content(text_body)
    message.add_alternative(html_body, subtype="html")

    with smtplib.SMTP("smtp.gmail.com", 587, timeout=30) as server:
        server.starttls()
        server.login(sender, password)
        server.send_message(message)
    print("\nEmail sent successfully.")


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # emoji support on Windows

    today = datetime.now(ZoneInfo(TIMEZONE)).strftime("%d %b %Y, %I:%M %p IST")
    failed = False

    try:
        weather = get_weather(CITY)
    except (requests.RequestException, ValueError, KeyError) as error:
        print(f"Weather failed: {error}", file=sys.stderr)
        weather = ["Weather not available right now."]
        failed = True

    world = get_news(WORLD_FEEDS)
    india = get_news(INDIA_FEEDS)

    report = "\n".join(
        [f"DAILY REPORT - {today}", "", "WEATHER", *weather, ""]
        + format_news("TOP 2 INTERNATIONAL NEWS", world)
        + [""]
        + format_news("TOP 2 INDIAN NEWS", india)
    )
    print(report)
    send_email(
        f"Weather & News - {CITY} - {today}",
        report,
        build_html(today, weather, world, india),
    )

    # A non-zero exit marks the GitHub Actions run as failed
    if failed or not world or not india:
        sys.exit(1)


if __name__ == "__main__":
    main()
