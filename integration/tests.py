import hashlib
import hmac
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from .models import WithingsConnection
from .withings import client

CFG = dict(
    WITHINGS_CLIENT_ID="cid",
    WITHINGS_CLIENT_SECRET="secret",
    WITHINGS_REDIRECT_URI="https://example.ngrok-free.dev/",
)


@override_settings(**CFG)
class ClientTests(TestCase):
    def test_sign_is_hmac_sha256_of_comma_joined_values(self):
        expected = hmac.new(b"secret", b"requesttoken,cid,N1", hashlib.sha256).hexdigest()
        self.assertEqual(client.sign(["requesttoken", "cid", "N1"]), expected)

    def test_authorize_url(self):
        url = urlparse(client.build_authorize_url("abc"))
        q = parse_qs(url.query)
        self.assertEqual(url.netloc, "account.withings.com")
        self.assertEqual(q["response_type"], ["code"])
        self.assertEqual(q["client_id"], ["cid"])
        self.assertEqual(q["state"], ["abc"])
        self.assertEqual(q["redirect_uri"], ["https://example.ngrok-free.dev/"])

    def test_authorize_url_demo_mode(self):
        q = parse_qs(urlparse(client.build_authorize_url("abc", demo=True)).query)
        self.assertEqual(q["mode"], ["demo"])
        q = parse_qs(urlparse(client.build_authorize_url("abc")).query)
        self.assertNotIn("mode", q)

    def test_error_status_raises(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"status": 503, "error": "invalid code"}
        with mock.patch.object(client.requests, "post", return_value=resp):
            with self.assertRaises(client.WithingsError):
                client._post("/v2/oauth2", {})


@override_settings(**CFG)
class FlowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("u", password="p")
        self.client.force_login(self.user)

    def test_connect_sets_state_and_redirects(self):
        r = self.client.get("/withings/connect/")
        self.assertEqual(r.status_code, 302)
        state = self.client.session["withings_oauth_state"]
        self.assertIn(f"state={state}", r["Location"])

    def test_callback_rejects_bad_state(self):
        self.client.get("/withings/connect/")
        r = self.client.get("/", {"code": "x", "state": "wrong"})
        self.assertEqual(r.status_code, 302)
        self.assertFalse(WithingsConnection.objects.exists())

    def test_callback_saves_tokens(self):
        self.client.get("/withings/connect/")
        state = self.client.session["withings_oauth_state"]
        body = {"userid": 42, "access_token": "A", "refresh_token": "R",
                "scope": "user.info", "expires_in": 10800, "token_type": "Bearer"}
        with mock.patch.object(client, "exchange_code", return_value=body):
            self.client.get("/", {"code": "c", "state": state})
        conn = WithingsConnection.objects.get(user=self.user)
        self.assertEqual((conn.access_token, conn.refresh_token), ("A", "R"))
        self.assertFalse(conn.is_expired)

    def test_refresh_replaces_refresh_token(self):
        body = {"userid": 42, "access_token": "A", "refresh_token": "R",
                "scope": "s", "expires_in": 10800}
        conn = WithingsConnection(user=self.user)
        conn.update_from_token_body(body)
        new = dict(body, access_token="A2", refresh_token="R2")
        with mock.patch.object(client, "refresh_tokens", return_value=new):
            self.client.post("/withings/refresh/")
        conn.refresh_from_db()
        self.assertEqual((conn.access_token, conn.refresh_token), ("A2", "R2"))


@override_settings(**CFG, WITHINGS_WEBHOOK_TOKEN="tok")
class DataTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("u", password="p")
        self.client.force_login(self.user)
        WithingsConnection(user=self.user).update_from_token_body(
            {"userid": 42, "access_token": "A", "refresh_token": "R", "scope": "s", "expires_in": 10800})

    def test_real_value_applies_power_of_ten(self):
        self.assertAlmostEqual(client.real_value({"value": 70500, "unit": -3}), 70.5)

    def test_data_view_decodes_measurements(self):
        meas = {"measuregrps": [{"grpid": 1, "date": 1700000000,
                                 "measures": [{"value": 70500, "unit": -3, "type": 1}]}]}
        def fake(path, data, access_token=None):
            return meas if path == "/measure" else {}
        with mock.patch.object(client, "_post", side_effect=fake):
            r = self.client.get("/withings/data/")
        self.assertContains(r, "Weight")
        self.assertContains(r, "70.5")

    def test_webhook_head_and_token(self):
        self.assertEqual(self.client.head("/withings/webhook/?token=tok").status_code, 200)
        self.assertEqual(self.client.post("/withings/webhook/", {"userid": "42", "appli": "1"}).status_code, 403)

    def test_webhook_records_post(self):
        r = self.client.post("/withings/webhook/?token=tok",
                             {"userid": "42", "appli": "1", "startdate": "1", "enddate": "2"})
        self.assertEqual(r.status_code, 200)
        from .models import WithingsNotification
        self.assertEqual(WithingsNotification.objects.get().appli, 1)


