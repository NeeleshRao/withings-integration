import secrets
from zoneinfo import ZoneInfo
from datetime import datetime, timedelta, timezone as dt_timezone
from urllib.parse import urlparse

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .models import WithingsConnection, WithingsNotification
from .withings import client
from .withings.client import WithingsError

SESSION_STATE_KEY = "withings_oauth_state"
TOKEN_HELP = ("Your Withings session has expired or was revoked ({exc}). "
              "Click Disconnect, then connect again.")


@login_required
def home(request):
    """
    Dashboard. Also doubles as the OAuth callback: the redirect URI registered
    with Withings is the site root, so Withings lands here with ?code=&state=.
    """
    if "code" in request.GET or "error" in request.GET:
        return withings_callback(request)

    connection = WithingsConnection.objects.filter(user=request.user).first()
    return render(
        request,
        "integration/home.html",
        {
            "connection": connection,
            "configured": bool(settings.WITHINGS_CLIENT_ID and settings.WITHINGS_CLIENT_SECRET),
        },
    )


@login_required
def withings_connect(request):
    """
    Step 1: create a random `state`, remember it, send the user to Withings.
    /withings/connect/?demo=1 uses Withings' demo user (no account/device needed).
    """
    state = secrets.token_urlsafe(32)
    request.session[SESSION_STATE_KEY] = state
    return redirect(client.build_authorize_url(state, demo=request.GET.get("demo") == "1"))


@login_required
def withings_callback(request):
    """Steps 2-3: validate `state`, exchange `code` for tokens, save them."""
    expected = request.session.pop(SESSION_STATE_KEY, None)
    received = request.GET.get("state", "")

    # Constant-time comparison; also rejects a missing/expired session state.
    if not expected or not secrets.compare_digest(expected, received):
        messages.error(request, "Invalid OAuth state - possible CSRF or expired session. Try again.")
        return redirect("home")

    if "error" in request.GET:  # e.g. user clicked "Deny"
        messages.error(request, f"Withings authorization failed: {request.GET['error']}")
        return redirect("home")

    code = request.GET.get("code")
    if not code:
        messages.error(request, "No authorization code returned by Withings.")
        return redirect("home")

    try:
        body = client.exchange_code(code)
    except WithingsError as exc:
        messages.error(request, f"Token exchange failed: {exc}")
        return redirect("home")

    connection = WithingsConnection.objects.filter(user=request.user).first() \
        or WithingsConnection(user=request.user)
    connection.update_from_token_body(body)  # fills every field and saves
    messages.success(request, f"Connected to Withings (user id {connection.withings_user_id}).")
    return redirect("home")


@login_required
@require_POST
def withings_refresh(request):
    """Manually refresh tokens, to demonstrate the refresh flow."""
    connection = WithingsConnection.objects.filter(user=request.user).first()
    if not connection:
        messages.error(request, "No Withings connection to refresh.")
        return redirect("home")
    try:
        body = client.refresh_tokens(connection.refresh_token)
    except WithingsError as exc:
        messages.error(request, f"Refresh failed: {exc}")
        return redirect("home")
    connection.update_from_token_body(body)
    messages.success(request, "Tokens refreshed.")
    return redirect("home")


@login_required
@require_POST
def withings_disconnect(request):
    """Revoke our access on Withings' side (also drops its subscriptions), then forget tokens locally."""
    connection = WithingsConnection.objects.filter(user=request.user).first()
    if connection:
        try:
            client.revoke_access(connection.withings_user_id)
            messages.info(request, "Access revoked on Withings and disconnected.")
        except WithingsError as exc:
            messages.warning(request, f"Disconnected locally, but Withings revoke failed: {exc}")
        connection.delete()
    else:
        messages.info(request, "Disconnected.")
    return redirect("home")


ROW_LIMIT = 200  # max rows rendered per table
RANGE_SECTIONS = ("measurements", "activity", "sleep", "workouts", "heart", "stetho")

