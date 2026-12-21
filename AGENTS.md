# Agent instructions: google-health-relay

Read `README.md` first for endpoints and setup. These are the rules for changing or deploying this repo.

## Hard rules

1. **Never commit secrets or health data.** `token.json`, `client_secret*.json` and anything under `data/` stay out of git (see `.gitignore`). Run `git status` before every commit. Never print token values.
2. **Ask the owner before changing what is public.** Adding, removing or changing a Tailscale Funnel/Serve path, or adding a new endpoint under an already-public prefix such as `/health`, makes health data public with no auth. Get a yes first.
3. **Don't break existing readers.** Keep every existing field name, type and meaning in `/sleep.json`, `/heart.json` and `/health/*.json`. Add fields; don't rename or remove them. A phone widget reads `/sleep.json` → `nights[].date/asleep/inBed/stages`.
4. **GET only.** The server has no auth. Don't add write endpoints, and don't log request contents.
5. **No IDs.** Never publish resource `name` fields (they contain the Google user ID) or record IDs.
6. **Keep the timing rules.** 30-minute poll, `?fresh=1` at most once a minute per endpoint, a failed poll keeps the last good data with `ok: false` and `error`.
7. **Dates:** local zone from `TZ_OFFSET_MIN`. Sleep is dated by its wake-up (end) day; everything else by its start or sample time.

## Before you ship a change

1. Run `pytest -q`, then dry-run what you touched: `.venv/bin/python health_relay.py once | heart | type <type>`.
2. If you touched sleep or heart code, compare old and new output for the existing fields (ignore `checkedAt`). They must be identical.
3. Restart and check every endpoint locally:
   ```bash
   systemctl --user restart health-relay
   for p in $(curl -s http://127.0.0.1:8788/health/index.json | python3 -c 'import json,sys;print(" ".join(json.load(sys.stdin)["endpoints"]))'); do
     curl -s -o /dev/null -w "%{http_code} $p\n" "http://127.0.0.1:8788$p"; done
   ```
4. If the endpoints are already published, check them over the public URL too.

## Google Health API notes

- Base `https://health.googleapis.com/v4/users/me/dataTypes/<kebab-type>/dataPoints`. The record key inside each data point is camelCase (`heart-rate` → `heartRate`).
- Int64 values arrive as strings and durations as `"985s"`. `health_relay.norm()` converts them.
- Server-side time filters (much faster than listing everything):
  - interval types: `<snake_type>.interval.civil_start_time >= "YYYY-MM-DD"`
  - sample types: `<snake_type>.sample_time.physical_time >= "YYYY-MM-DDTHH:MM:SSZ"`
  - daily types: `<snake_type>.date >= "YYYY-MM-DD"`
  - `sleep` accepts no filter; it is listed fully and filtered client-side.
- `floors` and `total-calories` return 400 for Fitbit accounts. Exercise summaries have average HR but no max, so max is computed from heart-rate samples.
- Raw heart rate is ~37k samples a day. Never refetch the whole window on every poll; `HeartRateCache` fetches only what is new.
