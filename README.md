<p align="center">
  <img src="assets/logo.svg" width="112" alt="google-health-relay logo">
</p>

<h1 align="center">google-health-relay</h1>

<p align="center">
  <b>Your Fitbit / Wear OS data from the Google Health API, as small JSON files any widget, dashboard or AI agent can read.</b>
</p>

<p align="center">
  <a href="https://github.com/root-daemon/google-health-relay/actions/workflows/ci.yml"><img src="https://github.com/root-daemon/google-health-relay/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT license"></a>
  <img src="https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/Google%20Health%20API-v4-4285F4?logo=google&logoColor=white" alt="Google Health API v4">
  <img src="https://img.shields.io/badge/Fitbit%20%7C%20Wear%20OS-supported-00B0B9?logo=fitbit&logoColor=white" alt="Fitbit and Wear OS">
</p>

<p align="center">
  <a href="#quick-start">Quick start</a> ·
  <a href="#endpoints">Endpoints</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#security">Security</a>
</p>

---

## Why

The Google Health API needs OAuth, pagination, filters, and has 20+ data types with UTC timestamps and string-encoded numbers. Phone widgets and agents just want `GET /sleep.json`.

**google-health-relay** polls the API every 30 minutes and serves clean, local-time JSON on `127.0.0.1`. One small Python process, three dependencies, no database.

- 🌙 **Sleep**: start/wake times, stages, segments, awake periods, efficiency, naps, dated by wake-up day
- ❤️ **Heart**: resting HR, per-workout avg/max HR, raw heart rate (cached, incremental)
- 🏃 **Activity**: steps, distance, exercise sessions, active minutes, zones, calories
- 🫁 **Body**: HRV, SpO₂, breathing rate, skin temperature, VO₂ max, weight
- 🔒 **Read-only**: read-only OAuth scopes, GET-only server, no IDs in output
- ⚡ **Cheap**: server-side time filters; raw heart rate refreshes in about 3 s instead of 7 min
- 🤖 **Agent-ready**: [`AGENTS.md`](AGENTS.md) tells coding agents the rules

## How it works

```mermaid
flowchart LR
    W["⌚ Fitbit / Wear OS<br/>device"] -->|sync| A["📱 Google Health app"]
    A --> G[("☁️ Google Health API v4")]

    subgraph box["Your server"]
        R["health_relay.py<br/>poll every 30 min<br/>+ ?fresh=1"]
        D[("data/*.json")]
        R -->|write| D
        H["HTTP server<br/>127.0.0.1:8788<br/>GET only"]
        D --> H
    end

    G -->|"OAuth (read-only)<br/>filtered list calls"| R
    H --> P{"Tailscale Funnel / Serve<br/>or any reverse proxy"}
    P --> C1["📲 Phone widget"]
    P --> C2["📊 Dashboard"]
    P --> C3["🤖 AI agent"]
```

Each endpoint is its own feed with its own lock, last good result and poll time. If a poll fails, the last good data stays up with `"ok": false` and an `"error"`.

```mermaid
sequenceDiagram
    participant C as Client
    participant H as Relay
    participant G as Google Health API
    Note over H: every 30 min, per feed
    H->>G: list dataPoints (time-filtered, paginated)
    G-->>H: raw records (UTC, string ints)
    H->>H: normalize → local time, numbers, drop IDs
    H->>H: write data/<feed>.json atomically
    C->>H: GET /health/steps.json
    H-->>C: cached JSON
    C->>H: GET /sleep.json?fresh=1
    alt last poll older than 60 s
        H->>G: re-fetch now
    end
    H-->>C: JSON
```

## Endpoints

| Path | Contents |
|---|---|
| `/sleep.json` | Last 7 nights: `date`, `asleep`, `inBed`, `stages`, `start`, `end`, `efficiency`, `awakePeriods`, `segments`, `shortAwakenings`, `summary`, `metadata`, `naps` |
| `/heart.json` | Last 7 days: `restingHr` and each exercise session's `start`, `end`, `avgHr`, `maxHr` |
| `/health/index.json` | List of every endpoint |
| `/health/<type>.json` | Every record of one data type, grouped by local day |
| `/health/heart-rate.json` | Raw heart rate, compact: `[["HH:MM:SS", bpm], ...]` per day |

<details>
<summary><b>All 22 data types</b></summary>

| Group | Types | Window |
|---|---|---|
| Activity | `steps`, `distance`, `exercise`, `active-minutes`, `sedentary-period`, `activity-level`, `active-zone-minutes`, `active-energy-burned`, `time-in-heart-rate-zone` | 7 days |
| Heart | `heart-rate`, `heart-rate-variability`, `irregular-rhythm-notification` | 7 days (IRN: 90) |
| Body | `oxygen-saturation`, `respiratory-rate-sleep-summary`, `weight`, `vo2-max` | 7 days (weight, VO₂ max: 90) |
| Daily | `daily-resting-heart-rate`, `daily-heart-rate-variability`, `daily-oxygen-saturation`, `daily-respiratory-rate`, `daily-sleep-temperature-derivations`, `daily-vo2-max` | 7 days |

`floors` and `total-calories` are rejected by the API for Fitbit accounts, so they aren't served.
</details>

### Sample output

<details open>
<summary><code>GET /heart.json</code></summary>

