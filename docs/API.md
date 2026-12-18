# JSON API

Complete reference for what the server exposes (`src/web.py`, with the JSON built by
`src/api.py`). Three clients read it, or will read it, as is:

- the current web app (`web/static/js/`, see [FRONTEND.md](FRONTEND.md));
- its future React version;
- a future iOS widget (see [For the iOS widget](#for-the-ios-widget)).

**Any change to the JSON shape must be reflected here**, and covered by
`tests/test_web.py`.

The server only reads the files produced by the collector (`data/`): an API call
**never** triggers a request to ADE. The data changes at most 16 times a week, when the
timer runs (see [DEPLOY.md](../DEPLOY.md)).

**Groups.** The server serves every group listed in the `[groups]` section of
`config.toml` (`INFO1D2`, `INFO1D1`...). Data routes take a required `group` parameter,
and `GET /api/groups` returns the list. A group missing from the configuration returns
`404`: a visitor cannot make the server query ADE for another group.

## Contents

- [Routes at a glance](#routes-at-a-glance)
- [Conventions](#conventions): dates, days, missing values, errors
- [Authentication](#authentication)
- [The `course` object](#the-course-object)
- [`GET /api/groups`](#get-apigroups)
- [`GET /api/status`](#get-apistatus)
- [`GET /api/next`](#get-apinext)
- [`GET /api/courses`](#get-apicourses)
- [`GET /api/changes`](#get-apichanges)
- [TypeScript types](#typescript-types)
- [For the iOS widget](#for-the-ios-widget)
- [Evolving the API](#evolving-the-api)

## Routes at a glance

| Method | Path | Auth | Response | Purpose |
|---|---|---|---|---|
| `GET` | `/` | cookie, otherwise `303` to `/login` | HTML | The web app (`web/index.html`) |
| `GET` | `/login?code=` | none (`303` to `/` if already signed in) | HTML | Sign-in form (`code` pre-fills it: invitation link) |
| `POST` | `/login` | none | `303` to `/` with the cookie, or an HTML page with `401` / `429` | Sign in |
| `POST` | `/logout` | none | `303` to `/login` | Sign out |
| `GET` | `/static/...` | none | files | CSS, JS, icons, manifest (no data) |
| `GET` | `/api/groups` | cookie | JSON | Available groups |
| `GET` | `/api/status?group=` | cookie | JSON | Data freshness, last collection |
| `GET` | `/api/next?group=` | cookie | JSON | Current and next course |
| `GET` | `/api/courses?group=&from=&to=` | cookie | JSON | Courses over a date range |
| `GET` | `/api/changes?group=&days=` | cookie | JSON | Recent changes |

Which screen of the web app uses which route:

| Screen | Routes |
|---|---|
| Group picker (first launch, Settings > Group) | `/api/groups` |
| Status bar (top of every screen) | `/api/status` |
| Next course | `/api/next` |
| Day, Week | `/api/courses` (always a full week, Monday to Sunday) |
| Changes, and the dot on the settings icon | `/api/changes` |

`/docs` and `/openapi.json` (FastAPI's automatic documentation) are disabled: this file
replaces them.

## Conventions

### Date-times: UTC, ISO 8601

Every instant is in **UTC**, to the second, with the offset written `+00:00` (never
`Z`), always in exactly this form:

```
2026-11-19T07:00:00+00:00
```

The server measures its own instants (`now`, `fetched_at`, `detected_at`...) to the
microsecond, but the API truncates them to the second (`iso()` in `src/api.py`), so a
client only has one format to decode. In JavaScript: `new Date(text)`. In Swift:
`.iso8601` (see [For the iOS widget](#for-the-ios-widget)).

**Display**: always convert to `Europe/Paris`, whatever the device's time zone, with the
language's own tools (`Intl.DateTimeFormat` with `timeZone: "Europe/Paris"`,
`TimeZone(identifier: "Europe/Paris")`). Never hard-code `+1` or `+2`: daylight saving
time would break it twice a year.

### Days: `YYYY-MM-DD`, in Paris

`from`, `to`, `window.start`, `window.end`, `from_day` and `to_day` are calendar dates
without a time, **interpreted in Paris**. A course belongs to the day (in Paris) on which
it starts. For example, a course at 00:30 on 19/11 in Paris starts at 23:30 UTC on
18/11, and belongs to 19/11.

### Missing values

- A text field that can be missing is `null`, never `""`.
- A list is always a list, possibly empty, never `null`.
- Every documented field is always present in the response.

### Compatibility

- A client must **ignore fields it does not know**: new ones can be added without notice.
- Enumerations (change kinds, `type`, `building`...) can grow. A client must display
  something reasonable for an unknown value (or ignore it), and never crash.

### Headers

- `/api/*`: `Content-Type: application/json`, `Cache-Control: no-store` (the data
  contains teacher names, so neither the browser nor a proxy keeps it).
- Every response: a strict `Content-Security-Policy`, `X-Content-Type-Options`,
  `Referrer-Policy`, `Strict-Transport-Security`, `X-Robots-Tag: noindex, nofollow`
  (invite-only site). What this means for the front-end code: see
  [FRONTEND.md](FRONTEND.md#constraints-set-by-the-server).

### Errors

API errors are JSON with a `detail` field. Messages are in French, as shown to users:

| Code | When | Body |
|---|---|---|
| `400` | `/api/courses`: `to` before `from`, or more than 62 days apart | `{"detail": "Il faut from <= to, sur 62 jours au plus"}` |
| `401` | No session cookie, invalid or expired cookie, or revoked access code | `{"detail": "Connexion requise"}` |
| `404` | `group` is not in `[groups]` | `{"detail": "Groupe inconnu"}` |
| `422` | Missing or malformed parameter (`group` omitted, `from=yesterday`, `days=0`) | `{"detail": [ ... ]}` (a **list**, see below) |
| `503` | `/api/courses`, `/api/next`: no collection has succeeded yet for this group | `{"detail": "Aucun snapshot pour ce groupe : lancer src/collect.py"}` |

The `422` comes from FastAPI: there, `detail` is a list of objects, one per rejected
parameter.

```json
{"detail": [{"type": "greater_than_equal", "loc": ["query", "days"],
             "msg": "Input should be greater than or equal to 1", "input": "0", "ctx": {"ge": 1}}]}
```

Expected client behaviour:

| Code | What to do |
|---|---|
| `401` | Go to `/login` (web app), or ask the user to sign in again (widget) |
| `404` | The stored group was removed from the configuration: show the group picker again |
| `503` | Show "no data yet" |
| `400`, `422` | Client bug: the request is malformed |
| other `5xx` | Show an error with a "Retry" button |

## Authentication

The site is invite-only: **one access code per person** (`ABCD-EFGH-JKMN`), created and
revoked by the administrator with `src/auth.py` (see
[DEPLOY.md](../DEPLOY.md#access-codes)). There is no username. The code does not choose
the group: each device picks its own and can change it.

Codes are stored in `data/access.json`, as SHA-256 hashes only. The server reloads the
file when it changes: a code created or revoked takes effect immediately, with no
restart.

### Signing in

`POST /login`, with an `application/x-www-form-urlencoded` body holding a `code` field.
The form's hidden `username` field only exists for iCloud Keychain and is ignored.
Case, spaces and dashes do not matter: `abcd efgh jkmn` equals `ABCD-EFGH-JKMN`.

| Result | Response |
|---|---|
| Active code | `303` to `/`, with the `session` cookie |
| Unknown or revoked code | `401`, the HTML sign-in page with "Code incorrect ou révoqué." |
| Too many failures | `429`, an HTML page with "Trop de tentatives. Réessaie dans 15 minutes." |

**Invitation link**: `GET /login?code=ABCDEFGHJKMN` shows the form with the code
already filled in. The user still has to press the sign-in button, so a simple visit (a
link preview in a messaging app, for example) signs no one in.

Signing in goes through a real HTML form rather than `fetch`: that is what lets iCloud
Keychain offer to save and fill the code.

**Rate limit**: 5 failures per IP address and 20 in total over 15 minutes, kept in
memory (a server restart resets it). While blocked, even a correct code is refused.
Devices that are already signed in are not affected.

### The `session` cookie

- Contents: the id of the access code used, an expiry date and an HMAC-SHA256 signature
  made with `session_secret`. Without the secret, a cookie can be neither forged nor
  extended.
- On every request, the server also checks that the code is still active: **revoking a
  code immediately signs out** all of that person's devices.
- `HttpOnly`: JavaScript cannot read it. The web app does not "know" whether it is
  signed in: it finds out when the API returns `401`.
- `Secure`: only sent over HTTPS (and on `http://localhost`, which Chrome and Firefox
  treat as secure).
- `SameSite=Lax`: not sent with a `POST` coming from another site.
- Lifetime: `session_days` days (180 by default), with no automatic extension.
- Changing `session_secret` in `config.toml` signs out every device.

A `fetch` to the same site sends the cookie automatically (the default
`credentials: "same-origin"`): nothing to do on the client side.

### Signing out

`POST /logout` (a form, not a link) clears the cookie and returns `303` to `/login`. It
is a `POST` so that an image or a link on another site cannot sign anyone out.

### Widget token (planned)

Not built yet. An iOS widget cannot fill in a sign-in form, so it will have its own
token:

- a random 32-byte token, generated once, shown once, and entered in the app, which
  stores it in the iOS **Keychain**;
- sent in an `Authorization: Bearer <token>` header;
- stored on the server as a SHA-256 hash in `[web] widget_token_hash` (a slow hash such
  as scrypt is unnecessary: the token is random, not guessable);
- accepted **only** on the read routes `GET /api/next`, `/api/courses` and
  `/api/status`, never instead of the cookie for pages;
- tied to an access code, like the cookie: revoking the code also revokes the widget;
- the widget also sends `group`, like the web app.

## The `course` object

One course, as every route returns it. A real example (Thursday 19/11, 08:00 in Paris):

```json
{
  "uid": "ADE6050726f6a65745f5547415f323032365f323032372d33343435382d302d32",
  "start": "2026-11-19T07:00:00+00:00",
  "end": "2026-11-19T09:00:00+00:00",
  "label": "Com",
  "short_name": "Com",
  "course_name": ["Bases de la communication"],
  "summary": "R1.11 TP [D2 SB]",
  "code": "R1.11",
  "type": "TP",
  "group": "[D2 SB]",
  "rooms": ["104"],
  "room_pending": false,
  "building": "DG",
  "teacher": "Enseignant A",
  "is_exam": false,
  "is_optional": false,
  "has_issues": false,
  "recent_changes": ["room_assigned"]
}
```

| Field | Type | Meaning |
|---|---|---|
| `uid` | string | ADE identifier (see below). |
| `start`, `end` | string (UTC date-time) | Start and end. |
| `label` | string | **The name to display.** `short_name`, otherwise the first `course_name`, otherwise `summary`. Never empty. |
| `short_name` | string \| null | Short name from `src/short_names.toml` ("Dev"), "SAE" for a SAÉ (project module), the whole `summary` for an event without a code ("Contrôles BUT1"). `null` for a few workshops during induction week. |
| `course_name` | string[] | Full title(s). A SAÉ can have two. |
| `summary` | string | The raw ADE SUMMARY (`R1.11 TP [D2 SB]`). |
| `code` | string \| null | `R1.01` to `R1.12`, `SAE1.04`, `SAE 1.056`... (ADE does not spell SAÉ codes consistently). `null` for tutoring, workshops, shared exams and room bookings. |
| `type` | string \| null | `CM` (lecture), `TD` (tutorial), `TP` (lab), `SAE`, or `null`. |
| `group` | string \| null | The scope in brackets in the SUMMARY: `[D2 SB]`, `[ABCDE A]`... |
| `rooms` | string[] | Rooms without the `IUT2-DG-` prefix: `"115"`, `"Amphi 2"`, `"011 Langue 2"`. Up to 7 for an exam. Empty when the room is not assigned yet. |
| `room_pending` | bool | Room not assigned yet (shown as "à venir"). In practice, true exactly when `rooms` is empty: test both, as `roomInfo` in `format.js` does. |
| `building` | `"DG"` \| `"BR"` \| null | Building: Doyen Gosse or Brenier. `null` without a room. The web app only shows `BR`, the unusual case. |
| `teacher` | string \| null | Teacher, sometimes missing. |
| `is_exam` | bool | Exam. |
| `is_optional` | bool | "sur inscription", "pour les inscrits", "(optionnel)" (sign-up only). Display it dimmed, never hide it. |
| `has_issues` | bool | Incomplete structure in ADE (unknown type, missing teacher...): check the university's app. Rare (1 course out of 252). |
| `recent_changes` | string[] | [Change kinds](#change-kinds) detected over the last `recent_changes_days` days (7 by default), without duplicates. Always `[]` in the items of `/api/changes`. |

Values observed over the 2026-2027 year (252 courses): `type` is `TD` 98 times, `TP`
62, `SAE` 26, `CM` 24, `null` 42; 12 exams; 9 optional courses; 10 rooms pending; 32
courses without a teacher; `building` is always `DG` or `null`.

**The `uid`** is stable from one collection to the next, but not from one year to the
next, nor when ADE removes a session from the same series (the following ones are
renumbered). Use it as a list key (`key` in React) and to remember an expanded card, not
to track a course over several weeks.

How to display a course (truncated name, "TD R1.01" line, main room plus "+2", colour
per subject...): see [FRONTEND.md](FRONTEND.md#display-rules).

## `GET /api/groups`

The available groups, in alphabetical order: those in the `[groups]` section of
`config.toml`. The web app uses it for the group picker, and at startup to check that
the group stored on the device still exists.

```json
{"groups": ["INFO1D1", "INFO1D2"]}
```

Errors: `401`.

## `GET /api/status`

Every route below takes the **`group`** parameter (required, a name returned by
`/api/groups`) and only covers that group. It is not repeated in the parameter tables.

The state of the data: when the last snapshot was taken, and whether the last collection
succeeded. Never returns `503`: this is the route that says there is no data.

```json
{
  "now": "2026-11-19T07:30:12+00:00",
  "last_success_at": "2026-11-18T16:44:03+00:00",
  "courses": 110,
  "window": {"start": "2026-08-01", "end": "2027-03-18"},
  "last_run": {
    "ran_at": "2026-11-18T16:44:02+00:00",
    "status": "ok",
    "courses": 110,
    "message": "110 cours enregistrés dans 2026-11-18_1644.json ; changements : 5 apparus, 2 disparus, 52 modifiés"
  },
  "stale": false,
  "stale_after_hours": 50
}
```

| Field | Type | Meaning |
|---|---|---|
| `now` | date-time | Server time. |
| `last_success_at` | date-time \| null | Date of the last saved snapshot. `null`: no successful collection. |
| `courses` | int | Number of courses in that snapshot (0 without a snapshot). |
| `window` | `{start, end}` \| null | Date range requested from ADE during that collection: from August 1st (start of the academic year) to `days_ahead` days after the collection. |
| `last_run` | object \| null | Last collection **attempt**, successful or not. `null` if none. |
| `last_run.ran_at` | date-time | When. |
| `last_run.status` | `"ok"` \| `"error"` \| `"suspicious"` | `error`: network failure, invalid response. `suspicious`: export rejected by the sanity check (empty, or far fewer courses than last time), the previous snapshot is kept. |
| `last_run.courses` | int \| null | Courses received. |
| `last_run.message` | string | Summary in French, without teacher names. Meant for humans, not programs. |
| `stale` | bool | True when there is no snapshot, or when it is older than `stale_after_hours` hours. |
| `stale_after_hours` | int | The threshold (50 by default: between Saturday 09:13 and Monday 06:47 there are already 45 hours without a collection). |

In the web app: "Mis à jour il y a 2 h" (updated 2 h ago) from `last_success_at`, with a
warning when `stale` is true or `last_run.status` is not `ok`. When `last_success_at`
changes, data cached on the client is out of date.

## `GET /api/next`

The current course and the next one. This is the "Next course" screen, and the natural
route for a widget.

```json
{
  "now": "2026-11-19T07:30:12+00:00",
  "fetched_at": "2026-11-18T16:44:03+00:00",
  "current": { "label": "Com", "rooms": ["104"], "start": "2026-11-19T07:00:00+00:00", "...": "..." },
  "next": { "label": "SQL", "rooms": ["033"], "start": "2026-11-19T09:00:00+00:00", "...": "..." }
}
```

| Field | Type | Meaning |
|---|---|---|
| `now` | date-time | The instant used for the computation. |
| `fetched_at` | date-time | Date of the snapshot used. |
| `current` | `course` \| null | The course that has started and not ended (`start <= now < end`). `null` between courses. |
| `next` | `course` \| null | The first course starting after `now`. Can be tomorrow, or three weeks away (holidays). `null` when nothing is left in the collected range. |

If two courses overlap, `current` is the one that started first. The computation covers
the whole snapshot, not only today.

Errors: `401`, `404`, `422` (`group` omitted), `503`.

## `GET /api/courses`

Courses whose day (in Paris) is between `from` and `to` inclusive, sorted by start.

| Parameter | Type | Rule |
|---|---|---|
| `from` | `YYYY-MM-DD` | Required. |
| `to` | `YYYY-MM-DD` | Required, `from <= to`, at most 62 days after `from`. |

Example: `GET /api/courses?from=2026-11-16&to=2026-11-22` (the web app always asks for a
full week, Monday to Sunday, and filters it itself for the Day view).

```json
{
  "from": "2026-11-16",
  "to": "2026-11-22",
  "fetched_at": "2026-11-18T16:44:03+00:00",
  "window": {"start": "2026-08-01", "end": "2027-03-18"},
  "courses": [ { "...": "a course object" } ]
}
```

| Field | Type | Meaning |
|---|---|---|
| `from`, `to` | day | The requested range. |
| `fetched_at` | date-time | Date of the snapshot used. |
| `window` | `{start, end}` | Date range requested from ADE during the collection. |
| `courses` | `course[]` | Sorted by `start`. |

Past weeks of the academic year are served like upcoming ones: the latest snapshot
covers the whole year, with each past course as ADE has it now.

**`window` tells how to read an empty list**: a day outside `window` with no courses
means "not collected" ("En dehors de la période récupérée."), not "no courses". ADE does
not publish the whole year, so the end of `window` can go past the last published
course.

Errors: `400`, `401`, `404`, `422`, `503`.

## `GET /api/changes`

Changes detected over the last `days` days, on courses that have **not ended yet**:
knowing that a past course changed room helps no one.

| Parameter | Type | Rule |
|---|---|---|
| `days` | int | Optional, from 1 to 90, 14 by default. |

```json
{
  "days": 14,
  "changes": [
    {"detected_at": "2026-11-18T16:44:03+00:00", "type": "modified",
     "kinds": ["room_assigned"],
     "before": {"rooms": [], "room_pending": true},
     "after": {"rooms": ["104"], "room_pending": false},
     "course": { "label": "Com", "...": "..." }},
    {"detected_at": "2026-11-18T16:44:03+00:00", "type": "modified",
     "kinds": ["time_changed", "room_assigned", "teacher_changed", "course_changed"],
     "before": {"end": "2026-11-24T10:00:00+00:00", "rooms": [], "room_pending": true,
                "teacher": null, "course_name": ["SAE"], "code": "SAE"},
     "after": {"end": "2026-11-24T09:00:00+00:00", "rooms": ["015"], "room_pending": false,
               "teacher": "Enseignant H", "course_name": ["SAE1.04 Création d'une base de données"],
               "code": "SAE1.04"},
     "course": { "label": "SAE", "...": "..." }},
    {"detected_at": "2026-11-18T16:44:03+00:00", "type": "removed",
     "course": { "label": "Eco", "...": "..." }},
    {"detected_at": "2026-11-18T16:44:03+00:00", "type": "added",
     "course": { "label": "SAE", "...": "..." }}
  ]
}
```

### The four item types

Each item has `detected_at` (the date of the snapshot that revealed the change) and
`type`, which tells which other fields are present:

| `type` | Other fields | Meaning |
|---|---|---|
| `added` | `course` | New course. |
| `removed` | `course` (as it was) | Course gone from ADE: cancelled, or moved too far to be recognised. |
| `modified` | `kinds`, `before`, `after`, `course` (after the change) | Modified course. |
| `mass` | `mass` | Too many courses appeared or disappeared at once to list them. |

**`modified`**:

- `kinds`: one or more [kinds](#change-kinds), never empty;
- `before` and `after` contain **only the changed fields**, with the names and types of
  the `course` object: `start`, `end`, `rooms`, `room_pending`, `teacher`,
  `course_name`, `code`, `type`.

**`mass`**:

```json
{"detected_at": "...", "type": "mass",
 "mass": {"kind": "added", "appeared": 312, "disappeared": 0,
          "from_day": "2027-01-04", "to_day": "2027-04-16"}}
```

- `kind`: `added` (a new period was published, such as the second semester), `removed`
  (a period was taken out of ADE) or `replaced` (many courses appeared **and**
  disappeared: the timetable was rebuilt);
- `appeared`, `disappeared`: numbers of courses;
- `from_day`, `to_day`: the affected range.

The threshold is `[diff] mass_threshold` (25). During a mass change, added and removed
courses are not listed, but modified courses are.

**Order**: most recent detection first. Within one detection, the `mass` item if any,
then courses by date (soonest first).

### Change kinds

| Kind | Meaning | Label in the web app | Badge on the card |
|---|---|---|---|
| `added` | New course | Nouveau cours | yes |
| `room_assigned` | From "pending" to a room | Salle attribuée | yes |
| `room_changed` | From one room to another (including an added room) | Salle modifiée | yes |
| `room_removed` | From a room back to "pending" | Salle retirée | yes |
| `time_changed` | Start or end moved | Horaire modifié | yes |
| `teacher_changed` | Teacher changed (often just a spelling fix) | Enseignant modifié | no |
| `course_changed` | Code, type or title changed | Intitulé modifié | no |

Labels live in `KIND_LABELS`, and the kinds that get a badge in `BADGE_KINDS`
(`web/static/js/format.js`). `removed` only appears as an item `type`, never in `kinds`
or `recent_changes`: a removed course is no longer in the timetable.

Errors: `401`, `404`, `422`. Without a change log, `changes` is an empty list.

## TypeScript types

The full contract, for a TypeScript client (or as a reference in JavaScript through
JSDoc):

```ts
type DateTime = string;   // "2026-11-19T07:00:00+00:00", UTC, to the second
type Day = string;        // "2026-11-19", a day in Paris

type ChangeKind =
  | "added" | "room_assigned" | "room_changed" | "room_removed"
  | "time_changed" | "teacher_changed" | "course_changed";

interface Course {
  uid: string;
  start: DateTime;
  end: DateTime;
  label: string;
  short_name: string | null;
  course_name: string[];
  summary: string;
  code: string | null;
  type: "CM" | "TD" | "TP" | "SAE" | null;
  group: string | null;
  rooms: string[];
  room_pending: boolean;
  building: "DG" | "BR" | null;
  teacher: string | null;
  is_exam: boolean;
  is_optional: boolean;
  has_issues: boolean;
  recent_changes: ChangeKind[];
}

interface Window { start: Day; end: Day; }

interface Groups { groups: string[]; }   // GET /api/groups

interface Status {
  now: DateTime;
  last_success_at: DateTime | null;
  courses: number;
  window: Window | null;
  last_run: {
    ran_at: DateTime;
    status: "ok" | "error" | "suspicious";
    courses: number | null;
    message: string;
  } | null;
  stale: boolean;
  stale_after_hours: number;
}

interface Next {
  now: DateTime;
  fetched_at: DateTime;
  current: Course | null;
  next: Course | null;
}

interface Courses {
  from: Day;
  to: Day;
  fetched_at: DateTime;
  window: Window;
  courses: Course[];
}

// Course fields that can appear in before / after
type ChangedFields = Partial<Pick<Course,
  "start" | "end" | "rooms" | "room_pending" | "teacher" | "course_name" | "code" | "type">>;

type Change =
  | { detected_at: DateTime; type: "added" | "removed"; course: Course }
  | { detected_at: DateTime; type: "modified"; kinds: ChangeKind[];
      before: ChangedFields; after: ChangedFields; course: Course }
  | { detected_at: DateTime; type: "mass";
      mass: { kind: "added" | "removed" | "replaced"; appeared: number;
              disappeared: number; from_day: Day; to_day: Day } };

interface Changes { days: number; changes: Change[]; }

interface ApiError { detail: string | object[]; }   // a list for a 422
```

`Change` is a union discriminated by `type`: after `if (item.type === "modified")`,
TypeScript knows that `kinds`, `before` and `after` exist.

## For the iOS widget

What to know before writing the Swift client.

**Authentication.** The session cookie requires a sign-in form, which a widget does not
have. The [widget token](#widget-token-planned) has to be built on the server first.

**Decoding dates.** A `JSONDecoder` with `.dateDecodingStrategy = .iso8601` reads every
date-time of the API directly: they are all to the second, without a fraction (a
fraction would make it fail). Days (`"2026-11-19"`) stay `String`s, or go through a
`DateFormatter` set to `Europe/Paris`.

**Field names.** `keyDecodingStrategy = .convertFromSnakeCase` turns `short_name` into
`shortName`, `room_pending` into `roomPending`, and so on.

**Enumerated fields.** Decode `type`, `building` and the change kinds as `String` rather
than a strict `enum`, or add an `unknown` case: a new value must not make the whole
decoding fail (see [Compatibility](#compatibility)).

**Refreshing.** The data changes at most 16 times a week. Rather than calling
`/api/next` at every widget update, one call to `/api/courses` for today and tomorrow is
enough to build the whole WidgetKit timeline, with one entry at the end of each course.
The widget only needs the network once or twice a day.

**Display.** Same rules as the web app (name, room, "à venir"...): see
[FRONTEND.md](FRONTEND.md#display-rules). Times in
`TimeZone(identifier: "Europe/Paris")`.

## Evolving the API

- **Adding** a field or a route is safe (clients ignore what they do not know).
  Document it here.
- **Renaming, removing or changing the type** of a field breaks clients. Update the web
  app, and later the widget, in the same commit.
- API names are decoupled from the internal `Course` fields (`FIELD_NAMES` in
  `src/api.py`): renaming a parser field does not change the API.
- Each route has its tests in `tests/test_web.py`, on the real data from 18/11.
