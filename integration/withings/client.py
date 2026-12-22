"""
Low-level Withings OAuth2 client.

Everything that talks to Withings' auth endpoints lives here, so views stay thin.

Flow summary (see README / explanation):
  1. build_authorize_url()   -> user is sent to Withings to log in & consent
  2. Withings redirects back with ?code=...&state=...
  3. exchange_code()         -> trade the one-time code for access + refresh tokens
  4. refresh_tokens()        -> later, trade the refresh token for a fresh pair
"""
import hashlib
import hmac
import time
from urllib.parse import urlencode

import requests
from django.conf import settings

TIMEOUT = 15  # seconds; never call external APIs without a timeout


class WithingsError(Exception):
    """Raised when Withings returns a non-zero `status` or a bad HTTP response."""

    def __init__(self, message, status=None, payload=None):
        super().__init__(message)
        self.status = status
        self.payload = payload


# --------------------------------------------------------------------------
# Step 1: Authorization URL
# --------------------------------------------------------------------------
def build_authorize_url(state: str, demo: bool = False) -> str:
    """
    URL the user's browser is sent to. `state` is our anti-CSRF token.
    demo=True adds mode=demo, which logs in a Withings demo user with sample data.
    """
    params = {
        "response_type": "code",
        "client_id": settings.WITHINGS_CLIENT_ID,
        "scope": settings.WITHINGS_SCOPES,  # comma-separated
        "redirect_uri": settings.WITHINGS_REDIRECT_URI,
        "state": state,
    }
    if demo:
        params["mode"] = "demo"
    # safe="," keeps the scope commas readable; Withings accepts either form.
    return f"{settings.WITHINGS_AUTHORIZE_URL}?{urlencode(params, safe=',')}"


# --------------------------------------------------------------------------
# Request signing
# --------------------------------------------------------------------------
def sign(values: list[str], secret: str | None = None) -> str:
    """
    HMAC-SHA256 of the comma-joined `values`, keyed with the client secret.
    Returns a hex digest.

    Order matters and is dictated by Withings:
      getnonce     -> [action, client_id, timestamp]
      other calls  -> [action, client_id, nonce]
    """
    secret = secret or settings.WITHINGS_CLIENT_SECRET
    message = ",".join(values)
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def _post(path: str, data: dict, access_token: str | None = None) -> dict:
    """POST form-encoded data to Withings and unwrap the {status, body} envelope."""
    url = f"{settings.WITHINGS_API_BASE}{path}"
    try:
        headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
        resp = requests.post(url, data=data, headers=headers, timeout=TIMEOUT)
        resp.raise_for_status()
        payload = resp.json()
    except (requests.RequestException, ValueError) as exc:
        raise WithingsError(f"HTTP/JSON error calling {path}: {exc}") from exc

    # Withings always replies HTTP 200; real success is `status == 0`.
    if payload.get("status") != 0:
        raise WithingsError(
            f"Withings error on {path}: status={payload.get('status')} "
            f"error={payload.get('error')}",
            status=payload.get("status"),
            payload=payload,
        )
    # Some actions (revoke, notify subscribe/update/revoke) reply with just {"status": 0}.
    return payload.get("body", {})


def get_nonce() -> str:
    """
    A nonce ("number used once") is a single-use random value issued by Withings.
    Including it in a signature stops an attacker replaying a captured request.
    """
    action = "getnonce"
    timestamp = str(int(time.time()))
    body = _post(
        "/v2/signature",
        {
            "action": action,
            "client_id": settings.WITHINGS_CLIENT_ID,
            "timestamp": timestamp,
            "signature": sign([action, settings.WITHINGS_CLIENT_ID, timestamp]),
        },
    )
    return body["nonce"]


# --------------------------------------------------------------------------
# Steps 3 & 4: token exchange and refresh
# --------------------------------------------------------------------------
def _token_request(extra: dict) -> dict:
    action = "requesttoken"
    nonce = get_nonce()  # fresh nonce for every signed request
    data = {
        "action": action,
        "client_id": settings.WITHINGS_CLIENT_ID,
        "nonce": nonce,
        "signature": sign([action, settings.WITHINGS_CLIENT_ID, nonce]),
        **extra,
    }
    return _post("/v2/oauth2", data)


def exchange_code(code: str) -> dict:
    """
    Trade the authorization code for tokens. The code is valid for only
    ~30 seconds and is single-use, so call this immediately in the callback.

    Returns body: userid, access_token, refresh_token, scope, expires_in, token_type, csrf_token
    """
    return _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.WITHINGS_REDIRECT_URI,
        }
    )


def refresh_tokens(refresh_token: str) -> dict:
    """
    Trade a refresh token for a NEW access token AND a NEW refresh token.
    The caller must persist the new refresh token (the old one is retired).
    """
    return _token_request(
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
    )