```json
{
  "days": [
    {
      "date": "2026-12-15",
      "restingHr": 61,
      "sessions": [
        { "start": "19:40", "end": "20:47", "avgHr": 127, "maxHr": 155 },
        { "start": "20:47", "end": "21:04", "avgHr": 145, "maxHr": 162 }
      ]
    }
  ],
  "ok": true,
  "checkedAt": "2026-12-15T16:37:01Z"
}
```
</details>

<details>
<summary><code>GET /sleep.json</code> (one night, trimmed)</summary>

```json
{
  "date": "2026-12-14",
  "asleep": 410,
  "inBed": 458,
  "stages": { "AWAKE": 48, "LIGHT": 251, "DEEP": 74, "REM": 85 },
  "start": "2026-12-14T04:38:00+05:30",
  "end": "2026-12-14T12:16:00+05:30",
  "efficiency": 90,
  "awakePeriods": [{ "start": "2026-12-14T08:47:00+05:30", "end": "2026-12-14T09:06:00+05:30", "min": 19 }],
  "segments": [{ "type": "LIGHT", "start": "2026-12-14T04:48:00+05:30", "end": "2026-12-14T05:00:00+05:30", "min": 12 }],
  "type": "STAGES",
  "metadata": { "stagesStatus": "SUCCEEDED", "mainSleep": true },
  "summary": { "minutesToFallAsleep": 0, "minutesAsleep": 410, "minutesAwake": 48 },
  "naps": []
}
```
</details>

<details>
<summary><code>GET /health/exercise.json</code> (one record)</summary>

```json
{
  "start": "2026-12-15T20:47:44+05:30",
  "end": "2026-12-15T21:04:09+05:30",
  "exerciseType": "ELLIPTICAL",
  "displayName": "Elliptical",
  "activeDuration": 985,
  "metricsSummary": {
    "caloriesKcal": 140,
    "distanceMillimeters": 607400,
    "averageHeartRateBeatsPerMinute": 145,
    "activeZoneMinutes": 27,
    "heartRateZoneDurations": { "lightTime": 120, "moderateTime": 180, "vigorousTime": 720, "peakTime": 0 }
  },
  "source": { "platform": "FITBIT", "device": { "displayName": "Fitbit Air" } }
}
```
</details>

**Conventions:** times are ISO-8601 in your local zone, durations are seconds, numbers are numbers. Every file has `ok`, `checkedAt` (UTC) and, on failure, `error`. Add `?fresh=1` to force a refresh (at most once a minute per endpoint).

## Quick start

> **Needs:** Python 3.10+, a Fitbit or Wear OS device synced to the Google Health app, and a Google Cloud project with the **Google Health API** enabled. About 20 minutes.

**1. Create an OAuth client.** In Google Cloud Console, create an OAuth client of type **Desktop app**, add the read-only Google Health scopes to the consent screen, and download the client-secret JSON.

**2. Install.**
```bash
git clone https://github.com/root-daemon/google-health-relay ~/google-health-relay
cd ~/google-health-relay
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

**3. Sign in once.** This writes `~/.google-health-mcp/token.json` (mode 600). On a headless box, add `--no-browser` and open the printed URL.
```bash
.venv/bin/python auth.py --client-secret ~/Downloads/client_secret.json
```

**4. Dry run.**
```bash
.venv/bin/python health_relay.py once          # sleep
.venv/bin/python health_relay.py type steps    # any data type
```

**5. Run as a service** (systemd user unit).
```bash
cp deploy/health-relay.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now health-relay
loginctl enable-linger "$USER"                 # keep running after logout
curl -s http://127.0.0.1:8788/health/index.json
```

**6. Share it (optional).**
```bash
# Inside your tailnet only (recommended):
tailscale serve --bg --set-path /health http://127.0.0.1:8788/health
# Or on the public internet, with no auth:
tailscale funnel --bg --set-path /sleep.json http://127.0.0.1:8788/sleep.json
```

## Configuration

| Env var | Default | Meaning |
|---|---|---|
| `GOOGLE_HEALTH_TOKEN_PATH` | `~/.google-health-mcp/token.json` | OAuth token written by `auth.py` |
| `DATA_DIR` | `./data` | Where JSON files are written |
| `PORT` | `8788` | Port on `127.0.0.1` |
| `INTERVAL_MIN` | `30` | Poll interval in minutes |
| `TZ_OFFSET_MIN` | `330` | Local timezone offset in minutes (330 = IST, 0 = UTC, -300 = US Eastern) |

## Project layout

```
health_relay.py            poller + HTTP server + normalizer
ghealth.py                 minimal Google Health API client (token refresh, pagination)
auth.py                    one-time OAuth consent
deploy/health-relay.service systemd user unit
tests/                     unit tests (pytest)
AGENTS.md                  rules for AI coding agents
```

## Security

This serves **personal health data with no authentication**. Anyone who can reach the port or the proxy URL can read it.

- Prefer `tailscale serve` (tailnet only) over `funnel` (public internet).
- `token.json` holds a Google refresh token: keep it private and out of git (already in `.gitignore`).
- The server binds to `127.0.0.1`, answers GET only, and never publishes resource names or IDs.

See [SECURITY.md](SECURITY.md) for reporting vulnerabilities.

## Contributing

Issues and PRs are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). The one hard rule: **add fields, never rename or remove them**, because widgets and agents depend on them.

## Credits

The API client and auth flow are adapted from [google-health-mcp](https://github.com/jorgeschnura/google-health-mcp) by Jorge Schnura (MIT). See [LICENSE](LICENSE).

## License

[MIT](LICENSE)
