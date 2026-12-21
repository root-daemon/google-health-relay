#!/usr/bin/env python3
"""google-health-relay: Google Health (Fitbit / Wear OS) data as small JSON files.

Polls the Google Health API with a read-only OAuth token (see auth.py) and serves JSON
on 127.0.0.1 for a reverse proxy such as Tailscale Funnel. GET only. All dates and
times are in the local zone set by TZ_OFFSET_MIN (default 330 = IST, written "IST" below).

  /sleep.json              per night (IST wake-up day): asleep, inBed, stages (unchanged),
                           plus start/end, efficiency, summary, metadata, segments,
                           awake periods and that day's naps.
  /heart.json              per IST day: resting HR + each exercise session's avg/max HR.
  /health/index.json       list of the per-type endpoints below.
  /health/<type>.json      every record of one Google Health data type, grouped by IST
                           day. heart-rate.json is compact: [["HH:MM:SS", bpm], ...].

Resource names (they embed the user and record IDs) are never published.

Usage (env: GOOGLE_HEALTH_TOKEN_PATH, DATA_DIR, PORT, INTERVAL_MIN, TZ_OFFSET_MIN):
  python health_relay.py once         # test: print what would be published (sleep)
  python health_relay.py heart        # test: print what would be published (heart)
  python health_relay.py type steps   # test: print one /health/<type>.json
  python health_relay.py serve        # poll every 30 min + serve everything above
"""
import json, os, re, sys, threading, time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import requests

import ghealth as s

PORT = int(os.environ.get("PORT", "8788"))
INTERVAL = int(os.environ.get("INTERVAL_MIN", "30")) * 60
FRESH_AGE = 60
TZ_MIN = int(os.environ.get("TZ_OFFSET_MIN", "330"))  # local zone for dates/times; 330 = IST
IST = timezone(timedelta(minutes=TZ_MIN))
TZ_LABEL = f"UTC{'+' if TZ_MIN >= 0 else '-'}{abs(TZ_MIN) // 60:02d}:{abs(TZ_MIN) % 60:02d}"
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.expanduser(os.environ.get("DATA_DIR", os.path.join(HERE, "data")))
OUT = os.path.join(DATA, "sleep.json")
HEART_OUT = os.path.join(DATA, "heart.json")
HEALTH_DIR = os.path.join(DATA, "health")

# Data types this account returns (probed 2026-12-16; floors and total-calories are
# rejected by the API). kind decides the server-side time filter. days = window size.
TYPES = {
    "steps": ("interval", 7), "distance": ("interval", 7), "exercise": ("interval", 7),
    "active-minutes": ("interval", 7), "sedentary-period": ("interval", 7),
    "activity-level": ("interval", 7), "active-zone-minutes": ("interval", 7),
    "active-energy-burned": ("interval", 7), "time-in-heart-rate-zone": ("interval", 7),
    "heart-rate": ("sample", 7), "heart-rate-variability": ("sample", 7),
    "oxygen-saturation": ("sample", 7), "respiratory-rate-sleep-summary": ("sample", 7),
    "weight": ("sample", 90), "vo2-max": ("sample", 90),
    "daily-resting-heart-rate": ("daily", 7), "daily-heart-rate-variability": ("daily", 7),
    "daily-oxygen-saturation": ("daily", 7), "daily-respiratory-rate": ("daily", 7),
    "daily-sleep-temperature-derivations": ("daily", 7), "daily-vo2-max": ("daily", 7),
    "irregular-rhythm-notification": ("none", 90),
}


def parse(t):
    return datetime.fromisoformat(t.replace("Z", "+00:00"))