SUBSCRIBE_APPLIS = {1: "Weight & body composition", 4: "Blood pressure & heart rate",
                    16: "Activity", 44: "Sleep", 54: "ECG", 61: "Stethoscope"}
APPLI_LABELS = {**SUBSCRIBE_APPLIS, 2: "Temperature", 50: "Bed in", 51: "Bed out", 52: "Inflate done"}
SIGNAL_LIMIT = 5000  # max samples drawn in a waveform chart


def _webhook_url() -> str:
    """Public https URL Withings will call. Same origin as the OAuth redirect (the ngrok domain)."""
    parts = urlparse(settings.WITHINGS_REDIRECT_URI)
    url = f"{parts.scheme}://{parts.netloc}{reverse('withings_webhook')}"
    if settings.WITHINGS_WEBHOOK_TOKEN:
        url += f"?token={settings.WITHINGS_WEBHOOK_TOKEN}"
    return url


@login_required
def withings_data(request):
    """Pull the user's data straight from Withings for the last N days."""
    connection = WithingsConnection.objects.filter(user=request.user).first()
    if not connection:
        messages.error(request, "Connect Withings first.")
        return redirect("home")

    # Date range: ?start=YYYY-MM-DD&end=YYYY-MM-DD. Default = last 90 days.
    def parse_day(key):
        try:
            return datetime.strptime(request.GET[key], "%Y-%m-%d").replace(tzinfo=dt_timezone.utc)
        except (KeyError, ValueError):
            return None

    explicit = "start" in request.GET or "end" in request.GET
    now = datetime.now(dt_timezone.utc)
    end = parse_day("end") or now
    start = parse_day("start") or (end - timedelta(days=90))
    if end < start:
        start, end = end, start

    ctx = {"connection": connection, "errors": {}, "fell_back": False}
    try:
        token = connection.get_valid_access_token()  # refreshes if expired
    except WithingsError as exc:
        messages.error(request, TOKEN_HELP.format(exc=exc))
        return redirect("home")

    def fetch_all(start, end):
        """Each section is fetched independently so one failure doesn't blank the page."""
        out = {"errors": {}}
        s_ymd, e_ymd = start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d")
        fetchers = {
            "measurements": lambda: client.get_measurements(token, int(start.timestamp()), int(end.timestamp())),
            "activity": lambda: client.get_activity(token, s_ymd, e_ymd),
            "sleep": lambda: client.get_sleep_summary(token, s_ymd, e_ymd),
            "workouts": lambda: client.get_workouts(token, s_ymd, e_ymd),
            "heart": lambda: client.list_heart_recordings(token, int(start.timestamp()), int(end.timestamp())),
            "stetho": lambda: client.list_stetho_recordings(token, int(start.timestamp()), int(end.timestamp())),
        }
        for key, fn in fetchers.items():
            try:
                out[key] = fn()
            except WithingsError as exc:
                out[key] = []
                out["errors"][key] = str(exc)
        return out

    result = fetch_all(start, end)
    empty = not any(result[k] for k in RANGE_SECTIONS)
    if empty and not result["errors"] and not explicit:
        # Nothing recent (e.g. the Withings demo user has fixed historical data):
        # fall back to everything so the page isn't blank.
        start = datetime(2009, 1, 1, tzinfo=dt_timezone.utc)  # Withings founded 2008
        result = fetch_all(start, now)
        ctx["fell_back"] = True
        end = now
    ctx.update(result)
    ctx["start"], ctx["end"] = start.date(), end.date()

    for row in ctx["sleep"]:
        d = row.get("data", {})
        mins = lambda k: round(d[k] / 60) if d.get(k) is not None else None
        row["summary"] = {"asleep": mins("total_sleep_time"), "in_bed": mins("total_timeinbed"),
                          "deep": mins("deepsleepduration"), "light": mins("lightsleepduration"),
                          "rem": mins("remsleepduration"), "score": d.get("sleep_score")}

    ctx["counts"] = {k: len(ctx[k]) for k in RANGE_SECTIONS}
    for k in RANGE_SECTIONS:
        ctx[k] = ctx[k][:ROW_LIMIT]  # keep the page light; counts show the real totals
    ctx["row_limit"] = ROW_LIMIT

    for row in ctx["measurements"]:
        row["when"] = datetime.fromtimestamp(row["ts"], dt_timezone.utc)
    for w in ctx["workouts"]:
        w["start_dt"] = datetime.fromtimestamp(w.get("startdate", 0), dt_timezone.utc)
        w["minutes"] = round((w.get("enddate", 0) - w.get("startdate", 0)) / 60)
        w["d"] = w.get("data") or {}
    for r in ctx["heart"] + ctx["stetho"]:
        r["when"] = datetime.fromtimestamp(r.get("timestamp", 0), dt_timezone.utc)
        r["afib_label"] = {0: "Normal", 1: "AFib", 2: "Inconclusive"}.get(
            (r.get("ecg") or {}).get("afib", r.get("afib")), "-")

    # Account-level sections (no date range). Each is independent, like fetch_all.
    for key, fn in {
        "devices": lambda: client.get_devices(token),
        "goals": lambda: client.get_goals(token),
        "subscriptions": lambda: client.list_subscriptions(token),
    }.items():
        try:
            ctx[key] = fn()
        except WithingsError as exc:
            ctx[key] = [] if key != "goals" else {}
            ctx["errors"][key] = str(exc)
    for d in ctx["devices"]:
        if d.get("last_session_date"):
            d["last_sync"] = datetime.fromtimestamp(d["last_session_date"], dt_timezone.utc)
    for sub in ctx["subscriptions"]:
        sub["label"] = APPLI_LABELS.get(sub.get("appli"), f"appli {sub.get('appli')}")
        sub["url_shown"] = (sub.get("callbackurl") or "").split("?")[0]
        if sub.get("expires"):
            sub["expires_dt"] = datetime.fromtimestamp(sub["expires"], dt_timezone.utc)
    ctx["goals_rows"] = _goal_rows(ctx["goals"])
    ctx["notifications"] = WithingsNotification.objects.filter(
        userid=connection.withings_user_id)[:10]
    ctx["subscribe_applis"] = SUBSCRIBE_APPLIS
    ctx["webhook_url_shown"] = _webhook_url().split("?")[0]
    return render(request, "integration/data.html", ctx)


