"""Live electricity demand forecaster: baseline version.

    python forecast.py run     forecast every hour of tomorrow and save it
    python forecast.py score   compare saved forecasts with actual demand

Needs Python 3.9+ and a free EIA API key in the EIA_API_KEY environment variable.
"""
import csv
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

GRID = "CISO"  # California ISO. If you change this, change TIMEZONE too.
TIMEZONE = ZoneInfo("America/Los_Angeles")
MODEL = "same_hour_last_week"
HISTORY_DAYS = 70

API_URL = "https://api.eia.gov/v2/electricity/rto/region-data/data/"
PAGE_SIZE = 5000
WEEK = timedelta(days=7)
FORECAST_FILE = Path(__file__).with_name("forecasts.csv")
FIELDS = ["made_at_utc", "grid", "model", "target_utc", "forecast_mwh", "low_90", "high_90"]


def fetch_demand(start, end):
    """Return {UTC hour: demand in MWh}. EIA labels each hour by when it ENDS."""
    key = os.environ.get("EIA_API_KEY")
    if not key:
        sys.exit("Set EIA_API_KEY first. Get a free key at https://www.eia.gov/opendata/")

    demand, offset = {}, 0
    while True:
        params = {
            "api_key": key,
            "frequency": "hourly",
            "data[0]": "value",
            "facets[respondent][]": GRID,
            "facets[type][]": "D",  # D = actual demand
            "start": start.strftime("%Y-%m-%dT%H"),
            "end": end.strftime("%Y-%m-%dT%H"),
            "sort[0][column]": "period",
            "sort[0][direction]": "asc",
            "offset": offset,
            "length": PAGE_SIZE,
        }
        url = API_URL + "?" + urllib.parse.urlencode(params)
        try:
            with urllib.request.urlopen(url, timeout=60) as reply:
                rows = json.load(reply)["response"]["data"]
        except urllib.error.HTTPError as error:
            sys.exit(f"EIA returned HTTP {error.code}. Check your API key, then try again.")
        except urllib.error.URLError as error:
            sys.exit(f"Could not reach EIA: {error.reason}")

        for row in rows:
            # Skip gaps and zero readings, which are reporting errors.
            if row["value"] is not None and float(row["value"]) > 0:
                hour = datetime.strptime(row["period"], "%Y-%m-%dT%H")
                demand[hour.replace(tzinfo=timezone.utc)] = float(row["value"])
        if len(rows) < PAGE_SIZE:
            return demand
        offset += PAGE_SIZE


def tomorrow_hours(now):
    """UTC hour-ending labels for tomorrow, local time (23 or 25 on clock changes)."""
    day = now.astimezone(TIMEZONE).date() + timedelta(days=1)
    start = datetime(day.year, day.month, day.day, tzinfo=TIMEZONE).astimezone(timezone.utc)
    day += timedelta(days=1)
    end = datetime(day.year, day.month, day.day, tzinfo=TIMEZONE).astimezone(timezone.utc)
    count = int((end - start).total_seconds() // 3600)
    return [start + timedelta(hours=i + 1) for i in range(count)]


def quantile(values, q):
    values = sorted(values)
    position = q * (len(values) - 1)
    low = int(position)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (position - low)


def make_forecast(demand, targets):
    """Predict last week's value, with a 90% range from recent baseline errors."""
    errors = [value - demand[hour - WEEK] for hour, value in demand.items() if hour - WEEK in demand]
    if len(errors) < 24 * 14:
        sys.exit("Not enough history for a forecast. EIA may be delayed, so try again later.")
    low_error, high_error = quantile(errors, 0.05), quantile(errors, 0.95)

    result = []
    for target in targets:
        # Use last week, or two weeks ago if that hour is missing.
        value = demand.get(target - WEEK, demand.get(target - 2 * WEEK))
        if value is None:
            sys.exit(f"No past demand available for {target:%Y-%m-%d %H:%M} UTC.")
        result.append((target, value, value + low_error, value + high_error))
    return result


def read_forecasts():
    if not FORECAST_FILE.exists():
        return []
    with FORECAST_FILE.open(newline="") as file:
        return list(csv.DictReader(file))


def run(now=None):
    now = now or datetime.now(timezone.utc)
    targets = tomorrow_hours(now)
    saved = {(r["grid"], r["model"], r["target_utc"]) for r in read_forecasts()}
    # Never overwrite a saved forecast: that is what makes the track record honest.
    targets = [t for t in targets if (GRID, MODEL, t.isoformat()) not in saved]
    if not targets:
        print("Tomorrow's forecast is already saved. Nothing changed.")
        return

    demand = fetch_demand(now - timedelta(days=HISTORY_DAYS), now)
    forecast = make_forecast(demand, targets)

    is_new = not FORECAST_FILE.exists()
    with FORECAST_FILE.open("a", newline="") as file:
        writer = csv.writer(file)
        if is_new:
            writer.writerow(FIELDS)
        for target, value, low, high in forecast:
            writer.writerow([now.isoformat(timespec="seconds"), GRID, MODEL, target.isoformat(),
                             round(value), round(low), round(high)])

    print(f"{GRID} forecast for tomorrow (MWh, local hour ending)")
    for target, value, low, high in forecast:
        print(f"  {target.astimezone(TIMEZONE):%a %H:%M}  {value:>8,.0f}   90% range {low:,.0f} to {high:,.0f}")
    print(f"Saved {len(forecast)} hours to {FORECAST_FILE.name}")


def score(now=None):
    now = now or datetime.now(timezone.utc)
    rows = [r for r in read_forecasts() if r["grid"] == GRID and r["model"] == MODEL]
    due = [r for r in rows if datetime.fromisoformat(r["target_utc"]) <= now]
    if not due:
        print("No forecast hours have happened yet. Try again tomorrow.")
        return

    hours = [datetime.fromisoformat(r["target_utc"]) for r in due]
    demand = fetch_demand(min(hours), max(hours))
    errors, percents, inside = [], [], 0
    for row, hour in zip(due, hours):
        if hour not in demand:
            continue  # EIA has not published this hour yet
        actual = demand[hour]
        error = abs(actual - float(row["forecast_mwh"]))
        errors.append(error)
        percents.append(100 * error / actual)
        inside += float(row["low_90"]) <= actual <= float(row["high_90"])
    if not errors:
        print("EIA has not published the actual demand yet. Try again later.")
        return

    count = len(errors)
    print(f"{GRID} {MODEL}: {count} hours scored")
    print(f"  Average error:      {sum(errors) / count:,.0f} MWh ({sum(percents) / count:.1f}%)")
    print(f"  Inside 90% range:   {100 * inside / count:.0f}% (goal: about 90%)")


if __name__ == "__main__":
    commands = {"run": run, "score": score}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit("Usage: python forecast.py run | score")
    commands[sys.argv[1]]()