def num(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def now_z():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def ist(t):
    return parse(t).astimezone(IST).isoformat(timespec="seconds")


INT_RE, DUR_RE = re.compile(r"^-?\d+$"), re.compile(r"^-?\d+(\.\d+)?s$")
DROP = {"utcOffset", "startUtcOffset", "endUtcOffset", "civilTime", "civilStartTime", "civilEndTime"}


def norm(v, key=""):
    """Make an API value readable: UTC timestamps -> IST ISO, {year,month,day} -> date,
    int64 strings -> numbers, durations like "985s" -> seconds. Offsets and civil-time
    copies are dropped (the IST timestamp already carries them)."""
    if isinstance(v, dict):
        if "year" in v and set(v) <= {"year", "month", "day"}:
            return s.date_str(v)
        if "physicalTime" in v:  # a sampleTime
            return ist(v["physicalTime"])
        return {k: norm(x, k) for k, x in v.items() if k not in DROP}
    if isinstance(v, list):
        return [norm(x, key) for x in v]
    if isinstance(v, str):
        if INT_RE.match(v):
            return int(v)
        if DUR_RE.match(v):
            f = float(v[:-1])
            return int(f) if f.is_integer() else f
        if key.endswith("Time") and "T" in v:
            try:
                return ist(v)
            except ValueError:
                pass
    return v


def api_list(dt, flt=None, page_size=1000, max_pages=400):
    """Every data point of a type, following nextPageToken. Raises on any HTTP error."""
    url = f"{s.BASE}/{s.USER}/dataTypes/{dt}/dataPoints"
    out, token = [], None
    for _ in range(max_pages):
        params = {"pageSize": page_size}
        if flt:
            params["filter"] = flt
        if token:
            params["pageToken"] = token
        r = requests.get(url, headers=s.headers(), params=params, timeout=60)
        r.raise_for_status()
        body = r.json()
        out.extend(body.get("dataPoints") or [])
        token = body.get("nextPageToken")
        if not token:
            break
    return out


def ist_days(n):
    """The last n IST dates (oldest first) and the UTC instant the oldest one starts."""
    today = datetime.now(IST).date()
    first = today - timedelta(days=n - 1)
    start = datetime(first.year, first.month, first.day, tzinfo=IST).astimezone(timezone.utc)
    return [(first + timedelta(days=i)).isoformat() for i in range(n)], start


# ----------------------------------------------------------------------------- sleep
def sleep_detail(sl):
    """Everything the source gives for one sleep session, times in IST."""
    n = norm(sl)
    iv = n.pop("interval", {}) or {}
    st, en = sl.get("interval", {}).get("startTime"), sl.get("interval", {}).get("endTime")
    bed = s.dur_min(st, en) or 0
    asleep = num((sl.get("summary") or {}).get("minutesAsleep"))
    if asleep is None:
        asleep = bed
    segs = []
    for g in n.pop("stages", None) or []:
        g = dict(g)
        a, z = g.pop("startTime", None), g.pop("endTime", None)
        segs.append({"type": g.pop("type", None), "start": a, "end": z,
                     "min": s.dur_min(a, z), **g})
    stages = s.stage_minutes(sl.get("sleepStages") or sl.get("stages")) or {}
    return {
        "asleep": asleep, "inBed": bed,
        "stages": {k: v for k, v in stages.items() if isinstance(v, (int, float))},
        "start": iv.get("startTime"), "end": iv.get("endTime"),
        "efficiency": round(100 * asleep / bed) if bed else None,  # derived: asleep / inBed
        "awakePeriods": [{"start": g["start"], "end": g["end"], "min": g["min"]}
                         for g in segs if g["type"] in ("AWAKE", "WAKE", "RESTLESS")],
        "segments": segs,
        **n,  # type, metadata, summary, createTime, updateTime, source, and anything new
    }


def build():
    """/sleep.json. Existing fields (date, asleep, inBed, stages) are computed exactly as
    before: the longest session ending on an IST day is that day's night."""
    sessions = []
    for dp in api_list("sleep", page_size=300, max_pages=50):
        sl = dp.get("sleep", {})
        en = sl.get("interval", {}).get("endTime")
        if en and s.ended_within(en, 10):
            sl = dict(sl)
            if dp.get("dataSource"):
                sl["source"] = dp["dataSource"]
            sessions.append(sl)
    sessions.sort(key=lambda x: x.get("interval", {}).get("startTime") or "", reverse=True)

    by_day = {}
    for sl in sessions:
        day = parse(sl["interval"]["endTime"]).astimezone(IST).date().isoformat()  # wake-up day
        by_day.setdefault(day, []).append(sleep_detail(sl))
    nights = {}
    for day, items in by_day.items():
        main = None
        for d in items:  # same tie rule as before: first in start-desc order wins
            if main is None or d["inBed"] > main["inBed"]:
                main = d
        naps = sorted((d for d in items if d is not main), key=lambda d: d["start"] or "")
        nights[day] = {"date": day, **main, "naps": naps}
    days = sorted(nights)[-7:]
    return {"nights": [nights[d] for d in days], "ok": True, "checkedAt": now_z()}


# ----------------------------------------------------------------------------- heart summary
def hr_samples(start, end):
    """bpm values in [start, end), fetched with a server-side time filter. Used only to
    compute a session's avg/max for /heart.json."""
    f = (f'heart_rate.sample_time.physical_time >= "{start}" AND '
         f'heart_rate.sample_time.physical_time < "{end}"')
    lo, hi = parse(start), parse(end)
    out = []
    for dp in api_list("heart-rate", f, max_pages=50):
        hr = dp.get("heartRate") or {}
        t, v = (hr.get("sampleTime") or {}).get("physicalTime"), num(hr.get("beatsPerMinute"))
        if t and v and lo <= parse(t) < hi:
            out.append(v)
    return out


def recent_exercise(since):
    """Exercise records whose civil (device-local) start date is on or after `since`."""
    return api_list("exercise", f'exercise.interval.civil_start_time >= "{since}"',
                    page_size=300, max_pages=50)


def build_heart():
    today = datetime.now(IST).date()
    keep = {(today - timedelta(days=i)).isoformat() for i in range(7)}
    since = (today - timedelta(days=7)).isoformat()  # one spare day; exact IST filter below
    days = {}

    st, b = s.list_points("daily-resting-heart-rate")
    if st != 200:
        raise RuntimeError(f"resting-hr {st}")
    for dp in b.get("dataPoints", []):
        o = dp.get("dailyRestingHeartRate") or {}
        d, v = s.date_str(o.get("date")), num(o.get("beatsPerMinute"))
        if d in keep and v:
            days.setdefault(d, {"date": d})["restingHr"] = v

    picked = []
    for dp in recent_exercise(since):
        ex = dp.get("exercise") or {}
        iv = ex.get("interval") or {}
        if not iv.get("startTime") or not iv.get("endTime"):
            continue
        a = parse(iv["startTime"]).astimezone(IST)
        if a.date().isoformat() in keep:  # a session belongs to the IST day it started
            picked.append(ex)
    with ThreadPoolExecutor(max_workers=6) as pool:
        samples = list(pool.map(lambda ex: hr_samples(ex["interval"]["startTime"], ex["interval"]["endTime"]), picked))

    for ex, bpm in zip(picked, samples):
        iv = ex["interval"]
        a, z = parse(iv["startTime"]).astimezone(IST), parse(iv["endTime"]).astimezone(IST)
        d = a.date().isoformat()
        sess = {"start": a.strftime("%H:%M"), "end": z.strftime("%H:%M")}
        if bpm:
            sess["avgHr"], sess["maxHr"] = round(sum(bpm) / len(bpm)), max(bpm)
        elif num((ex.get("metricsSummary") or {}).get("averageHeartRateBeatsPerMinute")):
            sess["avgHr"] = num(ex["metricsSummary"]["averageHeartRateBeatsPerMinute"])
        days.setdefault(d, {"date": d}).setdefault("sessions", []).append(sess)

    for v in days.values():
        v.get("sessions", []).sort(key=lambda x: x["start"])
    return {"days": [days[d] for d in sorted(days)], "ok": True, "checkedAt": now_z()}


# ----------------------------------------------------------------------------- every type
def record(dt, dp):
    """(IST day, flat record) for one data point. Interval types get start/end, sample
    types get time, daily types keep date. The resource name is dropped."""
    inner = norm(dp.get(s.to_camel(dt)) or {})
    rec = {}
    iv = inner.pop("interval", None)
    if isinstance(iv, dict):
        rec["start"], rec["end"] = iv.get("startTime"), iv.get("endTime")
    if isinstance(inner.get("sampleTime"), str):
        rec["time"] = inner.pop("sampleTime")
    if isinstance(inner.get("date"), str):
        rec["date"] = inner.pop("date")
    rec.update(inner)
    if dp.get("dataSource"):
        rec["source"] = norm(dp["dataSource"])
    day = rec.get("date") or (rec.get("start") or rec.get("time") or "")[:10]
    return day, rec


def fetch_type(dt):
    kind, n = TYPES[dt]
    keep, start = ist_days(n)
    snake = dt.replace("-", "_")
    flt = {"interval": f'{snake}.interval.civil_start_time >= "{keep[0]}"',
           "sample": f'{snake}.sample_time.physical_time >= "{start:%Y-%m-%dT%H:%M:%SZ}"',
           "daily": f'{snake}.date >= "{keep[0]}"'}.get(kind)
    return keep, api_list(dt, flt)


def build_type(dt):
    keep, points = fetch_type(dt)
    days = {}
    for dp in points:
        day, rec = record(dt, dp)
        if day in keep:
            days.setdefault(day, []).append(rec)
    key = lambda r: r.get("start") or r.get("time") or r.get("date") or ""
    return {"type": dt, "windowDays": TYPES[dt][1],
            "days": [{"date": d, "records": sorted(days[d], key=key)} for d in sorted(days)],
            "ok": True, "checkedAt": now_z()}


class HeartRateCache:
    """Raw heart-rate is ~37k samples a day (~7 min to fetch a week), so keep the samples
    in memory and fetch only what is new each poll. Seeded from the last published file."""

    def __init__(self, out):
        self.samples = {}  # aware datetime (IST) -> bpm
        try:
            for d in json.load(open(out)).get("days", []):
                for t, v in d.get("samples", []):
                    self.samples[datetime.fromisoformat(f"{d['date']}T{t}").replace(tzinfo=IST)] = v
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def fetch(self, a, b):
        f = (f'heart_rate.sample_time.physical_time >= "{a:%Y-%m-%dT%H:%M:%SZ}" AND '
             f'heart_rate.sample_time.physical_time < "{b:%Y-%m-%dT%H:%M:%SZ}"')
        out = {}
        for dp in api_list("heart-rate", f):
            hr = dp.get("heartRate") or {}
            t, v = (hr.get("sampleTime") or {}).get("physicalTime"), num(hr.get("beatsPerMinute"))
            if t and v:
                out[parse(t).replace(microsecond=0).astimezone(IST)] = v
        return out

    def build(self):
        keep, start = ist_days(TYPES["heart-rate"][1])
        end = datetime.now(timezone.utc) + timedelta(minutes=5)
        since = max(start, max(self.samples) - timedelta(minutes=30)) if self.samples else start
        since = since.astimezone(timezone.utc)
        cuts = [since]  # split into <=1-day chunks and fetch them in parallel
        while cuts[-1] + timedelta(days=1) < end:
            cuts.append(cuts[-1] + timedelta(days=1))
        cuts.append(end)
        with ThreadPoolExecutor(max_workers=7) as pool:
            parts = list(pool.map(lambda ab: self.fetch(*ab), zip(cuts, cuts[1:])))
        merged = dict(self.samples)
        for p in parts:
            merged.update(p)
        self.samples = {k: v for k, v in merged.items() if k >= start}
        days = {}
        for k in sorted(self.samples):
            days.setdefault(k.date().isoformat(), []).append([k.strftime("%H:%M:%S"), self.samples[k]])
        return {"type": "heart-rate", "windowDays": TYPES["heart-rate"][1],
                "fields": ["time (IST)", "bpm"],
                "days": [{"date": d, "samples": days[d]} for d in sorted(days) if d in keep],
                "ok": True, "checkedAt": now_z()}


# ----------------------------------------------------------------------------- serving
class Feed:
    """One published file: its own lock, last good result and last poll time.
    wait=False: a poll that finds another poll running skips instead of queueing, so a
    ?fresh=1 request never waits behind a long fetch (used for the new feeds)."""

    def __init__(self, build, out, wait=True):
        self.build, self.out, self.wait = build, out, wait
        self.lock, self.last, self.last_poll = threading.Lock(), {}, float("-inf")

    def poll(self):
        if not self.lock.acquire(blocking=self.wait):
            return
        try:
            self.last_poll = time.monotonic()
            try:
                self.last = self.build()
            except Exception as e:
                self.last = {**self.last, "ok": False, "error": type(e).__name__}
            tmp = self.out + ".tmp"
            with open(tmp, "w") as f:
                json.dump(self.last, f)
            os.replace(tmp, self.out)
        finally:
            self.lock.release()


os.makedirs(HEALTH_DIR, exist_ok=True)
FEEDS = {"/sleep.json": Feed(build, OUT), "/heart.json": Feed(build_heart, HEART_OUT)}
for _dt in TYPES:
    _out = os.path.join(HEALTH_DIR, f"{_dt}.json")
    _build = HeartRateCache(_out).build if _dt == "heart-rate" else (lambda dt=_dt: build_type(dt))
    FEEDS[f"/health/{_dt}.json"] = Feed(_build, _out, wait=False)
INDEX = json.dumps({"endpoints": ["/sleep.json", "/heart.json"] + [f"/health/{t}.json" for t in TYPES],
                    "timezone": TZ_LABEL,
                    "poll": f"every {INTERVAL // 60} min; ?fresh=1 at most once a minute"}).encode()


def loop(feed, delay):
    time.sleep(delay)  # stagger the first polls so the API isn't hit by 24 fetches at once
    while True:
        feed.poll()
        time.sleep(INTERVAL)


class H(BaseHTTPRequestHandler):
    timeout = 10

    def send_json(self, body):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, q = self.path.partition("?")
        if path == "/health/index.json":
            return self.send_json(INDEX)
        feed = FEEDS.get(path)
        if feed is None:
            return self.send_error(404)
        if q == "fresh=1" and time.monotonic() - feed.last_poll > FRESH_AGE:
            feed.poll()
        if not os.path.exists(feed.out):
            return self.send_error(404)
        self.send_json(open(feed.out, "rb").read())

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "once":
        print(json.dumps(build(), indent=2))
    elif cmd == "heart":
        print(json.dumps(build_heart(), indent=2))
    elif cmd == "type" and len(sys.argv) > 2 and sys.argv[2] in TYPES:
        dt = sys.argv[2]
        b = HeartRateCache("/nonexistent").build if dt == "heart-rate" else (lambda: build_type(dt))
        print(json.dumps(b(), indent=2))
    elif cmd == "serve":
        for i, f in enumerate(FEEDS.values()):
            threading.Thread(target=loop, args=(f, i * 3), daemon=True).start()
        ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
    else:
        sys.exit(__doc__)
