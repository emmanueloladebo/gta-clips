# Clipper Access Management & Activity Tracking

Status: proposed, not implemented.
Author: General Manager, with inputs from CTO, Product Manager, Database Engineer.

---

## 1. What is actually broken today

Verified by reading the code, not assumed.

| # | Problem | Where | Impact |
|---|---|---|---|
| 1 | Full cost breakdown is visible to every logged-in user | `apps/web/src/components/OverviewView.tsx:267-311` | Clippers see Deepgram minutes, total spend, projected monthly, and per-line costs |
| 2 | The cost API is open to any authenticated user | `apps/api/routes/metrics.py:90-94` (`require_current_user`, not admin) | Hiding the card is cosmetic; a clipper can still read `/api/metrics/cost` |
| 3 | Streamers tab hands clipper accounts every mutation control | `apps/web/src/App.tsx:323-334` | Add / delete / edit / toggle-recording buttons render for clippers. The API returns 403, so it is broken UI rather than a breach, but it looks untrustworthy |
| 4 | Nothing records a login | `apps/api/routes/auth.py:53-66` | No way to answer "when did this person last log in" |
| 5 | Nothing records a download | `apps/api/routes/clips.py:397` | No way to know who is actually using what they were given |
| 6 | `AuditEvent` only records admin actions | `apps/api/routes/auth.py:119,158,183` | One-sided audit trail: we log what we do, not what clippers do |
| 7 | No trial or expiry concept anywhere | `packages/shared/models.py:26-39` | Access is permanent until manually deleted |
| 8 | No migration tool | `packages/shared/database.py:41` uses `create_all` | `create_all` creates missing tables but never adds columns to existing ones |

Point 8 shapes the design. Adding columns to `users` would need hand-written `ALTER TABLE`
on a live database. Section 2 avoids that entirely.

---

## 2. Data model (two new tables, no changes to existing tables)

Both are created automatically by `create_all` on the next API start, so the live database
needs no manual SQL.

### `activity_events`

| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| user_id | FK users.id, nullable | null for system events |
| actor | string(100) | username at time of action, survives user deletion |
| action | string(64) | e.g. `clip.downloaded` |
| target_type | string(32) | `clip`, `streamer`, `session`, `auth` |
| target_id | string(64) | nullable |
| metadata | JSON | small, non-secret context |
| ip_address | string(64) | from `request.client.host`, behind Caddy use `X-Forwarded-For` |
| user_agent | string(255) | truncated |
| created_at | timestamptz | indexed |

Indexes: `(user_id, created_at desc)`, `(action, created_at desc)`.

### `access_grants`

| Column | Type | Notes |
|---|---|---|
| id | int PK | |
| user_id | FK users.id, cascade | |
| access_type | string(16) | `standard` or `trial` |
| starts_at | timestamptz | |
| expires_at | timestamptz, nullable | null = never expires |
| created_by | string(100) | admin username |
| revoked_at | timestamptz, nullable | explicit revoke |
| note | text, nullable | why this person has access |

One active grant per user: the newest row with `revoked_at IS NULL`.

`last_login_at`, `last_seen_at` and `clips_downloaded` are **derived by query** from
`activity_events`, not stored. One less thing to keep in sync.

---

## 3. Event taxonomy

Small and deliberate. Every event answers a question the owner actually asked.

| Action | Fired from | Answers |
|---|---|---|
| `auth.login_success` | `auth.py` login | Last login, who is active |
| `auth.login_failed` | `auth.py` login | Wrong password attempts, guessing |
| `auth.logout` | new endpoint + UI | Session length |
| `auth.trial_expired` | worker sweep | Proof the sweep ran |
| `clip.viewed` | `clips.py` detail route | Who is browsing |
| `clip.downloaded` | `clips.py:397` | Who is actually taking clips |
| `clip.approved` / `clip.rejected` | `clips.py` review route | Quality signal per clipper |
| `clip.headline_edited` | re-render route | Effort per clipper |
| `clip.published` | `publish_worker` | Delivery |
| `streamer.viewed` | `streamers.py` detail | Which streamers get attention |

Not logged: page views, polling, `/me`, health checks. They would drown the signal.

---

## 4. Trial access

Creating a clipper gets an access type:

- **Standard** — no expiry.
- **Trial** — `expires_at = now + N hours`. Default 24h, admin can pick 24h / 72h / 7d.

Enforcement in three places, ordered by importance:

1. **Login** rejects an expired grant with a clear message, not a generic 401.
2. **`require_current_user`** checks expiry on every request, so a trial that expires
   mid-session is cut off on the next action rather than lingering until logout.
3. **Worker sweep** (every 5 min) flips `is_active = false` and writes `auth.trial_expired`,
   so state is correct even if nobody touches the API.

Expiry disables, it does not delete. Data, clips and history survive, so a trial can be
converted to standard without re-creating the account.

---

## 5. Admin UI

Extend the existing **Settings → Team & Clipper Access** panel. No new tab.

Per person, one row:

```
clipper name        TRIAL · 18h left        last login 2h ago
email              3 downloads · 12 viewed    created 6 Dec
```

Actions per row: create trial, extend, convert to standard, reset password,
deactivate, delete, view activity.

Activity drawer: last 50 events for that person, newest first, plain language.

---

## 6. What clippers stop seeing

| Item | Today | After |
|---|---|---|
| Cost per clip card | Visible with full breakdown | Removed |
| Cost API | Any user | Admin only |
| Scratch storage card | Visible with GB limits | Admin only |
| Streamer add/edit/delete/toggle | Visible, fails with 403 | Hidden |
| Publishing, Storage, Settings tabs | Already hidden | Unchanged |

