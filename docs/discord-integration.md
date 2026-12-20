# Discord integration: hosted bot and Discord Activity

Status: proposal · 2026-12-20

How the Futures Desk could be used by the team inside our Discord server, with each
member seeing their own positions and limits from their own exchange accounts. This
document covers two options in depth:

- **Option 3 – Hosted bot:** a Discord bot with slash commands. Members connect their
  exchange API keys once; the bot fetches their data and answers in Discord.
- **Option 4 – Discord Activity:** the existing viewer page runs inside Discord as an
  embedded app, behind Discord login.

Both need the same backend. Building option 3 first means option 4 mostly reuses its
backend and adds a front end.

> The other two options, kept here for comparison: (1) each member runs the app
> locally and posts summaries to a channel through a webhook; (2) each member runs
> the fetcher locally and pushes only the resulting data, never keys, to a shared bot.
> Both keep keys off our server, and options 3 and 4 do not. The rest of this document
> assumes we accept that trade-off in exchange for zero setup on members' machines.

---

## 1. What changes when we hold the keys

Today, each person's keys stay in their own `.env` file. With a hosted bot, **one
server holds every member's keys**. That changes the risk:

| Risk | Impact | Mitigation |
|---|---|---|
| Server or database compromised | All members' balances and positions leak | Read-only keys only (see 4.1), encryption at rest with the master key kept outside the database, IP-bound keys |
| A key with trade or withdraw permission gets stored | Funds at risk | Check the key's permissions on connect and reject anything beyond read |
| Keys appear in logs, errors or Discord messages | Silent leak | Never log request headers or bodies, redact secrets in error messages, collect keys only through private forms (see 4.2) |
| Operator access | The admin can read members' trading data | State this openly in `/privacy`, keep access logs, decrypt only inside the fetch path |
| Member leaves the server | Stale keys stay stored | Delete their keys and data automatically when they leave the server, and on `/disconnect` |

**Rule:** the bot accepts only keys that can read. A leak should cost us privacy, never
funds.

---

## 2. Shared backend

```
                   ┌──────────────────────── our host (fixed outgoing IP) ────────────────────────┐
 Discord ──► bot   │  bot process (discord.py)          API (FastAPI)                             │
 slash commands    │      │                                  │  ▲                                  │
                   │      ▼                                  ▼  │ Discord login                   │
 Discord ──►       │  desk service ── fetchers (BloFin, OKX, Hyperliquid, GMGN) ──► exchange APIs  │
 Activity iframe ─►│      │            (src/fetch_data.py classes, one instance per member)        │
 (via Discord      │      ▼                                                                       │
  proxy)           │  store: members, encrypted keys, cached desk data, privacy settings, alerts   │
                   └──────────────────────────────────────────────────────────────────────────────┘
```

### 2.1 Reusing today's code

The exchange classes in `src/fetch_data.py` read their keys from environment variables.
To serve several members, each class should take its credentials as arguments,
e.g. `OKX(key, secret, passphrase, base_url)`. `build()` then becomes
`build(credentials) -> dict`, called once per member. The output format stays the same,
so `viewer.html` and the snapshot feature keep working.

### 2.2 Data format v2

Desk data needs to say whose it is. Add an `owner` field and bump `schema_version` to 2:

```json
{
  "schema_version": 2,
  "owner": {"discord_id": "123…", "display_name": "trader1"},
  "generated_at": "…",
  "accounts": […], "positions": […], "limit_orders": […]
}
```

### 2.3 Store

SQLite is enough for a team; Postgres if we expect many members or several bot instances.

| Table | Contents |
|---|---|
| `members` | Discord user ID, server ID, created date, privacy settings |
| `credentials` | member, exchange, encrypted key material, base URL, verified permission, last successful use |
| `desk_cache` | member, latest desk JSON, fetched at (short cache, see 2.4) |
| `alerts` | member, kind (limit near fill, SL hit, TP hit), threshold, channel or DM |
| `audit_log` | who connected or removed which exchange, admin access; never secrets |

### 2.4 Fetching and rate limits

- **On demand, with a cache:** `/desk` serves cached data if it is less than 15–30 s old,
  otherwise it fetches. This keeps us well inside exchange rate limits even if the whole
  team runs commands at once.