@override_settings(**CFG, WITHINGS_WEBHOOK_TOKEN="tok")
class ExtendedApiTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user("u", password="p")
        self.client.force_login(self.user)
        WithingsConnection(user=self.user).update_from_token_body(
            {"userid": 42, "access_token": "A", "refresh_token": "R", "scope": "s", "expires_in": 10800})

    def _post_spy(self, responses=None):
        """Patch client._post, record (path, data) calls, answer from `responses[(path, action)]`."""
        calls = []
        def fake(path, data, access_token=None):
            calls.append((path, data))
            return (responses or {}).get((path, data.get("action")), {})
        return calls, mock.patch.object(client, "_post", side_effect=fake)

    def test_missing_body_is_empty_dict(self):
        resp = mock.Mock(status_code=200)
        resp.json.return_value = {"status": 0}
        with mock.patch.object(client.requests, "post", return_value=resp):
            self.assertEqual(client._post("/notify", {}), {})

    def test_revoke_access_is_signed(self):
        calls, patch = self._post_spy({("/v2/signature", "getnonce"): {"nonce": "N"}})
        with patch:
            client.revoke_access("42")
        path, data = calls[-1]
        self.assertEqual((path, data["action"], data["userid"], data["nonce"]), ("/v2/oauth2", "revoke", "42", "N"))
        self.assertEqual(data["signature"], client.sign(["revoke", "cid", "N"]))

    def test_disconnect_revokes_then_deletes(self):
        with mock.patch.object(client, "revoke_access") as rev:
            self.client.post("/withings/disconnect/")
        rev.assert_called_once_with("42")
        self.assertFalse(WithingsConnection.objects.exists())

    def test_disconnect_still_deletes_when_revoke_fails(self):
        with mock.patch.object(client, "revoke_access", side_effect=client.WithingsError("boom")):
            self.client.post("/withings/disconnect/")
        self.assertFalse(WithingsConnection.objects.exists())

    def test_intraday_flattens_series(self):
        calls, patch = self._post_spy({("/v2/measure", "getintradayactivity"):
                                       {"series": {"200": {"steps": 5}, "100": {"steps": 3}}}})
        with patch:
            rows = client.get_intraday_activity("A", 0, 300)
        self.assertEqual([r["ts"] for r in rows], [100, 200])

    def test_workouts_labels_category(self):
        body = {"series": [{"category": 2, "startdate": 1, "enddate": 61, "data": {"calories": 10}}]}
        calls, patch = self._post_spy({("/v2/measure", "getworkouts"): body})
        with patch:
            self.assertEqual(client.get_workouts("A", "2024-01-01", "2024-01-02")[0]["category_label"], "Run")

    def test_sleep_detail_labels_state_and_requests_fields(self):
        calls, patch = self._post_spy({("/v2/sleep", "get"): {"series": [{"startdate": 1, "enddate": 2, "state": 2}]}})
        with patch:
            seg = client.get_sleep_detail("A", 0, 10)[0]
        self.assertEqual(seg["state_label"], "Deep")
        self.assertIn("hr", calls[0][1]["data_fields"])

    def test_devices_and_goals(self):
        calls, patch = self._post_spy({("/v2/user", "getdevice"): {"devices": [{"model": "Body+"}]},
                                       ("/v2/user", "getgoals"): {"goals": {"steps": 10000}}})
        with patch:
            self.assertEqual(client.get_devices("A")[0]["model"], "Body+")
            self.assertEqual(client.get_goals("A")["steps"], 10000)

    def test_goals_empty_list_becomes_empty_dict(self):
        calls, patch = self._post_spy({("/v2/user", "getgoals"): {"goals": []}})
        with patch:
            self.assertEqual(client.get_goals("A"), {})

    def test_notify_calls(self):
        calls, patch = self._post_spy({("/notify", "list"): {"profiles": [{"appli": 1, "callbackurl": "u"}]}})
        with patch:
            self.assertEqual(client.list_subscriptions("A", 1)[0]["appli"], 1)
            client.update_subscription("A", "u", 1, new_callback_url="v", comment="c")
            client.revoke_subscription("A", "u", 1)
            client.get_subscription("A", "u", 1)
        self.assertEqual([c[1]["action"] for c in calls], ["list", "update", "revoke", "get"])
        self.assertEqual(calls[1][1]["new_callbackurl"], "v")

    def test_unsubscribe_revokes_each_matching_subscription(self):
        subs = [{"appli": 1, "callbackurl": "u1"}, {"appli": 1, "callbackurl": "u2"}]
        with mock.patch.object(client, "list_subscriptions", return_value=subs), \
             mock.patch.object(client, "revoke_subscription") as rev:
            self.client.post("/withings/unsubscribe/", {"appli": "1"})
        self.assertEqual(rev.call_count, 2)

    def test_update_subscription_repoints_and_verifies(self):
        subs = [{"appli": 1, "callbackurl": "old", "comment": "x"}]
        with mock.patch.object(client, "list_subscriptions", return_value=subs), \
             mock.patch.object(client, "update_subscription") as upd, \
             mock.patch.object(client, "get_subscription") as get:
            self.client.post("/withings/subscription/update/", {"appli": "1"})
        self.assertEqual(upd.call_args.kwargs["new_callback_url"],
                         "https://example.ngrok-free.dev/withings/webhook/?token=tok")
        get.assert_called_once()

    def test_data_page_shows_new_sections_and_isolates_errors(self):
        def fake(path, data, access_token=None):
            action = data.get("action")
            if action == "getworkouts":
                return {"series": [{"category": 1, "startdate": 1700000000, "enddate": 1700003600,
                                    "data": {"calories": 99}}]}
            if action == "getdevice":
                return {"devices": [{"model": "Body+", "type": "Scale"}]}
            if action == "getgoals":
                return {"goals": {"steps": 8000}}
            if action == "list" and path == "/v2/heart":
                return {"series": [{"timestamp": 1700000000, "heart_rate": 60, "ecg": {"signalid": 7, "afib": 1}}]}
            if action == "list" and path == "/notify":
                return {"profiles": [{"appli": 16, "callbackurl": "https://x/y?token=s", "comment": "c"}]}
            if path == "/v2/stetho":
                raise client.WithingsError("plan required")
            return {}
        with mock.patch.object(client, "_post", side_effect=fake):
            r = self.client.get("/withings/data/")
        self.assertContains(r, "Walk")
        self.assertContains(r, "Body+")
        self.assertContains(r, "8000")
        self.assertContains(r, "signalid=7")
        self.assertContains(r, "AFib")
        self.assertContains(r, "plan required")
        self.assertContains(r, "https://x/y")
        self.assertNotContains(r, "token=s")  # secret query string is never rendered

    def test_intraday_view(self):
        calls, patch = self._post_spy({("/v2/measure", "getintradayactivity"):
                                       {"series": {"1700000000": {"steps": 5, "heart_rate": 70}}}})
        with patch:
            r = self.client.get("/withings/intraday/?date=2023-11-14")
        self.assertContains(r, "Intraday activity")
        self.assertEqual(calls[0][1]["enddate"] - calls[0][1]["startdate"], 86399)
        self.assertEqual(self.client.get("/withings/intraday/").status_code, 400)

    def test_signal_views(self):
        calls, patch = self._post_spy({("/v2/heart", "get"): {"signal": [1, 3, 2, 5], "sampling_frequency": 500},
                                       ("/v2/stetho", "get"): {"signal": [0, 1, 0]}})
        with patch:
            ecg = self.client.get("/withings/ecg/?signalid=7")
            steth = self.client.get("/withings/stethoscope/?signalid=8")
        self.assertContains(ecg, "<polyline")
        self.assertContains(ecg, "sampling_frequency")
        self.assertContains(steth, "Stethoscope recording 8")

    def test_sleep_detail_view(self):
        seg = {"startdate": 1700000000, "enddate": 1700001800, "state": 1, "hr": {"1700000000": 55}}
        calls, patch = self._post_spy({("/v2/sleep", "get"): {"series": [seg]}})
        with patch:
            r = self.client.get("/withings/sleep-detail/?start=1700000000&end=1700086400")
        self.assertContains(r, "Light")
        self.assertEqual(self.client.get("/withings/sleep-detail/").status_code, 400)