# --------------------------------------------------------------------------
# Data API (all calls: POST + `Authorization: Bearer <access_token>`)
# --------------------------------------------------------------------------
MEASURE_TYPES = {
    1: ("Weight", "kg"), 5: ("Fat free mass", "kg"), 6: ("Fat ratio", "%"),
    8: ("Fat mass", "kg"), 9: ("Diastolic blood pressure", "mmHg"),
    10: ("Systolic blood pressure", "mmHg"), 11: ("Heart pulse", "bpm"),
    12: ("Temperature", "C"), 54: ("SpO2", "%"), 71: ("Body temperature", "C"),
    73: ("Skin temperature", "C"), 76: ("Muscle mass", "kg"), 77: ("Hydration", "kg"),
    88: ("Bone mass", "kg"), 91: ("Pulse wave velocity", "m/s"),
}
MAX_PAGES = 10  # safety cap on pagination loops


def real_value(measure: dict) -> float:
    """Withings sends numbers as integer `value` + power-of-ten `unit`: real = value * 10**unit."""
    return measure["value"] * 10 ** measure["unit"]


def _paginate(path: str, access_token: str, data: dict, list_key: str) -> list:
    """Follow Withings' `more` / `offset` pagination and collect `list_key` items."""
    items, offset = [], None
    for _ in range(MAX_PAGES):
        page = dict(data, **({"offset": offset} if offset else {}))
        body = _post(path, page, access_token)
        items.extend(body.get(list_key, []))
        if not body.get("more"):
            break
        offset = body.get("offset")
    return items


def get_measurements(access_token: str, start_ts: int, end_ts: int) -> list[dict]:
    """
    Weight, body composition, blood pressure, etc. (needs scope user.metrics).
    Returns flat rows: {date, grpid, device, readings: [(label, value, unit)]}, newest first.
    """
    groups = _paginate(
        "/measure",
        access_token,
        {"action": "getmeas", "startdate": start_ts, "enddate": end_ts, "category": 1},
        "measuregrps",
    )
    rows = []
    for g in groups:
        readings = []
        for m in g.get("measures", []):
            label, unit = MEASURE_TYPES.get(m["type"], (f"type {m['type']}", ""))
            readings.append((label, round(real_value(m), 2), unit))
        rows.append({"ts": g["date"], "grpid": g.get("grpid"), "readings": readings})
    return sorted(rows, key=lambda r: r["ts"], reverse=True)


def get_activity(access_token: str, start_ymd: str, end_ymd: str) -> list[dict]:
    """Daily steps/distance/calories (needs scope user.activity). Dates are YYYY-MM-DD."""
    items = _paginate(
        "/v2/measure",
        access_token,
        {"action": "getactivity", "startdateymd": start_ymd, "enddateymd": end_ymd},
        "activities",
    )
    return sorted(items, key=lambda a: a.get("date", ""), reverse=True)


def get_sleep_summary(access_token: str, start_ymd: str, end_ymd: str) -> list[dict]:
    """Nightly sleep summaries (needs scope user.activity)."""
    items = _paginate(
        "/v2/sleep",
        access_token,
        {"action": "getsummary", "startdateymd": start_ymd, "enddateymd": end_ymd},
        "series",
    )
    return sorted(items, key=lambda a: a.get("date", ""), reverse=True)


# --------------------------------------------------------------------------
# OAuth2: revoke
# --------------------------------------------------------------------------
def revoke_access(userid: str) -> dict:
    """
    Tell Withings to drop our access to this user. Invalidates the access and
    refresh tokens and automatically unsubscribes this user's notifications.
    Signed like requesttoken (nonce + HMAC); no bearer token is needed.
    """
    action = "revoke"
    nonce = get_nonce()
    return _post(
        "/v2/oauth2",
        {
            "action": action,
            "client_id": settings.WITHINGS_CLIENT_ID,
            "nonce": nonce,
            "signature": sign([action, settings.WITHINGS_CLIENT_ID, nonce]),
            "userid": userid,
        },
    )


# --------------------------------------------------------------------------
# More Measure v2 / Sleep v2 (scope user.activity)
# --------------------------------------------------------------------------
WORKOUT_CATEGORIES = {1: "Walk", 2: "Run", 6: "Bicycling", 7: "Swimming"}
WORKOUT_FIELDS = "calories,hr_average,hr_min,hr_max,steps,distance,elevation,pause_duration"
SLEEP_STATES = {0: "Awake", 1: "Light", 2: "Deep", 3: "REM", 4: "Manual", 5: "Unspecified"}
SLEEP_FIELDS = "hr,rr,snoring"


def get_workouts(access_token: str, start_ymd: str, end_ymd: str) -> list[dict]:
    """Workouts with duration, calories and HR (scope user.activity)."""
    items = _paginate(
        "/v2/measure",
        access_token,
        {"action": "getworkouts", "startdateymd": start_ymd, "enddateymd": end_ymd,
         "data_fields": WORKOUT_FIELDS},
        "series",
    )
    for w in items:
        w["category_label"] = WORKOUT_CATEGORIES.get(w.get("category"), f"Category {w.get('category')}")
    return sorted(items, key=lambda w: w.get("startdate", 0), reverse=True)