- **Background refresh:** only for members with alerts turned on, every 30–60 s.
- **Discord timing:** Discord expects a reply to a slash command within about 3 seconds.
  The bot should defer immediately ("thinking…") and edit the reply once the fetch
  completes.
- **Isolation:** one failing exchange or member must not block others. Keep today's
  behaviour of returning `status: "error"` for that account only.

---

## 3. Option 3 – Hosted bot

### 3.1 Commands

| Command | Who sees the reply | What it does |
|---|---|---|
| `/connect <exchange>` | Only the member | Opens a private form for the key fields (see 4.2), checks the key and its permissions, stores it encrypted |
| `/disconnect <exchange \| all>` | Only the member | Deletes keys and cached data |
| `/desk` | Only the member | Equity, uPnL, open positions with SL / entry / mark / TP |
| `/fills [n]` | Only the member | The *n* limits closest to filling, like the "Closest to fill" panel |
| `/share [positions \| fills]` | The channel | Posts a card filtered by the member's privacy settings (see 3.3) |
| `/team fills` | The channel | Closest-to-fill limits across members who opted in, per symbol |
| `/alerts …` | Only the member | E.g. "DM me when a limit is within 1 %" or "when price crosses my SL/TP" |
| `/privacy` | Only the member | What is shared publicly, what the operator can see, how to delete everything |

Replies marked *only the member* are Discord ephemeral messages: they are visible only to
the person who ran the command and disappear from their view later. Nothing private is
posted to the channel unless the member runs `/share`.

### 3.2 Output

Discord messages can't run our HTML, so the bot sends one of:

- **Embeds** (text blocks with fields): quick to build, readable on mobile, limited
  layout.
- **Rendered images:** the bars from `viewer.html` drawn with Pillow or matplotlib and
  attached as a PNG. This looks like the desk, but is more work.

Start with embeds and use images for `/share` and `/desk` later.

### 3.3 Privacy levels for sharing

Each member picks what `/share` and `/team` may reveal:

| Level | Shows |
|---|---|
| `symbols` | Symbol, side, distance to fill / to SL / to TP in % |
| `levels` (default) | The above plus entry, SL, TP, limit prices |
| `full` | The above plus size, leverage, uPnL, equity |

Many traders are happy to share setups but not size or account value. The default
should never reveal amounts.

### 3.4 Effort

| Step | Work | Rough size |
|---|---|---|
| Refactor fetchers to take credentials (2.1) and add schema v2 | Small change plus tests | 0.5 day |
| Store, encryption, key verification (2.3, 4.1, 4.3) | Most of the security work | 1.5–2 days |
| Bot: `/connect`, `/disconnect`, `/desk`, `/fills`, `/privacy` with embeds | Core | 2 days |
| `/share`, `/team`, privacy levels | | 1 day |
| Alerts with background refresh | | 1–1.5 days |
| Hosting, deploy, monitoring, backups | | 1 day |

About **7–8 working days** for a solid first version, alerts included.

---

## 4. Security details

### 4.1 Read-only keys, verified

On `/connect`, the bot makes one read call before storing anything:

- **OKX:** `GET /api/v5/account/config` returns the key's permissions (`perm`).
  Accept only `read_only`; reject `trade` or `withdraw`.
- **BloFin:** if the API doesn't expose key permissions, require the member to confirm
  "read-only key" in the form, and say in `/privacy` that we cannot verify it.
- **Hyperliquid:** only a public wallet address, no secret. Nothing to protect beyond
  privacy.
- **GMGN:** no public API today. Not supported by the hosted bot until one exists.

Also ask members to **bind the key to our server's IP address** where the exchange
allows it (OKX and BloFin both offer IP restrictions). A stolen key is then useless from
anywhere else. This needs a host with a fixed outgoing IP. Check each exchange's
current rules on unbound keys, since some expire or restrict them.

### 4.2 Collecting keys

- **Only** through a Discord pop-up form (a *modal*) opened by `/connect`. The
  submitted values go straight to the bot and never appear in a channel.
- Discord form fields **can't hide their input** like a password field: the member sees
  the secret on their own screen while typing. Tell them so, and suggest pasting it
  rather than typing it.
- If a member pastes a key into a channel or DM by mistake, the bot should delete the
  message if it can and tell them to revoke the key at the exchange immediately.
- In option 4, the key form can live in the Activity instead, with real password fields
  (see 5.4).