@login_required
@require_POST
def withings_subscribe(request):
    """Register our webhook with Withings for each data category."""
    connection = WithingsConnection.objects.filter(user=request.user).first()
    if not connection:
        return redirect("home")
    try:
        token = connection.get_valid_access_token()
    except WithingsError as exc:
        messages.error(request, f"Token problem: {exc}")
        return redirect("withings_data")
    for appli, label in SUBSCRIBE_APPLIS.items():
        try:
            client.subscribe(token, _webhook_url(), appli)
            messages.success(request, f"Subscribed to {label} (appli {appli}).")
        except WithingsError as exc:
            messages.error(request, f"Subscribe to {label} failed: {exc}")
    return redirect("withings_data")


@csrf_exempt  # Withings can't send a Django CSRF token; we authenticate with ?token= instead
def withings_webhook(request):
    """
    Receives Withings notifications. Rules from the docs:
    - Withings first sends HEAD to check the URL is reachable -> must return 2xx.
    - Then POSTs form-encoded userid/appli/startdate/enddate; reply 2xx within seconds,
      or Withings retries. So we only record the event here and do no slow work.
    """
    expected = settings.WITHINGS_WEBHOOK_TOKEN
    if expected and not secrets.compare_digest(request.GET.get("token", ""), expected):
        return HttpResponse(status=403)

    if request.method == "POST":
        def as_int(key):
            try:
                return int(request.POST[key])
            except (KeyError, ValueError):
                return None

        appli = as_int("appli")
        userid = request.POST.get("userid", "")
        if appli is not None and userid:
            WithingsNotification.objects.create(
                userid=userid, appli=appli,
                startdate=as_int("startdate"), enddate=as_int("enddate"),
                raw=request.POST.dict(),
            )
    return HttpResponse("ok", status=200)  # HEAD/GET/POST all get 200



