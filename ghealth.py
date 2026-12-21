"""Minimal Google Health API client used by health_relay.py.

Holds only what the relay needs: token loading/refresh, auth headers, a paginated
list call and a few date helpers. Helpers are adapted from google-health-mcp
(https://github.com/jorgeschnura/google-health-mcp, MIT), including the pagination
and `ended_within` fixes this relay depends on.
"""
import datetime
import os
from typing import Optional

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

TOKEN_PATH = os.path.expanduser(os.environ.get(
    "GOOGLE_HEALTH_TOKEN_PATH", os.path.join("~", ".google-health-mcp", "token.json")))
BASE = "https://health.googleapis.com/v4"
USER = "users/me"
TIMEOUT = 30


def creds() -> Credentials:
    """Load the stored OAuth token and refresh it in place (atomic write) when expired."""
    c = Credentials.from_authorized_user_file(TOKEN_PATH)
    if not c.valid:
        c.refresh(Request())
        tmp = TOKEN_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(c.to_json())
        os.replace(tmp, TOKEN_PATH)
    return c


def headers() -> dict:
    return {"Authorization": f"Bearer {creds().token}"}


def list_points(data_type: str, page_size: int = 300, max_pages: int = 50):
    """(status, body) for every data point of a type, following nextPageToken.
    A failing first page returns its error; a failing later page keeps what was read."""
    points, token, pages = [], None, 0
    while True:
        params = {"pageSize": page_size}
        if token:
            params["pageToken"] = token
        r = requests.get(f"{BASE}/{USER}/dataTypes/{data_type}/dataPoints",
                         headers=headers(), params=params, timeout=TIMEOUT)
        try:
            body = r.json()
        except ValueError:
            body = {"_raw": r.text[:500]}
        if r.status_code != 200 or not isinstance(body, dict):
            return (r.status_code, body) if pages == 0 else (200, {"dataPoints": points, "truncated": True})
        points.extend(body.get("dataPoints") or [])
        pages += 1
        token = body.get("nextPageToken")
        if not token or pages >= max_pages:
            out = {k: v for k, v in body.items() if k not in ("dataPoints", "nextPageToken")}
            out["dataPoints"] = points
            if token:
                out["truncated"] = True
            return 200, out


def date_str(date_obj: Optional[dict]) -> Optional[str]:
    if not date_obj:
        return None
    return f"{date_obj.get('year', 0):04d}-{date_obj.get('month', 0):02d}-{date_obj.get('day', 0):02d}"


def dur_min(start: Optional[str], end: Optional[str]) -> Optional[int]:
    """Whole minutes between two ISO-8601 timestamps, or None."""
    try:
        if start and end:
            ds = datetime.datetime.fromisoformat(start.replace("Z", "+00:00"))
            de = datetime.datetime.fromisoformat(end.replace("Z", "+00:00"))
            return round((de - ds).total_seconds() / 60)
    except Exception:
        pass
    return None


def ended_within(end: Optional[str], days: int) -> bool:
    """True if an ISO-8601 end time is within the last `days` days (keeps unparseable ones)."""
    try:
        de = datetime.datetime.fromisoformat(end.replace("Z", "+00:00"))
    except Exception:
        return True
    return de >= datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=days)


def to_camel(kebab: str) -> str:
    parts = kebab.split("-")
    return parts[0] + "".join(p.capitalize() for p in parts[1:])


def stage_minutes(stages) -> Optional[dict]:
    """Minutes per sleep stage (DEEP / LIGHT / REM / AWAKE ...) summed across segments."""
    if not isinstance(stages, list):
        return None
    totals = {}
    for seg in stages:
        t, m = seg.get("type"), dur_min(seg.get("startTime"), seg.get("endTime"))
        if t and m is not None:
            totals[t] = totals.get(t, 0) + m
    return totals or None
