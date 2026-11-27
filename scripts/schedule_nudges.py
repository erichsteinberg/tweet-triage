"""Schedule 2 random "check your tweets" nudges for the coming week in Todoist.

Runs weekly from GitHub Actions. Each nudge is an Inbox task with a time and a
reminder, so Todoist sends a phone notification at that moment.

  TODOIST_TOKEN=... python scripts/schedule_nudges.py          # schedule for real
  python scripts/schedule_nudges.py --dry-run                  # just print the picks
"""
import datetime as dt
import json
import os
import random
import sys
import urllib.parse
import urllib.request
import uuid
from zoneinfo import ZoneInfo

TZ = ZoneInfo("America/Los_Angeles")
AWAKE_START = 10 * 60          # 10:00 am, minutes after midnight
AWAKE_END = 21 * 60            # 9:00 pm
APP_URL = "https://erichsteinberg.github.io/tweet-triage/"
BOOKMARKS_SECTION_ID = "6hFpQXxPRg6G24w9"
LABEL = "tweet-nudge"
API = "https://api.todoist.com/api/v1"


def pick_times(today: dt.date, rng: random.Random) -> list[dt.datetime]:
    """One nudge early in the week (Mon-Wed), one late (Thu-Sun), random time while awake."""
    monday = today + dt.timedelta(days=(7 - today.weekday()) % 7 or 7)  # next Monday
    early = monday + dt.timedelta(days=rng.randint(0, 2))
    late = monday + dt.timedelta(days=rng.randint(3, 6))
    picks = []
    for day in (early, late):
        minute = rng.randrange(AWAKE_START, AWAKE_END, 5)
        picks.append(dt.datetime.combine(day, dt.time(minute // 60, minute % 60), TZ))
    return picks


def call(token: str, method: str, path: str, body: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        **({"Content-Type": "application/json"} if data else {}),
    })
    with urllib.request.urlopen(req) as res:
        txt = res.read().decode()
        return json.loads(txt) if txt else {}


def get_all(token: str, path: str, params: dict) -> list:
    out, cursor = [], None
    while True:
        q = dict(params, limit="200", **({"cursor": cursor} if cursor else {}))
        r = call(token, "GET", f"{path}?{urllib.parse.urlencode(q)}")
        out += r.get("results", [])
        cursor = r.get("next_cursor")
        if not cursor:
            return out


def main() -> int:
    dry = "--dry-run" in sys.argv
    today = dt.datetime.now(TZ).date()
    picks = pick_times(today, random.Random())
    for p in picks:
        print("nudge:", p.strftime("%a %b %d, %I:%M %p %Z"))
    if dry:
        return 0

    token = os.environ["TODOIST_TOKEN"]
    left = len(get_all(token, "/tasks", {"section_id": BOOKMARKS_SECTION_ID}))
    if left == 0:
        print("No bookmarks left; skipping nudges this week.")
        return 0

    commands = []
    # Clear any old nudges you never opened, so they don't pile up.
    for t in get_all(token, "/tasks", {"label": LABEL}):
        commands.append({"type": "item_delete", "uuid": str(uuid.uuid4()), "args": {"id": t["id"]}})

    for p in picks:
        temp = str(uuid.uuid4())
        commands.append({"type": "item_add", "temp_id": temp, "uuid": str(uuid.uuid4()), "args": {
            "content": f"[Check your tweet bookmarks ({left} left)]({APP_URL})",
            "due": {"date": p.strftime("%Y-%m-%dT%H:%M:%S")},  # floating time = your Todoist timezone
            "labels": [LABEL],
        }})
        commands.append({"type": "reminder_add", "temp_id": str(uuid.uuid4()), "uuid": str(uuid.uuid4()), "args": {
            "item_id": temp, "type": "relative", "minute_offset": 0,
        }})

    form = urllib.parse.urlencode({"commands": json.dumps(commands)}).encode()
    req = urllib.request.Request(API + "/sync", data=form, method="POST", headers={
        "Authorization": f"Bearer {token}", "Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req) as res:
        r = json.loads(res.read().decode())
    bad = {k: v for k, v in r.get("sync_status", {}).items() if v != "ok"}
    if bad:
        print("Todoist rejected some commands:", json.dumps(bad), file=sys.stderr)
        return 1
    print(f"Scheduled {len(picks)} nudges ({left} bookmarks left).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