# --------------------------------------------------------------------------
# Notify management: cancel / re-point existing subscriptions
# --------------------------------------------------------------------------
@login_required
@require_POST
def withings_unsubscribe(request):
    """Cancel every subscription of one category (Notify revoke)."""
    connection = WithingsConnection.objects.filter(user=request.user).first()
    appli = _int_or_none(request.POST.get("appli"))
    if not connection or appli is None:
        return redirect("withings_data")
    try:
        token = connection.get_valid_access_token()
        subs = client.list_subscriptions(token, appli)
        for sub in subs:
            client.revoke_subscription(token, sub["callbackurl"], appli)
        messages.success(request, f"Cancelled {len(subs)} subscription(s) for appli {appli}.")
    except WithingsError as exc:
        messages.error(request, f"Unsubscribe failed: {exc}")
    return redirect("withings_data")


@login_required
@require_POST
def withings_update_subscription(request):
    """Point a subscription at the current webhook URL (handy when the ngrok URL changed), then verify it."""
    connection = WithingsConnection.objects.filter(user=request.user).first()
    appli = _int_or_none(request.POST.get("appli"))
    if not connection or appli is None:
        return redirect("withings_data")
    new_url = _webhook_url()
    try:
        token = connection.get_valid_access_token()
        for sub in client.list_subscriptions(token, appli):
            if sub["callbackurl"] != new_url:
                client.update_subscription(token, sub["callbackurl"], appli,
                                           new_callback_url=new_url, comment=sub.get("comment") or "prototype")
        client.get_subscription(token, new_url, appli)  # raises if it isn't registered now
        messages.success(request, f"Subscription for appli {appli} now points at the current webhook URL.")
    except WithingsError as exc:
        messages.error(request, f"Update failed: {exc}")
    return redirect("withings_data")