def get_intraday_activity(access_token: str, start_ts: int, end_ts: int) -> list[dict]:
    """
    Minute-level steps/calories/HR (scope user.activity). Withings limits the
    range to 24 hours. `series` is a dict keyed by unix timestamp -> flatten it.
    """
    body = _post(
        "/v2/measure",
        {"action": "getintradayactivity", "startdate": start_ts, "enddate": end_ts},
        access_token,
    )
    series = body.get("series") or {}
    rows = [dict(v, ts=int(k)) for k, v in series.items()]
    return sorted(rows, key=lambda r: r["ts"])


def get_sleep_detail(access_token: str, start_ts: int, end_ts: int) -> list[dict]:
    """
    Sleep stages plus overnight HR / breathing (scope user.activity).
    Withings only returns the first 24h after `startdate`.
    Each segment: {startdate, enddate, state, hr: {ts: v}, rr: {ts: v}, snoring: {ts: v}}.
    """
    body = _post(
        "/v2/sleep",
        {"action": "get", "startdate": start_ts, "enddate": end_ts, "data_fields": SLEEP_FIELDS},
        access_token,
    )
    segments = body.get("series", [])
    for seg in segments:
        seg["state_label"] = SLEEP_STATES.get(seg.get("state"), f"State {seg.get('state')}")
    return sorted(segments, key=lambda s: s.get("startdate", 0))


# --------------------------------------------------------------------------
# Heart v2 (ECG) and Stetho v2 (scope user.metrics)
# The raw signals may need Withings' Advanced Biomarkers plan; callers should
# expect a WithingsError or an empty list on a free app.
# --------------------------------------------------------------------------
def list_heart_recordings(access_token: str, start_ts: int, end_ts: int) -> list[dict]:
    items = _paginate(
        "/v2/heart",
        access_token,
        {"action": "list", "startdate": start_ts, "enddate": end_ts},
        "series",
    )
    return sorted(items, key=lambda r: r.get("timestamp", 0), reverse=True)


def get_heart_signal(access_token: str, signalid: int) -> dict:
    """Full ECG waveform: {signal: [...], sampling_frequency, wearposition}."""
    return _post("/v2/heart", {"action": "get", "signalid": signalid}, access_token)


def list_stetho_recordings(access_token: str, start_ts: int, end_ts: int) -> list[dict]:
    items = _paginate(
        "/v2/stetho",
        access_token,
        {"action": "list", "startdate": start_ts, "enddate": end_ts},
        "series",
    )
    return sorted(items, key=lambda r: r.get("timestamp", 0), reverse=True)


def get_stetho_signal(access_token: str, signalid: int) -> dict:
    """Full stethoscope waveform: {signal: [...], sampling_frequency, ...}."""
    return _post("/v2/stetho", {"action": "get", "signalid": signalid}, access_token)


# --------------------------------------------------------------------------
# User v2 (scope user.info; goals also user.metrics)
# --------------------------------------------------------------------------
def get_user_info(access_token: str) -> dict:
    return _post("/v2/user", {"action": "get"}, access_token)


def get_devices(access_token: str) -> list[dict]:
    """Linked devices: model, battery, timezone, last sync."""
    return _post("/v2/user", {"action": "getdevice"}, access_token).get("devices", [])


def get_goals(access_token: str) -> dict:
    """Step / sleep / weight goals."""
    goals = _post("/v2/user", {"action": "getgoals"}, access_token).get("goals")
    # Withings sends [] instead of {} when the user has no goals.
    return goals if isinstance(goals, dict) else {}


# --------------------------------------------------------------------------
# Notify: subscribe / get / list / update / revoke
# --------------------------------------------------------------------------
def subscribe(access_token: str, callback_url: str, appli: int, comment: str = "prototype") -> dict:
    """Ask Withings to POST to callback_url when new data of category `appli` arrives."""
    return _post(
        "/notify",
        {"action": "subscribe", "callbackurl": callback_url, "appli": appli, "comment": comment},
        access_token,
    )


def list_subscriptions(access_token: str, appli: int | None = None) -> list[dict]:
    """Active subscriptions: [{appli, callbackurl, expires, comment}]."""
    data = {"action": "list"}
    if appli is not None:
        data["appli"] = appli
    return _post("/notify", data, access_token).get("profiles", [])


def get_subscription(access_token: str, callback_url: str, appli: int) -> dict:
    """Details of one subscription (raises WithingsError if it doesn't exist)."""
    return _post(
        "/notify",
        {"action": "get", "callbackurl": callback_url, "appli": appli},
        access_token,
    )


def update_subscription(access_token: str, callback_url: str, appli: int,
                        new_callback_url: str | None = None, comment: str | None = None) -> dict:
    """Change a subscription's URL and/or comment."""
    data = {"action": "update", "callbackurl": callback_url, "appli": appli, "new_appli": appli}
    if new_callback_url:
        data["new_callbackurl"] = new_callback_url
    if comment is not None:
        data["comment"] = comment
    return _post("/notify", data, access_token)


def revoke_subscription(access_token: str, callback_url: str, appli: int) -> dict:
    """Cancel one subscription."""
    return _post(
        "/notify",
        {"action": "revoke", "callbackurl": callback_url, "appli": appli},
        access_token,
    )
