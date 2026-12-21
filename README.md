# google-health-relay

Serves your Google Health (Fitbit / Wear OS) data as small JSON files on `127.0.0.1`, refreshed every 30 minutes. Phone widgets, dashboards and agents read the JSON instead of calling the Google API themselves.

- Read-only OAuth token, GET-only server, no auth of its own. Put it behind Tailscale Funnel, Tailscale Serve (tailnet only) or another reverse proxy.
- All dates and times are local (default IST, `+05:30`). Sleep is dated by the **wake-up** day.
- No resource names or IDs are published.

## Endpoints

| Path | What |
|---|---|
| `/sleep.json` | Last 7 nights: `date`, `asleep`, `inBed`, `stages` (minutes), `start`, `end`, `efficiency` (asleep ÷ inBed, derived), `awakePeriods`, `segments`, `shortAwakenings`, `summary`, `metadata`, `naps` |
| `/heart.json` | Last 7 days: `restingHr`, plus each exercise session's `start`, `end`, `avgHr`, `maxHr` |
| `/health/index.json` | List of all endpoints |
| `/health/<type>.json` | Every record of one data type, grouped by day: `{"type", "windowDays", "days": [{"date", "records": [...]}], "ok", "checkedAt"}` |
| `/health/heart-rate.json` | Raw heart rate, compact: `"days": [{"date", "samples": [["HH:MM:SS", bpm], ...]}]` (~4 MB a week) |

`<type>` is one of: `steps`, `distance`, `exercise`, `active-minutes`, `sedentary-period`, `activity-level`, `active-zone-minutes`, `active-energy-burned`, `time-in-heart-rate-zone`, `heart-rate`, `heart-rate-variability`, `oxygen-saturation`, `respiratory-rate-sleep-summary`, `weight`, `vo2-max`, `daily-resting-heart-rate`, `daily-heart-rate-variability`, `daily-oxygen-saturation`, `daily-respiratory-rate`, `daily-sleep-temperature-derivations`, `daily-vo2-max`, `irregular-rhythm-notification`.

Windows are 7 days, except `weight`, `vo2-max` and `irregular-rhythm-notification` (90 days, since they are sparse). Every file has `ok`, `checkedAt` (UTC) and, on failure, `error`; a failed poll keeps the last good data.

**Refresh:** every 30 min. Add `?fresh=1` to force a refresh, at most once a minute per endpoint. Raw heart rate is cached and only new samples are fetched (a full week takes ~2 min on first start, ~3 s after).

## Setup (about 20 min)

1. **Google Cloud:** in a project with the Google Health API enabled, create an OAuth client of type *Desktop app* and add the read-only Google Health scopes to the consent screen. Download the client-secret JSON.
2. **Install:**
   ```bash
   git clone https://github.com/<you>/google-health-relay ~/google-health-relay
   cd ~/google-health-relay
   python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # or: uv venv && uv pip install -r requirements.txt
   ```
3. **Consent (once):** on a machine with a browser, or add `--no-browser` and open the printed URL:
   ```bash
   .venv/bin/python auth.py --client-secret ~/Downloads/client_secret.json
   ```
   This writes `~/.google-health-mcp/token.json` (mode 600). Keep it private.
4. **Dry run:**
   ```bash
   .venv/bin/python health_relay.py once          # sleep
   .venv/bin/python health_relay.py type steps    # any type
   ```
5. **Run as a service:**
   ```bash
   cp deploy/health-relay.service ~/.config/systemd/user/
   systemctl --user daemon-reload && systemctl --user enable --now health-relay
   curl -s http://127.0.0.1:8788/health/index.json
   ```
6. **Publish (optional, makes data public):**
   ```bash
   tailscale funnel --bg --set-path /sleep.json http://127.0.0.1:8788/sleep.json
   tailscale funnel --bg --set-path /heart.json http://127.0.0.1:8788/heart.json
   tailscale funnel --bg --set-path /health     http://127.0.0.1:8788/health
   ```
   Use `tailscale serve` instead of `funnel` to keep it inside your tailnet.

## Configuration (env vars)

| Var | Default | |
|---|---|---|
| `GOOGLE_HEALTH_TOKEN_PATH` | `~/.google-health-mcp/token.json` | OAuth token from `auth.py` |
| `DATA_DIR` | `./data` | Where the JSON files are written |
| `PORT` | `8788` | Listens on `127.0.0.1` only |
| `INTERVAL_MIN` | `30` | Poll interval |
| `TZ_OFFSET_MIN` | `330` | Local zone offset in minutes (330 = IST) |

## Files

- `health_relay.py`: poller and HTTP server
- `ghealth.py`: minimal Google Health API client (token refresh, paginated list, helpers)
- `auth.py`: one-time OAuth consent
- `deploy/health-relay.service`: systemd user unit
- `AGENTS.md`: rules for coding agents working on this repo

Credits: the API client and auth flow are adapted from [google-health-mcp](https://github.com/jorgeschnura/google-health-mcp) (MIT).