Replaced by one card that shows only the clipper's own numbers.

---

## 7. Rollout

1. Schema: two new tables, created on API start. Harmless if nothing uses them.
2. API: event writes, trial enforcement, cost endpoint made admin-only.
3. UI: admin panel, hidden admin-only cards, clipper replacement card.
4. Deploy as one image so the UI never calls an endpoint that is not there yet.

Rollback is the previous image. The new tables stay but nothing reads them.

---

## 8. Open questions

Answered by the owner before building:

1. Trial expiry behaviour — **disable login, keep the account and history**.
2. What the clipper sees in place of the cost card — **their own usage numbers only**
   (streamers, clips available, clips downloaded, last login). No money, no breakdown.
3. Streamers tab — **read-only, only their streamers**, no add/edit/delete/record controls.

---

## 9. Implementation record

Built and verified locally. Not yet deployed.

### Schema

Two new tables in `packages/shared/models.py`. `create_all` creates them on the next
API or worker start, so no manual SQL and no change to `users`.

- `access_grants` — `user_id`, `access_type` (`standard` | `trial`), `starts_at`,
  `expires_at`, `created_by`, `revoked_at`, `note`. One open row per user; changing
  terms revokes the old row and inserts a new one, so the history explains itself.
- `activity_events` — `user_id`, `actor`, `action`, `target_type`, `target_id`,
  `metadata_json`, `ip_address`, `user_agent`, `created_at`. Append-only, indexed on
  `(user_id, created_at)` and `(action, created_at)`.

Login times, download counts and last-seen are **derived by query** from
`activity_events`, never stored twice.

### Files

| File | Change |
|---|---|
| `packages/shared/models.py` | `AccessGrant`, `ActivityEvent` |
| `packages/shared/activity.py` | New. Event recording, grant helpers, activity summary |
| `packages/shared/schemas.py` | Access + activity fields on `UserResponse`; trial fields on clipper create/update |
| `apps/api/auth.py` | Expiry enforced on every authenticated request and on token-based downloads |
| `apps/api/routes/auth.py` | Trial creation, extend, convert, reset, delete, activity endpoint; login events |
| `apps/api/routes/clips.py` | Records view, download, approve, reject |
| `apps/api/routes/streamers.py` | Records streamer views |
| `apps/api/routes/metrics.py` | `/cost` is now admin-only |
| `workers/access_worker.py` | New. Five-minute sweep deactivates lapsed trials |
| `workers/runner.py` | Runs the sweep alongside the other loops |
| `apps/web/src/format.ts` | New. `relativeTime`, `timeLeft`, `actionLabel` |
| `apps/web/src/components/SettingsView.tsx` | Trial controls, activity metrics per person, activity drawer |
| `apps/web/src/components/OverviewView.tsx` | Cost card is admin-only; clipper gets a "Your access" card |
| `apps/web/src/components/StreamersView.tsx` | Read-only for clippers |
| `apps/web/src/App.tsx` | Two-phase loading: core data for everyone, operator data only for admins |
| `tests/test_access_grants_and_activity.py` | New. 8 tests covering expiry, the sweep, the trail, and the cost lockout |

### Behaviour notes worth knowing

- Trial length options in the UI: 24 hours, 72 hours, 7 days, 14 days. Extending
  restarts the window from now rather than adding to the remaining time, which is
  easier to reason about and to explain.
- Expiry is enforced in three places: login, every authenticated request, and the
  worker sweep. The sweep exists so stored state is correct even if nobody logs in.
- Deactivating a lapsed trial never deletes clips or history. Converting to standard
  re-enables the account in the same action.
- A clipper's browser no longer requests admin endpoints at all, so a clipper session
  produces no forbidden requests and no console noise.
- Recorded events are: login success, login failure, logout, trial expired, clip
  viewed, clip downloaded, clip approved, clip rejected, streamer viewed, and the four
  admin account actions. Page views and polling are deliberately not recorded.

### Known follow-ups

1. ~~`/api/auth/register` is still public.~~ **Fixed.** Registration now returns 403
   unless the caller is an admin, or `ALLOW_SELF_REGISTRATION=true` is set.
2. ~~The admin password in `infra/setup_admin_and_cleanup.py` is still plaintext, and
   that script deletes clips and publish jobs if run.~~ **Fixed.** The script reads
   `ADMIN_PASSWORD` from the environment, only deletes mock rows behind
   `--cleanup-mock-clips`, and the old copy was removed from the server. The admin
   password was rotated on the live database.
3. Existing accounts have no grant row. They are treated as standard, permanent access,
   which is correct for today but means the admin list should be reviewed once after
   deploying so nobody is left on an unintended footing.

### Boundary review after the first deploy

Verifying with a real trial account exposed four operator endpoints that any signed-in
user could reach. They are now admin-only at the API, not just hidden in the UI:

| Endpoint | Was | Why it mattered |
|---|---|---|
| `GET /api/storage/usage` | any user | R2 and disk capacity is operator data |
| `POST /api/storage/cleanup` | any user | deleted files |
| `GET /api/audit` | any user | full history across every account |
| `GET/PATCH /api/permissions` | any user | a clipper could mark themselves authorised |
| `GET /api/health/blockers` | no auth | named which integrations were still mocked |

`GET /api/health` stays public so deploys and monitoring work without a token. It keeps
the `blockers` key but returns an empty list unless the caller is an admin.

Live verification with a throwaway trial account: all five refusals returned 403, admin
access returned 200, and the clipper UI loaded with no console errors and only four tabs
(Overview, Streamers, Collections, Review). The throwaway account was deleted afterwards.
Tests: 86 passed, same 5 pre-existing failures.
