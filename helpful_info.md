# Backend Fundamentals: A Working Guide

This guide is about **backend engineering in general**, using the Withings prototype only as a source of concrete reference points. Each chapter explains a concept from the ground up, shows how it behaves in practice, and notes where it appears in this project. Chapter 17 is an A–Z glossary you can use for quick lookups.

How to read it: Chapters 1–3 are the foundation (the network, HTTP, data formats). Chapters 4–8 cover the things you will touch daily (APIs, auth, OAuth, crypto, databases). Chapters 9–16 cover Django specifically, design, security, reliability and operations.

---

## Contents

1. [The big picture: what a backend is](#1-the-big-picture-what-a-backend-is)
2. [Networking basics: how a request gets from A to B](#2-networking-basics-how-a-request-gets-from-a-to-b)
3. [HTTP in depth](#3-http-in-depth)
4. [Data formats and encoding](#4-data-formats-and-encoding)
5. [APIs: how programs talk to programs](#5-apis-how-programs-talk-to-programs)
6. [Authentication, authorization, sessions, cookies](#6-authentication-authorization-sessions-cookies)
7. [OAuth 2.0 in depth](#7-oauth-20-in-depth)
8. [Cryptography you actually need](#8-cryptography-you-actually-need)
9. [Databases and the ORM](#9-databases-and-the-orm)
10. [How Django works](#10-how-django-works)
11. [Code organisation and design](#11-code-organisation-and-design)
12. [Webhooks, polling and event-driven design](#12-webhooks-polling-and-event-driven-design)
13. [Reliability: timeouts, retries, errors, concurrency](#13-reliability-timeouts-retries-errors-concurrency)
14. [Security checklist](#14-security-checklist)
15. [Testing](#15-testing)
16. [Configuration, environments, deployment, operations](#16-configuration-environments-deployment-operations)
17. [Glossary (A–Z)](#17-glossary-az)
18. [Where each idea lives in this project](#18-where-each-idea-lives-in-this-project)
19. [Withings scopes: what each one offers](#19-withings-scopes-what-each-one-offers)
20. [Change log: full endpoint coverage (Dec 2026)](#20-change-log-full-endpoint-coverage-dec-2026)

---

## 1. The big picture: what a backend is

A **backend** (or "server side") is the part of a system that runs on a computer you control (or rent) and that users never see directly. The **frontend** (or "client side") is what runs on the user's device: a web page in a browser, a mobile app. The two talk over a network.

```
 ┌──────────────┐     request      ┌───────────────────────┐       ┌──────────────┐
 │   Client     │ ───────────────▶ │       Backend         │ ────▶ │  Database    │
 │ (browser,    │                  │ (your Django app)     │       └──────────────┘
 │  mobile app) │ ◀─────────────── │                       │       ┌──────────────┐
 └──────────────┘     response     │                       │ ────▶ │ 3rd-party API│
                                    └───────────────────────┘       │ (Withings)   │
                                                                    └──────────────┘
```

A backend's responsibilities, roughly in order of importance:

1. **Receive requests** and decide what to do with them (routing).
2. **Enforce rules**: who is allowed to do what (authentication and authorization), what input is valid (validation).
3. **Hold state**: store and retrieve data durably (databases).
4. **Orchestrate other systems**: call third-party APIs, send emails, queue jobs.
5. **Return responses**: HTML pages, JSON, files, redirects, errors.

**Why the backend, not the browser, holds secrets.** Anything that runs in a user's browser can be inspected by the user. Your Withings `client_secret` must therefore live only on the server. That is the single most important reason an OAuth integration needs a backend at all.

**Stateless vs stateful.** HTTP itself is *stateless*: each request stands alone, and the server remembers nothing about previous ones. Anything that feels like memory ("you are logged in", "your cart has 3 items") is built on top, by storing state in a database or in a *session* and tying it to the client with a *cookie* (Chapter 6).

---

## 2. Networking basics: how a request gets from A to B

You do not need to be a network engineer, but you do need to know what is happening when your browser opens `https://perfume-squid-cultural.ngrok-free.dev/`.

### 2.1 URLs

A URL (Uniform Resource Locator) has parts:

```
https://perfume-squid-cultural.ngrok-free.dev:443/withings/data/?start=2022-01-01&end=2022-03-31#top
└─┬──┘   └──────────────┬──────────────────┘ └┬┘└────────┬──────┘└────────────┬──────────────┘└─┬┘
scheme            host (domain)              port       path                  query string    fragment
```

- **Scheme**: the protocol (`http`, `https`).
- **Host**: which machine. Either a domain name or an IP address.
- **Port**: which program on that machine. Defaults: 80 for HTTP, 443 for HTTPS. Django's dev server uses 8000.
- **Path**: which resource. Your Django URL routing matches on this.
- **Query string**: `key=value` pairs after `?`, joined by `&`. Used for filters, search, and in OAuth, for passing `code` and `state` back to you.
- **Fragment** (`#top`): never sent to the server; it is purely for the browser.

**URL encoding (percent-encoding).** Characters that have special meaning in a URL (`&`, `=`, `?`, space, `/`, non-ASCII) must be escaped as `%XX` when they appear inside a value. A space becomes `%20` (or `+` in form encoding). Python: `urllib.parse.urlencode` and `quote`. This is why `client.py` uses `urlencode` to build the authorize URL instead of string-gluing it. Gluing breaks the moment a value contains `&`.

### 2.2 DNS

Computers address each other by **IP address** (`93.184.216.34`, or IPv6 like `2606:2800:220:1:248:1893:25c8:1946`). Humans use domain names. **DNS** (Domain Name System) is the distributed "phone book" that translates a name to an IP. When you type a domain, your machine asks a DNS resolver, which returns one or more IPs.

DNS records have types: **A** (name → IPv4), **AAAA** (name → IPv6), **CNAME** (alias to another name), **TXT** (arbitrary text, used for verification and, as in the Withings docs, to publish their IP list: `dig +short TXT ipblock-notify.withings.net`).

### 2.3 TCP, TLS, HTTPS

- **TCP** gives a reliable, ordered byte stream between two machines. Opening one involves a handshake. Every HTTP request rides on a TCP connection to a specific IP and port.
- **TLS** (Transport Layer Security, successor to SSL) encrypts that stream and authenticates the server. **HTTPS = HTTP over TLS.** It gives you three guarantees: *confidentiality* (nobody on the path can read it), *integrity* (nobody can alter it undetected), and *authenticity* (you are really talking to that domain). The server proves its identity with a **certificate** signed by a trusted **certificate authority**.
- Why Withings insists on HTTPS callbacks: tokens and user health data cross the wire. Over plain HTTP anyone on the path could read them.

### 2.4 localhost, 127.0.0.1, and why you need ngrok

`localhost` / `127.0.0.1` means "this very computer". Your Django server on `localhost:8000` is reachable only from your own machine. Withings' servers on the internet cannot connect to it. Their redirects and webhooks must reach you at a **public** URL.

**ngrok** solves this with a *tunnel*: it runs a small program on your machine that keeps an outbound connection open to ngrok's cloud. ngrok's cloud has a public domain with a valid TLS certificate; any request to that domain is forwarded down the tunnel to `localhost:8000`.

```
Withings ──HTTPS──▶ perfume-squid-cultural.ngrok-free.dev ──tunnel──▶ your laptop :8000 ──▶ Django
```

Consequences you have met in this project:

- `ALLOWED_HOSTS` must include the ngrok domain, or Django rejects the request (see 10.3).
- The URL registered with Withings must match exactly what your code sends as `redirect_uri`.
- Free ngrok URLs can change; when they do, update the Withings dashboard and `.env`.

### 2.5 Reverse proxies, load balancers, WSGI servers (production picture)

In production you rarely expose Django directly. A typical layout:

```
Internet ─▶ [CDN / load balancer] ─▶ [reverse proxy: nginx] ─▶ [gunicorn: runs Django workers] ─▶ DB
```

- **Reverse proxy**: sits in front of your app, terminates TLS, serves static files, buffers slow clients.
- **Load balancer**: spreads requests over several app instances.
- **Application server (gunicorn, uvicorn)**: the process that actually runs your Python code.

`manage.py runserver` is a development convenience only. It is not hardened or fast.

---

## 3. HTTP in depth

HTTP is a **request/response** protocol. The client sends a request; the server sends exactly one response.

### 3.1 Anatomy of a request

A real request, as it travels over the wire (what your browser sends when you open the data page):

```
GET /withings/data/?start=2022-01-01&end=2022-03-31 HTTP/1.1
Host: perfume-squid-cultural.ngrok-free.dev
Cookie: sessionid=k3j2h...; csrftoken=Xy9...
Accept: text/html
User-Agent: Mozilla/5.0 ...
```

Parts: a **request line** (method, path+query, protocol version), **headers** (metadata as `Name: value`), a blank line, then an optional **body**.

A POST that sends form data, like the call your backend makes to Withings to exchange a code:

```
POST /v2/oauth2 HTTP/1.1
Host: wbsapi.withings.net
Content-Type: application/x-www-form-urlencoded
Content-Length: 214

action=requesttoken&client_id=abc&nonce=9f2c...&signature=3a77...&grant_type=authorization_code&code=XYZ&redirect_uri=https%3A%2F%2Fperfume-squid-cultural.ngrok-free.dev%2F
```

### 3.2 Methods (verbs)

| Method | Meaning | Has body? | Safe? | Idempotent? |
|---|---|---|---|---|
| GET | Read a resource | No | Yes | Yes |
| HEAD | Like GET but headers only (no body) | No | Yes | Yes |
| POST | Create / perform an action | Yes | No | No |
| PUT | Replace a resource entirely | Yes | No | Yes |
| PATCH | Modify part of a resource | Yes | No | Not guaranteed |
| DELETE | Remove a resource | Usually no | No | Yes |
| OPTIONS | Ask what is allowed (CORS preflight) | No | Yes | Yes |

- **Safe** means it should not change server state. A crawler or prefetcher may call GET freely, so *never* make a GET that deletes or modifies data. This is why `withings_refresh` and `withings_disconnect` are POST-only (`@require_POST`) while viewing data is GET.
- **Idempotent** means doing it N times has the same effect as doing it once. This matters for retries (Chapter 13): a retried PUT or DELETE is harmless; a retried POST might create duplicates unless you design for it.
- **HEAD** matters here: Withings sends a HEAD request to your webhook URL to check it is alive before registering it. Your handler must answer 2xx.

### 3.3 Status codes

The response begins with a three-digit status code. The first digit is the class:

| Range | Meaning | Common codes |
|---|---|---|
| 1xx | Informational | 101 Switching Protocols |
| 2xx | Success | **200** OK, 201 Created, **204** No Content |
| 3xx | Redirection | **301** Moved Permanently, **302** Found (temporary redirect), 304 Not Modified |
| 4xx | **Client** made an error | **400** Bad Request, **401** Unauthorized (really: unauthenticated), **403** Forbidden (authenticated but not allowed), **404** Not Found, 405 Method Not Allowed, 409 Conflict, 429 Too Many Requests |
| 5xx | **Server** error | **500** Internal Server Error, 502 Bad Gateway, 503 Service Unavailable, 504 Gateway Timeout |

Rule of thumb: 4xx means "you (the caller) should change something"; 5xx means "we failed; maybe retry later". Retry logic keys off this.

**Withings quirk worth remembering:** Withings returns HTTP **200 even for errors**, and signals failure in the JSON body with a non-zero `status` field (`{"status": 503, "error": "..."}`). This is common with older "RPC-style" APIs. So your client must check the body, not just the HTTP status. `_post()` in `client.py` does exactly that.

### 3.4 Redirects

A 3xx response with a `Location` header tells the browser "go there instead." The browser follows automatically with a GET. OAuth is built on redirects:

1. Your app responds `302 Location: https://account.withings.com/oauth2_user/authorize2?...` → the browser goes to Withings.
2. Withings responds `302 Location: https://your-app/?code=...&state=...` → the browser comes back to you.

Notice something important: **the code travels through the user's browser** as part of a URL. That is why it is short-lived and single-use, and why exchanging it needs your secret (which the browser never sees).

**Open redirect** is a vulnerability where an app redirects to a URL taken unchecked from user input. We avoid it: our redirect targets are built from configuration, not from request parameters.

### 3.5 Headers you will meet

- `Content-Type`: format of the body being sent. `application/json`, `application/x-www-form-urlencoded`, `text/html`, `multipart/form-data`.
- `Accept`: format the client wants back.
- `Authorization`: credentials. `Authorization: Bearer <token>` is the OAuth 2.0 style: whoever *bears* (holds) the token gets access. Treat tokens like cash.
- `Cookie` (client→server) / `Set-Cookie` (server→client): see Chapter 6.
- `Location`: redirect target.
- `Host`: which site the request is for (lets one server host many sites). Django checks it against `ALLOWED_HOSTS`.
- `User-Agent`: identifies the client software.
- `Retry-After`: server telling a client when to try again (typically with 429/503).

### 3.6 Query string vs body

Data can be sent in the URL (`?a=1`) or in the body. Rules of thumb:

- Put **filters and identifiers** in the query string (GET).
- Put **sensitive or large** data in the body (POST). URLs end up in browser history, server logs, proxy logs and `Referer` headers; bodies do not. (Notice the OAuth `code` is in a URL and is therefore deliberately useless after 30 seconds.)
- **Never** put long-lived secrets in URLs. Our webhook `?token=` is a stop-gap shared secret, acceptable because it only guards a write-only receiver and because the docs list it as an official option, but note that it will appear in your server logs.

### 3.7 Form encoding vs JSON

Two ways of writing key/value data in a body:

- `application/x-www-form-urlencoded`: `a=1&b=hello%20world` (same syntax as a query string). What HTML forms and the Withings API use.
- `application/json`: `{"a": 1, "b": "hello world"}`. What most modern APIs use and what Withings *returns*.

In `requests`: `requests.post(url, data={...})` sends form encoding; `requests.post(url, json={...})` sends JSON. A common bug is sending one when the server expects the other.

---

## 4. Data formats and encoding

### 4.1 JSON

JavaScript Object Notation: text format for structured data. Types: object `{}`, array `[]`, string, number, `true`/`false`, `null`. Python mapping: `dict`, `list`, `str`, `int/float`, `bool`, `None`.

```json
{
  "status": 0,
  "body": {
    "measuregrps": [
      {"grpid": 4398749699, "date": 1680433212,
       "measures": [{"value": 62, "unit": 0, "type": 11}]}
    ],
    "more": 0, "offset": 0
  }
}
```

Parsing: `response.json()` (requests) or `json.loads(text)`. Always handle `ValueError` — servers sometimes return HTML error pages instead of JSON.

**This shape is called an envelope**: the useful data (`body`) is wrapped with metadata (`status`). Unwrapping and checking the envelope in one place (`_post`) keeps the rest of the code clean.

### 4.2 Numbers: floats, fixed-point, and Withings' value/unit trick

Floating-point numbers cannot represent most decimals exactly (`0.1 + 0.2 != 0.3`). APIs that care about precision often transmit **integers plus a scale**. Withings sends `value` and `unit` where the real number is `value × 10^unit`.

```
value=70500, unit=-3  →  70500 × 10⁻³ = 70.5 kg
value=158,   unit=0   →  158 mmHg
```

`real_value()` in `client.py` is this one-liner. Money is the classic case of the same idea (store cents as integers, never floats).

### 4.3 Timestamps, time zones, UTC

- **Unix timestamp / epoch time**: number of seconds since 1970-01-01 00:00:00 UTC. Withings uses these (`date: 1680433212`). Timezone-free, which makes them unambiguous.
- **UTC** ("Zulu") is the universal reference time. **Store and compute in UTC; convert to local time only for display.** Django's `USE_TZ = True` makes datetimes *timezone-aware* and stores them in UTC.
- **Naive datetime**: no timezone attached; ambiguous; a classic source of bugs. Prefer aware datetimes.
- **ISO 8601**: the standard text format, e.g. `2023-04-02T10:15:00Z`, and the date-only `2023-04-02` (used by Withings' `startdateymd`).
- Time zones are about *people's* clocks and change with daylight saving. Withings responses include a `timezone` such as `Europe/Paris` for exactly this reason: "a day of activity" is the user's local day, not a UTC day.

In `expires_at = now + timedelta(seconds=expires_in)`, we convert a *relative* lifetime from the API ("3 hours from now") into an *absolute* moment we can compare against later.

### 4.4 Encodings: Base64, hex, UTF-8

- **UTF-8**: how text becomes bytes. Hashing and signing operate on **bytes**, so strings must be `.encode()`d first.
- **Hexadecimal**: bytes shown as two hex digits each (`3a77...`). A SHA-256 digest is 32 bytes = 64 hex characters. Our `sign()` returns hex via `.hexdigest()`.
- **Base64**: bytes → text using 64 safe characters. Used to embed binary in JSON/headers. Not encryption: anyone can decode it.

---

## 5. APIs: how programs talk to programs

An **API** (Application Programming Interface) is a defined way for one piece of software to ask another to do something. A **web API** does this over HTTP. In this project you are an **API consumer** (you call Withings) *and* an **API provider** (your webhook endpoint is called by Withings).

### 5.1 Endpoints and base URLs

An **endpoint** is one URL + method that does one thing. A **base URL** (`https://wbsapi.withings.net`) is the common prefix. Our config keeps it in settings so it can be swapped (e.g. for a mock server in tests).

### 5.2 REST vs RPC-style

- **REST**: resources are nouns in URLs; HTTP methods are the verbs. `GET /users/42`, `DELETE /users/42`. Status codes carry success/failure.
- **RPC-style** ("remote procedure call"): you call named *actions*. Withings is this style: `POST /measure` with `action=getmeas`, `POST /v2/oauth2` with `action=requesttoken`. One URL hosts many operations, selected by the `action` parameter, and errors come in the body.

Neither is "right"; you adapt your client to whichever the provider uses.

### 5.3 Authentication on API calls

Three common ways to prove who you are to an API:

1. **API key** in a header or query: identifies the *app*.
2. **Bearer token** (OAuth): identifies the *app acting for a specific user*. This is what `Authorization: Bearer ...` carries to Withings.
3. **Signed requests**: you compute a signature over the request using a shared secret (HMAC). Withings uses this on the token endpoints. It proves possession of the secret without sending it.

### 5.4 Pagination

APIs cannot return 2,000 records in one response. They split results into **pages** and tell you how to continue. Common schemes: page numbers, **cursors**, or (Withings) `more` + `offset`:

```
page 1  → {"measuregrps": [...], "more": 1, "offset": 150}
page 2  → request again with offset=150 → {"measuregrps": [...], "more": 0}
```

`_paginate()` in `client.py` loops until `more` is falsy, with a hard cap (`MAX_PAGES`) so a bug or a misbehaving server cannot make you loop forever. Lesson: **every loop that depends on external input needs an upper bound.**

### 5.5 Rate limiting

Providers cap how many requests you may make (Withings: 120/minute per application on the standard plan). Exceeding it yields errors (often HTTP 429). Strategies: avoid polling (use webhooks), cache results, back off on errors (Chapter 13), and fetch only what changed (`lastupdate`).

### 5.6 Versioning

APIs change. Providers put a version in the URL (`/v2/...`) so old clients keep working. Note that some Withings endpoints are `/measure` (v1-style) and others `/v2/measure`, `/v2/sleep`. Same family, different versions; the path matters.

### 5.7 Idempotency, again

If a network error hides whether your request succeeded, retrying is only safe if the operation is idempotent. Reads are. Token refresh is *not* (it retires the old refresh token) — a significant subtlety explored in 13.4.

### 5.8 Sandbox / demo environments

Providers often give a way to test without real users. Withings' `mode=demo` logs you in as a demo user with canned data. Properties of such data: **static** (no new data arrives, so webhooks won't fire), **historical** (our demo data ends April 2023, which is why the default "last 90 days" view was empty), and often **limited** in capabilities.

---

## 6. Authentication, authorization, sessions, cookies

### 6.1 Two different questions

- **Authentication (AuthN)**: *Who are you?* Verifying identity (password, token, biometric).
- **Authorization (AuthZ)**: *What are you allowed to do?* Checking permissions after identity is known.

Mixing them up is a classic source of bugs. HTTP muddles it too: **401 Unauthorized** actually means "not authenticated", while **403 Forbidden** means "authenticated but not permitted".

In the project: `@login_required` is authentication (are you logged in?). Filtering `WithingsConnection.objects.filter(user=request.user)` is authorization (you can only see *your* connection). Forgetting that filter would let user A read user B's health data — one of the most common real-world vulnerabilities (called **IDOR**, insecure direct object reference).

### 6.2 Passwords and hashing

Never store passwords. Store a **hash**: a one-way transformation. At login, hash the supplied password and compare. Good password hashes (PBKDF2, bcrypt, scrypt, Argon2) are deliberately *slow* and use a per-user random **salt**, so stolen databases are hard to crack and identical passwords produce different hashes. Django handles all this: `create_user(...)` hashes automatically; the default is PBKDF2-SHA256.

### 6.3 Cookies and sessions

Because HTTP is stateless, how does the server know your second request came from the same logged-in person?

1. At login, Django creates a **session**: a record in the database (table `django_session`) holding a dictionary of data for that visitor, keyed by a long random **session ID**.
2. The server sends `Set-Cookie: sessionid=<id>`.
3. The browser stores the cookie and automatically attaches `Cookie: sessionid=<id>` to every later request to that site.
4. `SessionMiddleware` looks up the ID and exposes the data as `request.session`; `AuthenticationMiddleware` turns the stored user ID into `request.user`.

Key cookie attributes: `HttpOnly` (JavaScript cannot read it, blunting XSS theft), `Secure` (only sent over HTTPS), `SameSite` (limits cross-site sending, a CSRF defence), `Max-Age/Expires` (lifetime).

**How we use sessions beyond login:** the OAuth `state` is stashed in `request.session["withings_oauth_state"]` when you click Connect, then retrieved and *popped* (removed, so single-use) in the callback.

### 6.4 CSRF (Cross-Site Request Forgery)

**The attack:** you are logged into your app in one tab. A malicious site in another tab makes your browser submit a form to your app (`POST /withings/disconnect/`). Your browser helpfully attaches your session cookie, so the server thinks *you* did it.

**The defence:** require something an attacker's page cannot know. Django embeds a secret **CSRF token** in every form (`{% csrf_token %}`) and rejects POSTs lacking the matching token. That is why our forms in the templates include it.

**Why the webhook is `@csrf_exempt`:** Withings is a server, not a browser with a cookie; it cannot supply Django's token. Exempting it is correct *only if* you authenticate the request some other way. We use the secret `?token=`. If you exempt a view and add no other authentication, anyone on the internet can post to it.

**CSRF in OAuth = the `state` parameter.** Same principle at a different layer: an attacker could trick your browser into completing *their* OAuth flow, attaching *their* Withings account to *your* user. The random `state`, stored in your session and verified on return, prevents that.

### 6.5 Secrets management

A **secret** is any value whose disclosure compromises security: client secret, access/refresh tokens, `SECRET_KEY`, DB passwords, webhook tokens. Rules:

- Not in source code, not in git. Use **environment variables**, loaded from `.env` in development (our `python-dotenv` setup) and from the platform's secret store in production.
- `.gitignore` must exclude `.env`. If a secret is ever committed, treat it as leaked and **rotate** (replace) it; deleting the commit is not enough.
- Never log secrets, and never include them in error messages or URLs you share.
- Django's `SECRET_KEY` signs sessions and tokens. The one in `settings.py` is a development placeholder (`django-insecure-...`); production needs a private one from the environment.

---

## 7. OAuth 2.0 in depth

### 7.1 The problem it solves

You want to read a user's Withings data. The old way: ask for their Withings username and password. That is terrible: you now hold full control of their account, they cannot limit what you do, and revoking you means changing their password.

**OAuth 2.0** is an *authorization framework* (not authentication) for **delegated access**: the user tells the *provider* "let this app do X on my behalf" and the provider issues the app a limited, revocable **token**. The app never sees the password.

### 7.2 The four roles

| Role | In this project |
|---|---|
| **Resource owner** (the user) | The person whose health data it is (or the demo user) |
| **Client** (the app asking for access) | Your Django app |
| **Authorization server** (authenticates the user, issues tokens) | `account.withings.com` + `wbsapi.withings.net/v2/oauth2` |
| **Resource server** (holds the data, accepts tokens) | `wbsapi.withings.net/measure`, `/v2/sleep`, ... |

Note "client" here means *your app*, not the user's browser. Confusing but standard.

### 7.3 Registration: what you configured in the dashboard

Before any flow, you register the app and receive:

- **client_id**: public identifier of your app.
- **client_secret**: private password of your app (server-side only). A client that can keep a secret is a **confidential client**; mobile/JS apps cannot and are **public clients** (they use PKCE, 7.9).
- **redirect URI** (callback): the *only* place the provider will send users back to. Registered in advance and matched **exactly** (scheme, host, path, trailing slash). This prevents an attacker redirecting codes to their own site.

### 7.4 The Authorization Code flow, step by step

This is the flow Withings uses; the safest for server-side apps.

```
 User's browser            Your backend                 Withings
      │  click "Connect"        │                           │
      │ ───────────────────────▶│                           │
      │                         │ make random state,        │
      │                         │ store in session          │
      │ ◀── 302 to authorize2?client_id&scope&redirect_uri&state ──
      │ ───────────────────────────────────────────────────▶│
      │      user logs in at Withings and approves          │
      │ ◀── 302 to your redirect_uri?code=...&state=... ────│
      │ ───────────────────────▶│                           │
      │                         │ verify state matches      │
      │                         │ getnonce ────────────────▶│
      │                         │ ◀──────────── nonce       │
      │                         │ requesttoken(code,        │
      │                         │   nonce, signature) ─────▶│
      │                         │ ◀── access + refresh token│
      │                         │ save tokens in DB         │
      │ ◀── 302 to dashboard ───│                           │
```

Why two steps (code, then tokens) instead of returning tokens in the redirect?

- The redirect passes through the browser: visible in history, logs, extensions. The code is a short-lived, single-use **ticket** that is worthless on its own.
- The second step is a direct **back-channel** server-to-server call over TLS, authenticated with your secret (signature). Only your backend can complete it.

### 7.5 Parameters of the authorization request

- `response_type=code`: "I want the authorization-code flow."
- `client_id`: who is asking.
- `redirect_uri`: where to send the user afterwards (must match registration).
- `scope`: the permissions requested (7.6).
- `state`: opaque anti-CSRF value you generate; returned unchanged (7.7).
- `mode=demo` (Withings-specific): sign in as the demo user.

### 7.6 Scopes and least privilege

A **scope** is a named permission. Withings: `user.info` (profile/devices), `user.metrics` (weight, BP, etc.), `user.activity` (activity and sleep), `user.sleepevents`. The user sees the list on the consent screen, and the token is limited to what they approved (the granted list comes back in the token response, which we store in `scope`).

**Principle of least privilege:** request only what you need. Fewer scopes → higher user trust, smaller blast radius if a token leaks.

### 7.7 The `state` parameter

1. Generate with a cryptographically secure generator (`secrets.token_urlsafe(32)`, *not* `random`, which is predictable).
2. Save it server-side (in the session) keyed to this user.
3. On return, compare the received value with the saved one, using a **constant-time comparison** (`secrets.compare_digest`) so response timing cannot leak how many characters matched.
4. **Discard it after one use** (`session.pop`). Reuse would permit replay.

Failure modes your code handles: state missing (session expired), state mismatched (possible attack), and the user clicking "Deny" (`?error=access_denied`).

### 7.8 Tokens

- **Access token**: the credential sent on API calls (`Authorization: Bearer ...`). Deliberately **short-lived** (Withings: 3 hours), limiting damage if stolen.
- **Refresh token**: a longer-lived credential (Withings: ~1 year) used *only* with the token endpoint to obtain a new access token without bothering the user.
- **Why two tokens?** Access tokens fly around on every API request (more exposure); refresh tokens appear rarely and only to the token endpoint. Short life for the exposed one, long life for the protected one.
- **Refresh token rotation**: every refresh returns a *new* refresh token and retires the old one. You **must save the new one**. If you keep using the old one after it is retired, you lose access and the user must re-authorize. This is why `update_from_token_body()` always overwrites `refresh_token`.
- **Expiry bookkeeping**: the response gives `expires_in` (seconds). We convert to an absolute `expires_at` and refresh with a 60-second safety margin (`is_expired`) so a token never expires mid-request.
- **Lazy refresh**: we refresh *when needed* (inside `get_valid_access_token()`), not on a timer. Simple and robust for a prototype.
- **Token storage**: tokens are credentials. Prototype: plaintext in SQLite. Production: encrypt at rest (field-level encryption with a key held outside the DB), restrict DB access, and exclude from logs and admin screens (we hid them in the admin).
- **Bearer** semantic: possession = access. There is no further proof. Protect accordingly.

### 7.9 Related concepts you will meet elsewhere

- **PKCE** (Proof Key for Code Exchange, "pixy"): an extension where the client invents a one-time secret, sends its hash with the authorization request, and proves the original at token time. Protects public clients and is now recommended for all. Not needed here because we have a client secret and Withings uses its own request signing.
- **Other grant types:** *Client Credentials* (machine-to-machine, no user), *Device Code* (TVs/CLIs), *Refresh Token* (renewal). The old *Implicit* and *Password* grants are deprecated.
- **OpenID Connect (OIDC)**: a layer *on top of* OAuth adding authentication ("Sign in with Google"), via an **ID token**. OAuth alone says what an app may do, not who the user is.
- **JWT (JSON Web Token)**: a self-contained signed token format (`header.payload.signature`). Withings tokens look opaque rather than JWT; just know the term.

### 7.10 Why Withings adds request signing and a nonce

On top of the plain OAuth standard, Withings wants each call to the token endpoint **signed**:

1. Ask for a **nonce**: POST `action=getnonce`, `client_id`, `timestamp`, `signature` where signature = HMAC-SHA256 over `getnonce,<client_id>,<timestamp>` keyed with your secret.
2. Use the nonce **once**, in `requesttoken`: signature = HMAC-SHA256 over `requesttoken,<client_id>,<nonce>`.

What it buys: (a) your secret is never transmitted, only a proof of knowing it; (b) a captured request cannot be replayed, because the nonce is single-use. See Chapter 8 for the primitives.

---

## 8. Cryptography you actually need

You will not invent crypto. You must know which tool is for which job.

### 8.1 Hash functions

A **hash** maps any input to a fixed-size fingerprint: SHA-256 → 256 bits. Properties: deterministic; tiny input change → totally different output; one-way (cannot recover the input); collisions practically impossible. Uses: integrity checks, fingerprints, password storage (with salt and slow algorithms), building blocks for HMAC.

```python
import hashlib
hashlib.sha256(b"hello").hexdigest()
# '2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824'
```

### 8.2 HMAC

**HMAC** (Hash-based Message Authentication Code) = a hash mixed with a **secret key**. Only someone with the key can produce (or verify) the right value, so it proves two things: the sender **knows the key** and the message **was not altered**.

```python
import hmac, hashlib
secret  = b"my-client-secret"
message = b"requesttoken,my-client-id,nonce-from-withings"
signature = hmac.new(secret, message, hashlib.sha256).hexdigest()
```

This is `sign()` in `client.py`. Crucial detail: **both sides must build the identical message string**. Withings dictates the order of the values and the comma separator; get either wrong and the signature mismatches (a very common integration bug, producing an "invalid signature" error that gives no hint which part is off).

### 8.3 Nonces and replay attacks

A **replay attack** is when an attacker records a legitimate request and sends it again later. A **nonce** ("number used once") defeats this: each signed request embeds a value the server accepts only once. Related: timestamps (reject old requests) and idempotency keys.

### 8.4 Constant-time comparison

Comparing secrets with `==` can leak information because it stops at the first differing character: an attacker measuring response times can guess a secret character by character. `hmac.compare_digest` / `secrets.compare_digest` take the same time regardless. Use them for comparing tokens, signatures, and `state`. (Used in both the callback and the webhook.)

### 8.5 Random numbers

`random` is for games and simulations: **predictable**. `secrets` is for security: draws from the operating system's cryptographically secure generator. State values, tokens, passwords: always `secrets`.

### 8.6 Symmetric vs asymmetric encryption

- **Symmetric** (AES): one shared key encrypts and decrypts. Fast. Use for encrypting data at rest (e.g. stored tokens). Key management is the hard part.
- **Asymmetric** (RSA, ECC): a *key pair*; the public key encrypts/verifies, the private key decrypts/signs. Used in TLS, JWT signatures, SSH. Slower.
- **Encryption** is reversible with the key; **hashing** is not; **encoding** (Base64, URL-encoding) is not security at all.

### 8.7 Shared secret vs signature vs IP allowlist (for webhooks)

Three ways to know a webhook is really from Withings:

1. **Shared secret in the URL** (what we do): only someone who knows the URL can post. Weak if logs leak it.
2. **IP allowlist**: only accept Withings' published IP ranges (retrieved via a DNS TXT record). Stronger, but IPs can change and spoofing is possible in some network setups.
3. **Signed payload** (HMAC of the body in a header): strongest and standard at many providers, but Withings' documented options are the first two.

---

## 9. Databases and the ORM

### 9.1 Why a database

Memory disappears when the process restarts; files are awkward to query safely with many users at once. A **database** stores data durably, lets many requests read/write concurrently, enforces structure and rules, and answers questions fast.

### 9.2 Relational model

A **relational database** (SQLite, PostgreSQL, MySQL) organises data into **tables**:

- **Table**: a collection of the same kind of thing (users, connections).
- **Row / record**: one item.
- **Column / field**: one attribute with a type.
- **Primary key (PK)**: uniquely identifies a row (Django's automatic `id`).
- **Foreign key (FK)**: a column holding another table's PK, linking rows.

Our schema:

```
auth_user                         integration_withingsconnection
┌────┬──────────┐                 ┌────┬─────────┬───────────────────┬───────────────┬───────────────┬────────────┐
│ id │ username │ ◀───────────────│ id │ user_id │ withings_user_id  │ access_token  │ refresh_token │ expires_at │
└────┴──────────┘   (one-to-one)  └────┴─────────┴───────────────────┴───────────────┴───────────────┴────────────┘

integration_withingsnotification  (standalone: userid is a Withings ID, not a FK)
┌────┬────────┬───────┬───────────┬─────────┬─────┬─────────────┐
│ id │ userid │ appli │ startdate │ enddate │ raw │ received_at │
└────┴────────┴───────┴───────────┴─────────┴─────┴─────────────┘
```

**Relationship types:**

- **One-to-one** (`OneToOneField`): each user has at most one Withings connection.
- **One-to-many** (`ForeignKey`): one user, many blog posts.
- **Many-to-many** (`ManyToManyField`): students ↔ courses; implemented with a join table.

**Referential integrity / `on_delete`:** `on_delete=CASCADE` means deleting a user automatically deletes their connection (no orphaned token rows). Other options: `PROTECT`, `SET_NULL`.

**Normalisation** (not duplicating data) vs **denormalisation** (copying for speed). We store `withings_user_id` on the connection rather than looking it up each time, and notifications store the raw Withings `userid` so a webhook can be recorded even before it is matched to a user.

### 9.3 SQL and the ORM

**SQL** is the language databases speak:

```sql
SELECT * FROM integration_withingsconnection WHERE user_id = 1;
```

An **ORM** (Object-Relational Mapper) lets you work with Python classes instead of writing SQL; Django's ORM generates the SQL:

```python
WithingsConnection.objects.filter(user=request.user).first()
#  → SELECT ... FROM integration_withingsconnection WHERE user_id = 1 ORDER BY ... LIMIT 1

WithingsNotification.objects.filter(userid="25727972")[:10]
#  → SELECT ... WHERE userid = '25727972' ORDER BY received_at DESC LIMIT 10
```

Common operations:

| Task | Django |
|---|---|
| Create | `Model.objects.create(...)` or `obj.save()` |
| Read many | `Model.objects.filter(field=value)` (lazy QuerySet) |
| Read one | `.get(pk=1)` (raises `DoesNotExist` / `MultipleObjectsReturned`), `.first()` (returns `None` if none) |
| Update | change attributes then `.save()`, or `.update(...)` on a QuerySet |
| Delete | `obj.delete()` or `qs.delete()` |
| Count / exists | `.count()`, `.exists()` |

**QuerySets are lazy:** building one does not hit the database; evaluating it (iterating, slicing with a step, `list()`, `.first()`) does. Slicing `[:10]` becomes `LIMIT 10`.

**ORM benefits:** SQL injection protection (queries are parameterised), portability across databases, relationships as attributes (`user.withings`), migrations. **Costs:** can hide expensive queries.

### 9.4 SQL injection

Building SQL by string concatenation with user input (`"... WHERE name = '" + name + "'"`) lets an attacker send `' OR '1'='1` and rewrite your query. Use parameterised queries (the ORM always does) and never concatenate input into SQL.

### 9.5 Migrations

Your models describe the schema; the database must be changed to match, and in a controlled, versioned way. A **migration** is a Python file describing a schema change (create table, add column). Workflow:

```
edit models.py  →  manage.py makemigrations  →  (review the generated file)  →  manage.py migrate
```

`makemigrations` writes `integration/migrations/0001_initial.py` etc.; `migrate` applies unapplied ones and records them in a `django_migrations` table. Migrations are committed to git so every environment evolves identically. Never edit the database by hand and expect the code to follow.

### 9.6 Indexes, constraints, transactions

- **Index** (`db_index=True`): a lookup structure making queries on that column fast (we index notification `userid`). Cost: slower writes, more space. Index columns you filter/sort by often.
- **Constraints**: `unique`, `null=False`, FKs: the database itself rejects invalid data.
- **Transaction**: a group of operations that either **all** succeed or **all** are undone (atomicity). Matters when two writes must stay consistent (e.g. deduct stock + create order). Django: `transaction.atomic()`; also, each request can be wrapped via `ATOMIC_REQUESTS`.
- **ACID**: Atomicity, Consistency, Isolation, Durability: the guarantees of a proper transactional database.

### 9.7 SQLite vs PostgreSQL

SQLite (our DB): a single file, zero setup, great for development, limited concurrent writes. PostgreSQL: a server process, rich features, strong concurrency, the standard production choice. Because we use the ORM, moving over is mostly a settings change plus data migration.

### 9.8 JSONField

`WithingsNotification.raw` is a `JSONField`: stores structured JSON in a column. Useful for keeping the **raw payload** exactly as received (valuable when debugging an integration and for forward-compatibility when providers add fields), while promoting the fields you query on (`userid`, `appli`) into real columns.

### 9.9 N+1 and other performance traps

The **N+1 problem**: one query to list N items, then N more queries to fetch something per item. Fix with `select_related` (FK/one-to-one, via SQL JOIN) or `prefetch_related`. Also: do not load 2,000 rows to display 200 (we cap rendering with `ROW_LIMIT`; a real app would paginate in the DB).

---

## 10. How Django works

### 10.1 The pattern: MVT

Django's flavour of MVC is **Model–View–Template**:

- **Model**: data structure + database access (`models.py`).
- **View**: a Python function/class that takes a request and returns a response (`views.py`). The "controller" in other frameworks.
- **Template**: HTML with placeholders for dynamic data (`templates/`).

### 10.2 The life of a request

```
Browser ─▶ web server (runserver/gunicorn)
           │  speaks WSGI
           ▼
        Middleware chain (top → down):
           SecurityMiddleware → SessionMiddleware → CommonMiddleware →
           CsrfViewMiddleware → AuthenticationMiddleware → MessageMiddleware → ...
           ▼
        URL resolver  (config/urls.py → integration/urls.py)  picks a view
           ▼
        View function  (may use ORM, call APIs, render a template)
           ▼
        HttpResponse
           ▼
        Middleware chain (bottom → up, can modify response, e.g. set cookies)
           ▼
        Browser
```

- **WSGI** (Web Server Gateway Interface): the standard Python interface between web servers and apps (synchronous). **ASGI** is its async-capable successor. `config/wsgi.py` and `config/asgi.py` are the entry points.
- **Middleware**: pluggable layers that wrap every request/response. Each of the ones in `MIDDLEWARE` has a job: sessions, CSRF checks, attaching `request.user`, flash messages, security headers.

### 10.3 Project layout and files

| File | Purpose |
|---|---|
| `manage.py` | Command-line entry point (`runserver`, `migrate`, `test`, `shell`, `createsuperuser`...) |
| `config/settings.py` | All configuration: installed apps, middleware, DB, templates, secrets from env |
| `config/urls.py` | Root URL table; `include()`s each app's URLs |
| `integration/` | The **app** (a reusable unit of functionality) |
| `integration/models.py` | Database tables as Python classes |
| `integration/views.py` | Request handlers |
| `integration/urls.py` | App URL table |
| `integration/admin.py` | Registers models with Django's admin site |
| `integration/templates/` | HTML templates |
| `integration/migrations/` | Schema change history |
| `integration/tests.py` | Automated tests |

**Project vs app:** a *project* is the whole site (config); *apps* are modules within it. A project has one settings file and many apps; `INSTALLED_APPS` lists which are active (forgetting to add an app means its models, templates and migrations are ignored).

**Key settings in this project:**

- `ALLOWED_HOSTS`: the `Host:` values Django will serve (prevents host-header attacks). Requests via an unlisted domain get 400. The leading dot (`.ngrok-free.dev`) matches any subdomain.
- `CSRF_TRUSTED_ORIGINS`: HTTPS origins allowed for cross-origin form posts, needed when you are behind a proxy/tunnel like ngrok.
- `DEBUG`: shows detailed error pages. **Must be False in production**: those pages reveal settings and code.
- `LOGIN_URL`: where `@login_required` sends anonymous users.
- `USE_TZ`: timezone-aware datetimes.

### 10.4 URL routing

`path("withings/data/", views.withings_data, name="withings_data")` maps a URL to a view. The `name` lets you refer to it without hard-coding the path: `reverse("withings_data")` in Python, `{% url 'withings_data' %}` in templates. Rename the URL later and nothing else breaks. Order matters: first match wins. The empty path `""` matches the site root (which is why the same `home` view serves both the dashboard and the OAuth callback).

### 10.5 Views

A view takes an `HttpRequest` and returns an `HttpResponse`.

**The request object** carries: `request.method`, `request.GET` (query-string params), `request.POST` (form body), `request.session`, `request.user`, `request.META` (headers/server info), `request.COOKIES`.

**Decorators** add behaviour to a function view:

- `@login_required`: redirect anonymous users to `LOGIN_URL`.
- `@require_POST`: respond 405 to anything but POST.
- `@csrf_exempt`: skip the CSRF check (use sparingly; see 6.4).

**Common response helpers:** `render(request, "template.html", context)`, `redirect("url_name")` (302), `HttpResponse(text, status=200)`, `JsonResponse(dict)`.

**The Post/Redirect/Get pattern:** after handling a POST (like Refresh), *redirect* to a GET page instead of rendering directly. Otherwise pressing F5 re-submits the form. Every action view in our app ends in `redirect("home")` or similar.

**Function-based vs class-based views:** we use functions (simple and explicit); class-based views bundle common patterns.

### 10.6 Templates

HTML plus Django Template Language:

- `{{ variable }}` outputs a value (HTML-**auto-escaped** by default: that is your XSS protection; `<script>` in data becomes harmless text).
- `{% if %}`, `{% for x in xs %}...{% empty %}...{% endfor %}`, `{% url 'name' %}`, `{% csrf_token %}`.
- Filters: `{{ value|date:"Y-m-d" }}`, `{{ x|default_if_none:"-" }}`.
- Templates should contain *presentation logic only*. In `withings_data` we pre-compute sleep minutes and decoded datetimes in the view, and the template merely prints them.

**XSS (cross-site scripting):** an attacker gets their JavaScript to run in other users' browsers by smuggling it into output. Auto-escaping blocks this; the danger is disabling it (`|safe`, `mark_safe`) on untrusted data.

### 10.7 The messages framework

`messages.success(request, "...")` stores a one-time "flash" message (in the session/cookie) displayed on the *next* rendered page, then discarded. Perfect after a redirect: the action view queues the message and redirects; the destination template shows it. Message tags (`success`, `error`) become CSS classes.

### 10.8 The admin

Registering a model in `admin.py` gives you an auto-generated CRUD interface at `/admin/`. We also reuse its login page as the app's login (`LOGIN_URL`). In `WithingsConnectionAdmin` we `exclude` the token fields so credentials aren't displayed. Admin access is powerful: restrict who gets superuser.

### 10.9 manage.py commands you use

| Command | Purpose |
|---|---|
| `runserver` | Start the dev server |
| `makemigrations` | Generate migration files from model changes |
| `migrate` | Apply migrations to the database |
| `createsuperuser` | Create an admin user |
| `test` | Run the test suite |
| `shell` | Python REPL with Django loaded (great for poking at data) |
| `check` | Validate configuration |

### 10.10 Virtual environments and dependencies

`.venv/` is an isolated Python install so this project's package versions don't clash with other projects or the system. `requirements.txt` lists exact versions (`Django==6.1.3`) so anyone can reproduce the environment with `pip install -r requirements.txt`. Pinning versions makes builds reproducible.

---

## 11. Code organisation and design

### 11.1 Separation of concerns

Each piece of code should have one job. In this project:

| Layer | File | Responsibility | Knows about |
|---|---|---|---|
| **HTTP / presentation** | `views.py`, templates | Parse request, call lower layers, choose a response | Django request/response |
| **Domain / persistence** | `models.py` | What a connection is; token expiry logic; saving tokens | The database |
| **External integration** | `withings/client.py` | How to talk to Withings: URLs, signing, pagination, decoding | `requests`, settings; *not* Django views |

Benefits: you can test `client.py` without a web server; swap Withings details without touching views; views stay short ("thin views, fat models/services").

### 11.2 Thin views, and where logic belongs

A view should: validate input, call something, translate the result into a response. Business rules (e.g. "refresh when expired") belong in models/services (`get_valid_access_token`), where any caller can reuse them (the data view *and* the subscribe view both use it, and they cannot forget to refresh).

### 11.3 DRY, and its limits

**Don't Repeat Yourself:** `_post()` centralises error handling for every Withings call; `_token_request()` centralises nonce+signing for both code-exchange and refresh. But don't abstract too early: duplicated code you've seen twice is a candidate, once is not.

### 11.4 Naming conventions

Leading underscore (`_post`, `_paginate`) = "internal helper, not part of the module's public interface". Constants in `UPPER_CASE` (`TIMEOUT`, `ROW_LIMIT`). Classes in `PascalCase`, functions/variables in `snake_case`.

### 11.5 Type hints

`def sign(values: list[str], secret: str | None = None) -> str:` documents expectations. Python doesn't enforce them at runtime; editors and tools like mypy use them to catch mistakes, and they act as inline documentation.

### 11.6 Exceptions and error handling

Exceptions signal that something went wrong and unwind the call stack until caught.

```python
try:
    body = client.exchange_code(code)
except WithingsError as exc:
    messages.error(request, f"Token exchange failed: {exc}")
    return redirect("home")
```

Principles in the code:

- **Define your own exception types** (`WithingsError`) so callers can catch *your* failures specifically, not a blanket `Exception`.
- **Catch the narrowest thing you can handle**, at the layer that knows what to do (the view decides the user-facing message; the client just raises).
- **Chain with `from exc`** to preserve the underlying cause for debugging.
- **Fail visibly**: never swallow errors silently. Each section on the data page records its own error and shows it, rather than hiding it or crashing the whole page.
- **Don't leak internals** to end users (stack traces) but **do log** them.

### 11.7 Dependency injection and mocking points

`client.py` takes `access_token` as a parameter instead of reaching into the database. That makes it trivially testable and reusable. In tests we replace `client._post` or `client.exchange_code` with fakes: **mocking** (15.3).

---

## 12. Webhooks, polling and event-driven design

### 12.1 Two ways to learn that data changed

- **Polling**: you ask repeatedly "anything new?" Simple, but wasteful (mostly "no"), delays updates until the next poll, and burns rate limit.
- **Webhooks** (push / "reverse API"): the provider calls *your* URL when something happens. Efficient and fast. You expose an endpoint; they call it.

The Withings docs recommend webhooks and discourage polling because of the 120 requests/minute cap.

### 12.2 The Withings notification lifecycle

1. You **subscribe**: `POST /notify action=subscribe callbackurl=... appli=1`. Withings first sends a **HEAD** to your URL to verify it is alive (your handler must return 2xx).
2. New data arrives for a user. Withings **POSTs** a small form-encoded message: `userid`, `appli`, `startdate`, `enddate`. Note it contains **no health data**, only "go look".
3. You respond **2xx fast**. Withings retries on non-2xx (schedule: immediately, +10 s, +1 min, +1 h, +4 h) and eventually cancels a subscription that fails for ~20 days.
4. *Afterwards*, in your own time, you **fetch** the real data with the data API using the stored token for that `userid`.

This is the **"notify then fetch"** pattern. It keeps the notification tiny, keeps sensitive data off a publicly-reachable endpoint, and lets you control when and how you pull.

### 12.3 Rules for a good webhook receiver

1. **Acknowledge quickly**: do the minimum (validate, record) and return 200. Slow work causes timeouts → retries → duplicates. (Our receiver only inserts a row.)
2. **Authenticate**: verify the request is really from the provider (our `?token=`; IP allowlist; signature if offered).
3. **Be idempotent / tolerate duplicates**: retries mean you may get the same event twice. Process in a way that repeating is harmless.
4. **Expect out-of-order and missing events**: delivery is not guaranteed; Withings does not redeliver missed ones. Reconcile periodically by fetching with `lastupdate` (the timestamp of your last successful sync) to catch up.
5. **Persist before processing**: store the event, then process asynchronously. If processing crashes you still have a record to retry from (the pattern behind an **inbox table**: our `WithingsNotification`).
6. **Don't trust payload contents blindly**: parse defensively (`as_int` helper) so a malformed message doesn't 500.

### 12.4 Background jobs and queues

Anything slow (fetching data after a notification, sending email, generating reports) should not run inside the request. Instead the view **enqueues a job** and returns immediately; a separate **worker** process picks jobs off a **queue** (Redis/RabbitMQ) and runs them. Tools: **Celery**, RQ, Django-Q, Huey; or Django's own newer task framework. Scheduled/recurring jobs ("sync everyone every night") are handled by a **scheduler** (cron, Celery beat).

Our prototype does none of that: it fetches synchronously when you open the data page, and merely *records* webhooks. The next architecture step would be: webhook → enqueue "fetch data for userid X from startdate to enddate" → worker uses the stored token, calls Withings, saves results to our own tables.

### 12.5 Why store the data yourself

Fetching live on every page view is fine for a demo but poor at scale: slow pages, rate-limit exposure, no history if the provider is down, no way to run your own analysis. The **recommended architecture** in the Withings docs is exactly: sync data into *your* database via webhooks + fetch, then serve your app from your own copy. That is a **cache with a defined refresh strategy** (event-driven refresh plus `lastupdate` reconciliation).

---

## 13. Reliability: timeouts, retries, errors, concurrency

External systems fail: slow, down, rate-limited, returning garbage. Write as if every network call will eventually go wrong.

### 13.1 Timeouts

Without a timeout, `requests.post(...)` can wait **forever**, tying up a worker. Always pass `timeout=` (`TIMEOUT = 15` in `client.py`). Two kinds: *connect* timeout (establishing the connection) and *read* timeout (waiting for data).

### 13.2 Retries and exponential backoff

For transient failures (network blip, 502/503, 429), retrying is reasonable, but:

- Only retry **idempotent** or safe-to-repeat operations.
- Use **exponential backoff**: wait 1 s, 2 s, 4 s, 8 s... so you don't hammer a struggling server, plus **jitter** (random variation) so many clients don't retry in lockstep (the "thundering herd"). Withings itself does this when retrying your webhook.
- Cap attempts. Honour `Retry-After`.
- Do **not** blindly retry 4xx errors (the request itself is wrong) or the Withings token calls (the nonce/code are single-use).

### 13.3 Graceful degradation

When one part fails, keep the rest working. The data page fetches measurements, activity and sleep independently and shows an error box for the failed one while rendering the others. Contrast with "one exception → whole page 500".

### 13.4 Concurrency and race conditions

Web servers handle many requests at the same time. A **race condition** is when correctness depends on the unlucky timing of concurrent operations. A real one lurks in this project:

> Two requests arrive together with an expired token. Both call `get_valid_access_token()`, both see `is_expired`, both call Withings' refresh with the *same* refresh token. The first succeeds and rotates the token; the second now presents a retired refresh token and fails (or worse, invalidates the first).

Mitigations (not yet implemented because the prototype is single-user): serialise refreshes per user with a **database lock** (`select_for_update()` inside `transaction.atomic()`), re-check expiry after taking the lock, and keep refresh in a single background task. Know that it exists; many production OAuth bugs are exactly this.

Related terms: **atomic operation**, **locks / mutexes**, **optimistic vs pessimistic locking**, **deadlock**, **thread safety**.

### 13.5 Synchronous vs asynchronous

A **synchronous** call blocks until done; our `requests` calls make the whole request wait on Withings. **Asynchronous** code (`async`/`await`, ASGI) lets one process juggle many waiting operations. For I/O-heavy workloads async or background workers improve throughput, but add complexity. Not needed for the prototype.

### 13.6 Logging and observability

- **Logging**: record what happened (`logging` module) with levels: DEBUG, INFO, WARNING, ERROR, CRITICAL. Log events and identifiers (user id, request id), **never secrets**. Our prototype relies on `messages` and runserver console output; real systems add structured logs.
- **Metrics, tracing, alerting**: counters/graphs (error rate, latency), distributed traces across services, and alerts for when things break. Together with logs: **observability**.
- **Health checks**: a simple endpoint (`/healthz`) a load balancer pings to see if the app is alive.

### 13.7 Failure-mode thinking

For each external call, ask: *What if it is slow? Down? Returns 200 with an error body? Returns malformed JSON? Returns data twice? Returns nothing?* Each "what if" in this project has a corresponding branch: timeout, `WithingsError`, `status != 0`, `ValueError` on `.json()`, duplicate webhooks, empty lists (`{% empty %}` in templates).

---

## 14. Security checklist

| Topic | Threat | Mitigation in / for this project |
|---|---|---|
| **Secrets in git** | Credentials leak publicly | `.env` + `.gitignore`; rotate if leaked |
| **Token theft** | Attacker reads health data | Short-lived access tokens, HTTPS, encrypt at rest (todo for production), hide in admin, don't log |
| **CSRF (app)** | Forged form posts using your session | `{% csrf_token %}`, `CsrfViewMiddleware`, POST-only actions |
| **CSRF (OAuth)** | Attacker links their account to your session | Random single-use `state`, verified on return |
| **Authorization / IDOR** | User A reads B's data | Always filter by `request.user` |
| **Webhook spoofing** | Fake notifications | `?token=` check, constant-time compare, (IP allowlist) |
| **Replay** | Reusing captured requests | Single-use nonce, 30-second code, popped `state` |
| **Open redirect** | Phishing via your domain | Redirect targets come from config, not input |
| **XSS** | Injected scripts run in browsers | Template auto-escaping; avoid `|safe` on untrusted data |
| **SQL injection** | Query manipulation | ORM parameterisation; never concatenate SQL |
| **Clickjacking** | App framed by hostile page | `XFrameOptionsMiddleware` |
| **Host header attacks** | Poisoned links/caches | `ALLOWED_HOSTS` |
| **Debug leakage** | Stack traces expose config | `DEBUG=False` in production |
| **Overbroad access** | Excess blast radius | Request minimal scopes |
| **Dependency vulnerabilities** | Known CVEs in libraries | Pin versions, update regularly, audit (`pip-audit`) |
| **Data privacy** | Health data is sensitive (HIPAA/GDPR) | Collect minimum, secure storage, deletion on request, consent. See *Data protection* below |

**Defence in depth:** layer controls so no single failure is catastrophic (HTTPS *and* short tokens *and* scopes *and* encryption at rest).

**Data protection note:** health data is "special category" under GDPR and regulated by HIPAA in the US when handled for healthcare providers. A production version needs: a privacy policy and consent, a way to **disconnect and delete** a user's data on request (our Disconnect revokes access at Withings and deletes the stored tokens, but it does not delete notification logs or any other data we hold), encryption, access controls, and audit logging. Treat this as a requirement, not a nice-to-have.

**Trust boundaries:** treat everything crossing from outside as *untrusted input* (query strings, form data, webhook bodies, even third-party API responses) and validate before use.

---

## 15. Testing

### 15.1 Why and what kinds

Tests are executable specifications: they catch regressions when you change code later.

- **Unit tests**: one function in isolation (`sign()` matches a known HMAC; `real_value()` applies the power of ten).
- **Integration tests**: several pieces together (the whole Connect → callback flow through Django's URL routing, sessions, ORM).
- **End-to-end tests**: the real system including real third-party services (slow, flaky, rarely automated for external APIs).

### 15.2 Django's test tooling

- `manage.py test` creates a **separate temporary test database**, runs every `test_*` method, and destroys it, so your real data is never touched.
- `django.test.TestCase`: wraps each test in a transaction rolled back afterwards (isolation: tests don't affect each other).
- `self.client` is a fake browser: `self.client.get("/withings/connect/")`, `force_login(user)`, `.post(...)`, `.head(...)`. It runs the full middleware/URL/view stack without a network.
- `@override_settings(...)` temporarily changes settings for a test (we inject a fake client id/secret).

### 15.3 Mocking

You must not call the real Withings from automated tests (needs credentials, network, produces side effects, non-deterministic). **Mocking** replaces a dependency with a stand-in you control:

```python
with mock.patch.object(client, "exchange_code", return_value=body):
    self.client.get("/", {"code": "c", "state": state})
```

Here `exchange_code` returns canned data without any HTTP. For `_post`, we use `side_effect=fake` where `fake(path, data, access_token=None)` returns different fake JSON depending on the path. Where you patch matters: patch the name *where it is looked up* (here, attributes on the `client` module).

### 15.4 What good tests assert

- The happy path (tokens saved).
- Each *rejection* path (bad `state` → no connection created; wrong webhook token → 403).
- Pure logic with known answers (HMAC vector, `70500 × 10⁻³ = 70.5`).
- Edge cases (empty lists, `None` values).

A passing test suite built on mocks proves **your logic**; it does *not* prove the provider's real responses match your assumptions. That is exactly why, in this project, the real demo call mattered: it revealed the actual response shapes and the data's date range.

### 15.5 Manual and exploratory testing tools

- **Browser DevTools** → Network tab: inspect requests, redirects, cookies, status codes.
- **curl**: `curl -i -X HEAD "https://.../withings/webhook/?token=..."` to check your webhook the way Withings does. `-i` shows headers.
- **`manage.py shell`**: call functions and query models interactively (we used it to hit the real API with the stored token).
- **Admin site**: eyeball stored rows.
- **ngrok's inspector** (http://127.0.0.1:4040): shows every request that came through the tunnel, with headers and bodies, replayable. Invaluable for debugging webhooks.

---

## 16. Configuration, environments, deployment, operations

### 16.1 Environments

The same code runs in different **environments**: *development* (your laptop), *staging/test* (a production-like rehearsal), *production* (real users). What differs is **configuration**, not code: DB location, debug flag, secrets, domain names, third-party credentials. Withings apps typically have separate dev/prod registrations.

### 16.2 Twelve-factor style config

Keep config in **environment variables**, strictly separated from code. Our `settings.py` does `os.environ.get("WITHINGS_CLIENT_ID", "")`, populated from `.env` locally. Principle: *the same build artifact can be deployed anywhere by changing env vars.*

### 16.3 Static files

CSS/JS/images are *static* (not generated per request). In development Django serves them; in production a web server/CDN does (`collectstatic` gathers them; `STATIC_URL` sets the URL prefix). Our templates currently inline their CSS so we don't need this yet.

### 16.4 A production checklist (what changes from this prototype)

1. `DEBUG = False`; a real, private `SECRET_KEY` from the environment; tight `ALLOWED_HOSTS`.
2. PostgreSQL instead of SQLite; managed backups.
3. Run under **gunicorn/uvicorn** behind **nginx** or a platform router, with HTTPS (Let's Encrypt or platform-managed certs).
4. A **stable domain**, not an ngrok URL; update the Withings redirect + webhook URLs.
5. Secure cookies: `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, HSTS, `SECURE_SSL_REDIRECT`.
6. Encrypt stored tokens; restrict DB and admin access.
7. A task queue + worker for webhook processing and scheduled syncs.
8. Centralised logging, error tracking (e.g. Sentry), monitoring and alerts.
9. CI pipeline: run tests and linters on every push; automated deploys.
10. Per-user locking around token refresh; handling for revoked/invalid tokens (prompt the user to reconnect).
11. Real user registration and a privacy/consent flow.

### 16.5 CI/CD, containers, Git (terms you'll hear)

- **Git**: version control. Commits are snapshots; branches are parallel lines of work; a **pull request** proposes merging a branch for review. Commit code and migrations, never `.env`.
- **CI** (continuous integration): a server automatically runs tests on each change. **CD** (continuous delivery/deployment): automatically ships passing changes.
- **Docker / containers**: package the app with its exact dependencies into an image that runs identically anywhere. **Docker Compose** runs several (app + DB + Redis) together. **Kubernetes** orchestrates containers at scale.

### 16.6 Caching and scaling (for orientation)

- **Cache**: store computed/fetched results to avoid repeating work (in-memory, Redis, CDN). Hard part: **invalidation** (knowing when cached data is stale).
- **Vertical scaling**: bigger machine. **Horizontal scaling**: more machines behind a load balancer (needs the app to be **stateless**: session data in a shared store, not in one process's memory; we use DB-backed sessions, which is compatible).
- **Latency** (time per request) vs **throughput** (requests per second).

---

## 17. Glossary (A–Z)

**Access token**: short-lived credential sent with API calls to prove delegated permission.
**ACID**: Atomicity, Consistency, Isolation, Durability, the guarantees of transactional databases.
**Action (Withings)**: the `action=` parameter selecting which operation an RPC-style endpoint performs (`getmeas`, `requesttoken`, `subscribe`).
**Admin (Django)**: auto-generated management UI for models.
**API**: a defined interface through which software interacts with other software.
**API key**: static credential identifying an app.
**App (Django)**: a module of a project bundling models, views, templates (here: `integration`).
**appli (Withings)**: integer category of a notification/data type (1 weight, 4 blood pressure, 16 activity, 44 sleep).
**Asynchronous**: work that doesn't block the caller while waiting.
**Atomic**: all-or-nothing; indivisible.
**Authentication (AuthN)**: verifying who someone is.
**Authorization (AuthZ)**: deciding what an authenticated party may do.
**Authorization code**: one-time, short-lived ticket exchanged for tokens.
**Authorization server**: issues tokens after authenticating the user.
**Back-channel**: direct server-to-server communication (not via the browser).
**Backoff (exponential)**: increasing the wait between retries.
**Base64**: binary-to-text encoding; not encryption.
**Base URL**: common prefix of an API's endpoints.
**Bearer token**: token granting access to whoever holds it.
**Body (HTTP)**: payload of a request or response.
**Cache**: stored copy for faster reuse.
**Callback URL / redirect URI**: where a provider sends the user or events back to.
**CDN**: network of edge servers delivering static content close to users.
**Certificate (TLS)**: signed proof of a server's identity.
**Client (OAuth)**: the application requesting access.
**client_id / client_secret**: public ID / private password of an OAuth app.
**Confidential client**: a client able to keep a secret (server-side apps).
**Cookie**: small piece of data a browser stores and re-sends to a site.
**CORS**: browser rules restricting cross-origin requests from scripts.
**CRUD**: Create, Read, Update, Delete.
**CSRF**: forged cross-site requests exploiting an authenticated session.
**DNS**: name-to-IP lookup system.
**Decorator (Python)**: function wrapper adding behaviour (`@login_required`).
**DRY**: Don't Repeat Yourself.
**Endpoint**: a specific URL+method exposing one operation.
**Envelope**: metadata wrapper around the real payload (`{"status":0,"body":{...}}`).
**Environment variable**: named setting provided by the process environment.
**Epoch / Unix time**: seconds since 1970-01-01 UTC.
**Exception**: error object that unwinds the stack until handled.
**Foreign key**: column referencing another table's primary key.
**Grant type**: OAuth flow variety (authorization code, client credentials, refresh token...).
**Hash**: fixed-size one-way fingerprint of data.
**HEAD**: HTTP method returning headers only.
**HMAC**: keyed hash proving key possession and message integrity.
**HTTP / HTTPS**: web request/response protocol / over TLS.
**Idempotent**: repeating has the same effect as doing once.
**IDOR**: accessing objects by ID without ownership checks.
**Index (DB)**: structure speeding up lookups.
**Integration**: connecting your system to another via APIs.
**JSON**: lightweight text format for structured data.
**JWT**: signed, self-contained token format.
**Load balancer**: distributes traffic across servers.
**Migration**: versioned schema change.
**Middleware**: layer wrapping every request/response.
**Mock**: test stand-in for a real dependency.
**Model (Django)**: Python class mapped to a DB table.
**Nonce**: value valid for a single use, preventing replay.
**OAuth 2.0**: framework for delegated authorization via tokens.
**OIDC**: identity layer on OAuth 2.0.
**ORM**: maps database rows to objects.
**Pagination**: splitting large results into pages.
**PKCE**: extra protection for the authorization-code flow.
**Polling**: repeatedly asking for updates.
**Primary key**: unique row identifier.
**Principle of least privilege**: grant only the access needed.
**Query string**: `?key=value&...` part of a URL.
**Queue**: ordered list of pending jobs/messages.
**Race condition**: bug dependent on timing of concurrent actions.
**Rate limit**: cap on request frequency.
**Redirect**: 3xx response sending the client elsewhere.
**Refresh token**: long-lived credential for obtaining new access tokens.
**Replay attack**: re-sending a captured valid request.
**REST**: resource-oriented HTTP API style.
**Resource owner / server**: the user / the server holding protected data.
**Reverse proxy**: server in front of apps forwarding requests.
**Rotation (token/secret)**: replacing a credential with a fresh one.
**RPC**: calling remote procedures by name.
**Salt**: random value added before hashing passwords.
**Sandbox / demo mode**: test environment with fake data.
**Scope**: named permission requested in OAuth.
**Secret**: value whose exposure compromises security.
**Serialisation**: converting objects to a transmissible format (e.g. JSON).
**Session**: server-side per-visitor data linked by a cookie.
**Signature**: proof computed from a secret that a message is authentic.
**SQL**: language for relational databases.
**SQL injection**: attack inserting SQL via input.
**State (OAuth)**: anti-CSRF value round-tripped through the flow.
**Stateless**: server keeps no memory between requests.
**Status code**: 3-digit HTTP result.
**Synchronous**: blocking until the operation completes.
**Template**: HTML with placeholders for dynamic data.
**TLS**: encryption protocol securing HTTP.
**Token**: opaque credential representing granted access.
**Transaction**: group of DB operations committed or undone together.
**Tunnel (ngrok)**: public-to-local forwarding.
**UTC**: global reference time.
**URL encoding**: `%XX` escaping for special characters.
**Validation**: checking input meets expectations.
**Virtual environment**: isolated Python package space.
**Webhook**: provider-initiated HTTP call to your URL on an event.
**WSGI / ASGI**: Python server↔app interface (sync / async).
**XSS**: injecting scripts into pages viewed by others.

---

## 18. Where each idea lives in this project

| Concept | Where to look |
|---|---|
| Configuration from env vars / secrets | `config/settings.py` (`os.environ.get`), `.env`, `.gitignore` |
| `ALLOWED_HOSTS`, CSRF trusted origins, ngrok | `config/settings.py` |
| URL routing, `include()` | `config/urls.py`, `integration/urls.py` |
| Authorize URL building (`urlencode`, `mode=demo`) | `integration/withings/client.py` → `build_authorize_url` |
| HMAC signing | `client.py` → `sign` |
| Nonce | `client.py` → `get_nonce`, `_token_request` |
| Envelope unwrapping, timeouts, custom exception | `client.py` → `_post`, `TIMEOUT`, `WithingsError` |
| Code→token exchange / refresh | `client.py` → `exchange_code`, `refresh_tokens` |
| value × 10^unit decoding | `client.py` → `real_value`, `MEASURE_TYPES` |
| Pagination (`more`/`offset`) | `client.py` → `_paginate` |
| OAuth `state` generate/verify | `views.py` → `withings_connect`, `withings_callback` |
| Sessions | `request.session[...]` in `views.py` |
| `@login_required`, `@require_POST`, `@csrf_exempt` | `views.py` |
| Post/Redirect/Get, flash messages | `views.py` (`redirect`, `messages`) |
| Token expiry, rotation, lazy refresh | `models.py` → `is_expired`, `update_from_token_body`, `get_valid_access_token` |
| One-to-one relationship, `CASCADE` | `models.py` → `WithingsConnection.user` |
| JSONField raw payload, index | `models.py` → `WithingsNotification` |
| Webhook (HEAD/POST, token check, fast ack) | `views.py` → `withings_webhook` |
| Subscribe call | `client.py` → `subscribe`; `views.py` → `withings_subscribe` |
| Manage subscriptions (list / update / revoke) | `client.py` → `list_subscriptions`, `update_subscription`, `revoke_subscription`; `views.py` → `withings_unsubscribe`, `withings_update_subscription` |
| Revoking access at the provider | `client.py` → `revoke_access`; `views.py` → `withings_disconnect` |
| Drill-down pages, SVG waveform charts | `views.py` → `withings_intraday`, `withings_sleep_detail`, `_signal_page`, `_polyline`; `templates/integration/detail.html` |
| Defensive parsing of API quirks (`[]` vs `{}`, missing `body`) | `client.py` → `_post`, `get_goals` |
| Graceful degradation per section | `views.py` → `fetch_all` in `withings_data` |
| Fallback when no recent data, row cap | `views.py` → `withings_data`, `ROW_LIMIT` |
| Template escaping, `{% csrf_token %}`, `{% empty %}` | `templates/integration/*.html` |
| Hiding credentials in admin | `integration/admin.py` |
| Mocked tests, `override_settings`, test client | `integration/tests.py` |
| Migrations | `integration/migrations/` |

### Suggested learning path with this codebase

1. Run the app, open the browser DevTools Network tab, click **Connect with demo user**, and watch the redirects and cookies (Chapters 3, 6, 7).
2. Read `client.py` top to bottom, then `views.py`, then `models.py`, matching each function to the chapter that explains it.
3. Open `manage.py shell` and try: `WithingsConnection.objects.first()`, `.expires_at`, `.is_expired`, then compute an HMAC by hand with `hmac.new(...)` (Chapters 8, 9).
4. Open the ngrok inspector at http://127.0.0.1:4040 and `curl -i -X HEAD` your webhook URL with and without the token (Chapters 12, 14).
5. Read `tests.py`; break something on purpose (e.g. change the signature order) and watch which test fails (Chapter 15).
6. Then tackle the known gaps in order: per-user refresh locking (13.4), token encryption (7.8), background fetch after webhooks (12.4), public sign-up.

---

## 19. Withings scopes: what each one offers

A **scope** is a permission the user approves on the Withings consent screen. The app asks for them in `WITHINGS_SCOPES` (`.env`). This project requests `user.info,user.metrics,user.activity`. Endpoint lists are from the Withings "Authorization URL" developer guide.

| Scope | What it covers | Endpoints | Where it shows in this app |
|---|---|---|---|
| `user.metrics` | Health measurements, heart recordings, stethoscope data, goals | Measure `getmeas`; Heart v2 `list`, `get`; Stetho v2 `list`, `get`; User v2 `getgoals`; Measure v2 `confirmuser` | Measurements, ECG, stethoscope, goals |
| `user.activity` | Physical activity and sleep | Measure v2 `getactivity`, `getintradayactivity`, `getworkouts`; Sleep v2 `get`, `getsummary` | Daily activity, minute-by-minute page, workouts, sleep summaries, sleep stages page |
| `user.info` | Account info, linked devices, goals, device linking | User v2 `get`, `getdevice`, `getgoals`, `link`, `unlink` | Linked devices, goals |
| `user.sleepevents` (not requested) | Bed-in / bed-out / inflate-done notifications only | Notify `list`, `subscribe` | Not used |

**Notify (webhooks) also needs a scope:** `user.activity` or `user.metrics` allow `subscribe`, `get`, `list`, `update`, `revoke`; `user.info` and `user.sleepevents` allow only `list` and `subscribe`.

**Things to remember**

- Access is per scope: if a user did not grant one, calls that need it fail with a Withings error status (shown in that section's red box).
- A scope is not a plan gate. `user.metrics` includes ECG and stethoscope signals, but the raw signals and AFib results may also need Withings' Advanced Biomarkers plan.
- Changing `WITHINGS_SCOPES` only takes effect after the user disconnects and connects again.

---

## 20. Change log: full endpoint coverage (Dec 2026)

Extended the prototype from three data calls to the full set of Public API endpoints we could confirm.

**Client (`integration/withings/client.py`)**

- `_post` now returns `{}` when Withings omits `body` (revoke and Notify replies are just `{"status": 0}`).
- OAuth2: `revoke_access` (signed with nonce + HMAC).
- Measure / Sleep: `get_workouts`, `get_intraday_activity`, `get_sleep_detail`.
- Heart / Stetho: `list_heart_recordings`, `get_heart_signal`, `list_stetho_recordings`, `get_stetho_signal`.
- User: `get_user_info`, `get_devices`, `get_goals` (coerces Withings' `[]` into `{}` when no goals are set).
- Notify: `list_subscriptions`, `get_subscription`, `update_subscription`, `revoke_subscription` (plus the existing `subscribe`).

**Views, URLs, templates**

- Data page: new sections for workouts, ECG, stethoscope, linked devices, goals and active subscriptions. Each section loads independently, so one failure shows an error box instead of breaking the page.
- New detail pages (shared template `detail.html`): `/withings/intraday/`, `/withings/sleep-detail/`, `/withings/ecg/`, `/withings/stethoscope/`, with inline SVG charts for HR and waveforms.
- Subscription management: `/withings/unsubscribe/` (Notify revoke) and `/withings/subscription/update/` (re-point to the current webhook URL, then verify with Notify get). The secret `?token=` is never rendered in HTML.
- Disconnect now calls Withings `revoke` first, then deletes tokens locally (it still deletes locally if the revoke fails).
- Subscribe button now also covers ECG (appli 54) and stethoscope (appli 61).
- Token failures now show a clear "session expired, disconnect and reconnect" message.

**Bugs found while testing against the real API**

- A stale connection whose refresh token Withings rejected (`status=503 invalid refresh_token`): fixed by disconnecting and reconnecting.
- `getgoals` returned a list instead of a dict, which crashed the data page: fixed in the client and the view.
- A blank page at the ngrok URL was ngrok's free-tier warning page being blocked in the browser (ad blocker / network), not a Django problem.

**Not implemented**

- `confirmuser`, `link`, `unlink`, `activate` (parameters unconfirmed; device-pairing / SDK calls).
- `listusers`, `getdemoaccess` (not found in the docs; the demo user works through `mode=demo`).
- Bed-in / bed-out / inflate-done subscriptions (appli numbers unconfirmed; would need the `user.sleepevents` scope).
- The webhook still only records notifications; it does not fetch new data.

**Tests:** 28 tests pass (`python manage.py test`), including new ones for every added client function and view.
