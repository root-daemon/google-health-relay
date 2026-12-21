"""One-time OAuth consent for the Google Health API. Writes token.json (holds a refresh token).

    python auth.py --client-secret ~/Downloads/client_secret.json
    python auth.py --client-secret ... --force    # re-consent; backs up the old token

Needs an OAuth client of type "Desktop app" in a Google Cloud project with the Google
Health API enabled. Adapted from google-health-mcp (jorgeschnura/google-health-mcp, MIT).
"""
import argparse
import json
import os
from pathlib import Path

os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")  # Google may reorder/add scopes

from google_auth_oauthlib.flow import InstalledAppFlow

# Read-only scopes. Restricted: the consent screen must list them.
SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
    "https://www.googleapis.com/auth/googlehealth.sleep.readonly",
    "https://www.googleapis.com/auth/googlehealth.health_metrics_and_measurements.readonly",
    "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly",
    "https://www.googleapis.com/auth/googlehealth.irn.readonly",
]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--client-secret", default=os.environ.get("GOOGLE_HEALTH_CLIENT_SECRET"),
                    help="OAuth client-secret JSON (or GOOGLE_HEALTH_CLIENT_SECRET)")
    ap.add_argument("--token-path", default=os.environ.get(
        "GOOGLE_HEALTH_TOKEN_PATH", "~/.google-health-mcp/token.json"))
    ap.add_argument("--port", type=int, default=8090, help="local callback port")
    ap.add_argument("--no-browser", action="store_true", help="print the URL instead of opening a browser")
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    if not a.client_secret or not os.path.isfile(os.path.expanduser(a.client_secret)):
        raise SystemExit("Pass --client-secret /path/to/client_secret.json (Desktop-app OAuth client).")

    dest = Path(os.path.expanduser(a.token_path))
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not a.force:
        raise SystemExit(f"Token already exists at {dest}. Use --force to re-consent.")
    if dest.exists():
        dest.replace(dest.with_suffix(".json.bak"))

    flow = InstalledAppFlow.from_client_secrets_file(os.path.expanduser(a.client_secret), scopes=SCOPES)
    c = flow.run_local_server(port=a.port, prompt="consent", open_browser=not a.no_browser)
    dest.write_text(json.dumps({
        "token": c.token, "refresh_token": c.refresh_token, "token_uri": c.token_uri,
        "client_id": c.client_id, "client_secret": c.client_secret,
        "scopes": list(c.scopes) if c.scopes else SCOPES,
        "expiry": c.expiry.isoformat() if c.expiry else None,
    }, indent=2), encoding="utf-8")
    os.chmod(dest, 0o600)
    print(f"Token saved to {dest}")


if __name__ == "__main__":
    main()