### 4.3 Encryption at rest

- Encrypt each secret with a **master key that is not stored in the database or the
  repo**. Keep it in the host's secret manager or as an environment variable injected
  at deploy time.
- Use an authenticated encryption scheme, e.g. `cryptography`'s Fernet or AES-GCM.
  Add a per-member data key (envelope encryption) if we later want to rotate keys
  without re-encrypting everything.
- Decrypt only inside the fetch call. Never cache decrypted secrets, return them in API
  responses, or include them in exception messages.

### 4.4 Operational rules

- Bot token, Discord client secret and the master key live only in the deploy
  environment, never in git. Keep `.env` git-ignored as it is today.
- Logs: request paths and status codes only, never headers or bodies.
- Backups contain encrypted keys only; the master key is backed up separately.
- When a member leaves the server, or 90 days pass without use, delete their keys and
  data and DM them.
- Members are in the EU, so GDPR applies: say what we store, why and for how long in
  `/privacy`, and make `/disconnect all` a real delete.
- Check the exchanges' API terms on third parties holding keys before inviting the whole
  team.

---

## 5. Option 4 – Discord Activity

An *Activity* is a web page that runs inside Discord in an embedded frame. Members
launch it from the app launcher in a voice or text channel, on desktop and mobile. We
would reuse `viewer.html` almost as-is.

### 5.1 How it fits

```
Discord client ── iframe ──► https://<app-id>.discordsays.com  (Discord's proxy)
                                    │  URL mappings set in the Developer Portal
                                    ▼
                         our host: static viewer + API (same backend as section 2)
```

- **Discord Embedded App SDK:** the page uses `@discord/embedded-app-sdk` to talk to
  the Discord client.
- **Network:** Discord's content security policy blocks requests to arbitrary domains.
  Every API call goes through the Discord proxy, using the URL mappings configured for
  the app.

### 5.2 Login flow

1. The page starts the SDK and calls `authorize` with the `identify` scope. Discord
   shows a consent prompt once.
2. The page sends the returned code to our API. The server exchanges it for an access
   token with the client secret, which never reaches the browser.
3. The page calls `authenticate` with the token. Our API then knows the member's Discord
   ID and returns only their data (plus team data they're allowed to see).

### 5.3 Changes to the viewer

- Replace `fetch("data.json")` with authenticated calls such as `GET /api/desk` and
  `GET /api/team/fills`.
- Replace the **Source** dropdown with *My desk* / *Team* views. Snapshots become
  per-member and stored on the server.
- **Fetch now** becomes a rate-limited `POST /api/desk/refresh`.
- Layout for narrow screens: the Activity panel can be small, especially on phones.

### 5.4 What option 4 adds over the bot

| | Bot (option 3) | Activity (option 4) |
|---|---|---|
| Look | Embeds or images | The full desk with bars, filters and live refresh |
| Key entry | Pop-up form, visible input | A real form with password fields and inline validation |
| Team view | Text cards | An interactive "Closest to fill" across members |
| Shared viewing | — | Several members in a voice channel see the Activity together, e.g. during a trading call |
| Effort | Lower | Higher; needs option 3's backend first |

### 5.5 Effort

Assuming the backend from section 2 exists:

| Step | Rough size |
|---|---|
| Register the Activity and URL mappings, add the SDK, login flow | 1 day |
| Viewer changes and API endpoints (5.3) | 1.5–2 days |
| Key-management screens with permission checks | 1 day |
| Team view and testing on mobile | 1 day |

About **4–5 working days** on top of option 3.

---

## 6. Suggested plan

1. **Prepare:** refactor the fetchers to take credentials and add schema v2 (2.1, 2.2).
   This is useful even if we stay local.
2. **Bot core:** `/connect` with permission checks and encryption, `/desk`, `/fills`,
   `/privacy`, `/disconnect`. Pilot with 2–3 members on OKX and Hyperliquid.
3. **Team features:** `/share`, `/team fills`, privacy levels, then alerts.
4. **Activity:** once the bot is stable, the embedded desk and key management.

**Decisions needed before starting:**
- Are we willing to hold members' keys at all? If not, go with option 2 from the
  overview instead.
- Where to host: we need a fixed outgoing IP for key IP-binding.
- Who has admin access to the server and database.
- Default privacy level for sharing.