# --------------------------------------------------------------------------
# Detail pages: intraday activity, sleep stages, ECG / stethoscope waveforms
# --------------------------------------------------------------------------
def _int_or_none(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _goal_rows(goals) -> list[tuple[str, str]]:
    rows = []
    if not isinstance(goals, dict):
        return rows
    if goals.get("steps") is not None:
        rows.append(("Daily steps", str(goals["steps"])))
    if goals.get("sleep") is not None:
        rows.append(("Sleep (hours)", str(round(goals["sleep"] / 3600, 1))))
    w = goals.get("weight")
    if isinstance(w, dict) and "value" in w:
        rows.append(("Target weight (kg)", str(round(client.real_value(w), 1))))
    return rows


def _token_or_redirect(request):
    """(token, None) on success, (None, redirect-response) otherwise."""
    connection = WithingsConnection.objects.filter(user=request.user).first()
    if not connection:
        messages.error(request, "Connect Withings first.")
        return None, redirect("home")
    try:
        return connection.get_valid_access_token(), None
    except WithingsError as exc:
        messages.error(request, TOKEN_HELP.format(exc=exc))
        return None, redirect("home")


def _polyline(values, width=800, height=160) -> str:
    """SVG points for a waveform, downsampled to SIGNAL_LIMIT samples."""
    values = [v for v in values if isinstance(v, (int, float))]
    if len(values) < 2:
        return ""
    step = max(1, len(values) // SIGNAL_LIMIT)
    values = values[::step]
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1
    last = len(values) - 1
    return " ".join(
        f"{i * width / last:.1f},{height - (v - lo) * height / span:.1f}" for i, v in enumerate(values)
    )


def _detail(request, **ctx):
    ctx.setdefault("columns", [])
    ctx.setdefault("rows", [])
    return render(request, "integration/detail.html", ctx)


def _day_window(request):
    """(start_ts, end_ts, date_str) for ?date=YYYY-MM-DD[&tz=Europe/Paris]; None if invalid."""
    try:
        tz = ZoneInfo(request.GET.get("tz") or "UTC")
        day = datetime.strptime(request.GET["date"], "%Y-%m-%d").replace(tzinfo=tz)
    except (KeyError, ValueError):  # ZoneInfoNotFoundError is a KeyError
        return None
    start = int(day.timestamp())
    return start, start + 86400 - 1, request.GET["date"]


@login_required
def withings_intraday(request):
    """Minute-by-minute activity for one day (getintradayactivity; Withings caps the range at 24h)."""
    window = _day_window(request)
    if not window:
        return HttpResponseBadRequest("Use ?date=YYYY-MM-DD")
    token, bad = _token_or_redirect(request)
    if bad:
        return bad
    start, end, day = window
    error, rows = None, []
    try:
        rows = client.get_intraday_activity(token, start, end)
    except WithingsError as exc:
        error = str(exc)
    cols = ["steps", "calories", "distance", "heart_rate", "duration", "elevation"]
    table = [[datetime.fromtimestamp(r["ts"], dt_timezone.utc).strftime("%H:%M")]
             + [r.get(c, "") for c in cols] for r in rows[:500]]
    hr = [r["heart_rate"] for r in rows if "heart_rate" in r]
    return _detail(
        request, title=f"Intraday activity - {day}", error=error,
        note=f"{len(rows)} samples (showing up to 500). Times in UTC.",
        columns=["Time"] + cols, rows=table,
        chart=_polyline(hr), chart_label="Heart rate (bpm)" if hr else "",
    )


@login_required
def withings_sleep_detail(request):
    """Sleep stages + overnight HR/breathing for the window ?start=<ts>&end=<ts> (Sleep v2 get)."""
    start, end = _int_or_none(request.GET.get("start")), _int_or_none(request.GET.get("end"))
    if start is None or end is None:
        return HttpResponseBadRequest("Use ?start=<unix ts>&end=<unix ts>")
    token, bad = _token_or_redirect(request)
    if bad:
        return bad
    error, segs = None, []
    try:
        segs = client.get_sleep_detail(token, start, end)
    except WithingsError as exc:
        error = str(exc)

    def avg(d):
        vals = [v for v in (d or {}).values() if isinstance(v, (int, float))]
        return round(sum(vals) / len(vals), 1) if vals else ""

    table = [[datetime.fromtimestamp(g["startdate"], dt_timezone.utc).strftime("%Y-%m-%d %H:%M"),
              datetime.fromtimestamp(g["enddate"], dt_timezone.utc).strftime("%H:%M"),
              g["state_label"], round((g["enddate"] - g["startdate"]) / 60),
              avg(g.get("hr")), avg(g.get("rr"))] for g in segs]
    hr_points = [v for g in segs for _, v in sorted((g.get("hr") or {}).items(), key=lambda kv: int(kv[0]))]
    return _detail(
        request, title="Sleep stages & overnight vitals", error=error,
        note=f"{len(segs)} segments. Times in UTC.",
        columns=["Start", "End", "Stage", "Minutes", "Avg HR", "Avg breathing"], rows=table,
        chart=_polyline(hr_points), chart_label="Heart rate (bpm)" if hr_points else "",
    )


def _signal_page(request, kind):
    signalid = _int_or_none(request.GET.get("signalid"))
    if signalid is None:
        return HttpResponseBadRequest("Use ?signalid=<id>")
    token, bad = _token_or_redirect(request)
    if bad:
        return bad
    fetch = client.get_heart_signal if kind == "ECG" else client.get_stetho_signal
    error, body = None, {}
    try:
        body = fetch(token, signalid)
    except WithingsError as exc:
        error = str(exc)
    signal = body.get("signal") if isinstance(body.get("signal"), list) else []
    meta = [(k, v) for k, v in body.items() if k != "signal"] + [("samples", len(signal))]
    return _detail(
        request, title=f"{kind} recording {signalid}", error=error, meta=meta,
        chart=_polyline(signal), chart_label=f"{kind} signal",
    )


@login_required
def withings_heart_signal(request):
    return _signal_page(request, "ECG")


@login_required
def withings_stetho_signal(request):
    return _signal_page(request, "Stethoscope")
