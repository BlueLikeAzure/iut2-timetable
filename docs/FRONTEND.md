# Web app (front end)

The web app is plain HTML, CSS and JavaScript, with no build step: the browser loads the
files in `web/` directly. It is written to be easy to port to React: one function per
component, all the state in one object, and the whole view rebuilt on every change.

This document describes how it works, the display rules any other version (React, iOS
widget) must reproduce, and how to plug a React version into the server. The data comes
from the API: see [API.md](API.md).

The interface is in French. UI strings are quoted below as they appear on screen.

## Contents

- [Files](#files)
- [How it works](#how-it-works)
- [Display rules](#display-rules)
- [CSS](#css)
- [Constraints set by the server](#constraints-set-by-the-server)
- [Porting to React](#porting-to-react)

## Files

| File | Role |
|---|---|
| `web/index.html` | The shell: the header (status bar `#status`, week mode button `#week-toggle`, settings icon), `<main id="view">`, and the tab bar (Next course, Day, Week). Served by `GET /` once signed in. |
| `web/login.html` | The access code sign-in page, rendered by the server (`<!--MESSAGE-->` is replaced by the error message, `<!--CODE-->` by the code from an invitation link). |
| `web/static/js/api.js` | API calls, with the selected group (`setGroup`). A `401` redirects to `/login`. |
| `web/static/js/format.js` | **Pure** formatting functions: dates, names, rooms, colours, labels. No DOM, no network. |
| `web/static/js/components.js` | The components: one function per piece of interface, which takes data and returns a DOM element. |
| `web/static/js/app.js` | State, navigation, data loading, refreshing, gestures. |
| `web/static/style.css` | All the styling: light and dark themes, subject colours, cards, screens. |
| `web/static/manifest.json`, `web/static/icons/` | Adding to the iPhone home screen (icon, full screen). |

## How it works

### Startup

`index.html` loads `app.js` (an ES module), which calls `start()`. It loads
`/api/groups` and forgets the stored group if it no longer exists on the server. Then
`refresh()` loads the group's `/api/status` and `/api/changes`, and `render()` shows the
screen the URL asks for.

Without a selected group (first launch on the device), every screen shows the group
picker (`GroupPicker`).

### State

Everything on screen derives from the `state` object (in `app.js`) and the URL:

| Field | Contents |
|---|---|
| `group` | Group selected on this device (`"INFO1D2"`), or `null`. Kept in `localStorage` (`group`) |
| `groups` | The `/api/groups` response: available groups |
| `status` | The `/api/status` response |
| `next`, `nextLoadedAt` | The `/api/next` response, and when it was loaded |
| `weeks` | `Map` from a Monday (`"YYYY-MM-DD"`) to the `/api/courses` response for that week |
| `changes` | The `/api/changes` response |
| `expanded` | `Set` of the `uid`s of expanded cards |
| `refreshedAt` | Time of the last `refresh()` |
| `weekMode` | Week view on mobile: `"two"` (2 days) or `"all"` (whole week). Kept in `localStorage` (`weekMode`) |
| `weekScroll` | `Map` from a Monday to the horizontal scroll position in 2-day mode |
| `weekFocus` | Day to show first on the next week render (chosen from the compact view) |

### Navigation

Screens live in the URL fragment (after `#`). The server never sees the fragment: there
is a single HTML page, and switching screens reloads nothing.

| URL | Screen |
|---|---|
| `#/` (or nothing) | Next course |
| `#/jour`, `#/jour/2026-11-19` | Day (today by default) |
| `#/semaine`, `#/semaine/2026-11-19` | The week containing that day |
| `#/reglages` | Settings (gear icon) |
| `#/groupe` | Group picker |
| `#/changements` | Changes (opened from the settings) |

`parseRoute()` reads the URL, and the `hashchange` event runs `render()` again.

### Rendering

`render()`:

1. marks the active tab;
2. shows the status bar;
3. builds the screen (`buildView`), loading any missing data;
4. replaces the content of `<main>` with the result.

Three details:

- **Only the latest render is shown** (`renderCount`): if the user switches screens
  during a load, a late response is ignored.
- **"Chargement..." only appears after 200 ms**, so there is no flicker when the
  response is fast.
- **On error**: `ErrorView`, with a retry button.

### Data and cache

- **Day and Week** always load a **full week** (`weekData`), kept in `state.weeks`. The
  Day view filters the week: moving between days of the same week makes no request.
- **Next course** reloads `/api/next` when the last response is more than a minute old.
- **When `last_success_at` changes** (a new snapshot on the server), the cached weeks
  and `next` are dropped.

### Refreshing

- When the app comes back to the foreground (`visibilitychange`): `refresh()`. On the
  iPhone, the app stays in memory for hours, and this is what brings it up to date.
- Every minute, while the app is visible:
  - more than 10 minutes since the last `refresh()`: `refresh()`;
  - otherwise, on Next course: a new render (so "dans 12 min" stays correct);
  - otherwise: only the status bar ("il y a 3 h").

### Gestures

- A left or right swipe (at least 60 px, mostly horizontal) clicks the screen's
  previous or next button (`[data-nav]`). Except on a week in 2-day mode, where the
  swipe scrolls through the days and the buttons change the week.
- Previous or next day: Saturday and Sunday are skipped when empty.
- Tapping a card expands or collapses it. A click inside the expanded part does not
  collapse it, so text can be selected.

## Display rules

These are the rules any other version must reproduce. The functions mentioned are in
`format.js` and can be reused as is.

### Name, top line, room

- **Name**: always `course.label` (see [API.md](API.md#the-course-object)). On a card,
  truncated to 10 characters **at a space**, with "…": `truncate(label)`.
  "Tutorat Info - Maths" becomes "Tutorat…". On the Next course screen, the name is
  shown in full.
- **Top line** (`headline`): type then code, "TD R1.01".
  - The type is left out when it equals the short name: for a SAÉ, `type` is "SAE",
    like the name.
  - The code is left out when it starts with the short name ("SAE1.04" when the name is
    "SAE").
- **Room** (`roomInfo`): the first room in large type, then "+2" if there are others.
  "à venir" (pending) in dimmed italics when `room_pending` is true or `rooms` is empty.
- **Building**: "Brenier" is added only when `building === "BR"`. Doyen Gosse is the
  normal case and is not written.
- **Times**: always shown, in Paris time (`time`, for example from 08:00 to 10:00).

### Card (`Card`)

| Line | Contents |
|---|---|
| 1 | Top line (`headline`) and time range |
| 2 | Truncated name |
| 3 | Room in large type, "+N", "Brenier" |
| 4 | Badges |
| Expanded | Title, teacher, rooms, group, time, raw SUMMARY |

**Badges** (`Badges`), in this order:

- "Contrôle" if `is_exam`;
- "Optionnel" if `is_optional`;
- "Infos manquantes" if `has_issues`;
- one per kind in `recent_changes` that is in `BADGE_KINDS`, with its label from
  `KIND_LABELS`.

Teacher and title changes get **no** badge: they only appear in the Changes list.

**Expanded part** (`Details`):

- Title: `course_name`, otherwise `summary`;
- Teacher;
- Rooms: all of them, with "(Brenier)" when needed;
- Group;
- Time, with the day;
- the raw ADE SUMMARY;
- if `has_issues`: a note telling the user to check the university's app.

### Visual cues

| Case | Rendering |
|---|---|
| Subject | One colour per subject (`subjectClass`): the number in the code picks one of 12 hues (R1.07 gets `subj-7`). A workshop without a code but with an "R1.04 ..." title takes the colour of R1.04. SAÉ: bluish grey (`subj-sae`). Everything else: grey (`subj-none`). |
| Exam | Impossible to miss: red border and background, "Contrôle" badge, a banner on the Next course screen. Red is used for no subject. |
| Optional | Dashed border, dimmed card. **Never hidden.** |
| Missing information | Badge. |
| Room pending | "à venir" in dimmed italics. |

### Next course screen (`NextScreen`)

The current course, otherwise the next one. **Once half of the current course has
passed**, the next course becomes the main one ("Prochain cours · dans 45 min", with its
room in large type), and the current course moves to the bottom banner ("En cours ·
jusqu'à 10:00"). Only when the next course is on the same day: during the last course of
the day, the screen stays on it.

- **Header**: "En cours · jusqu'à 10:00" (in progress until 10:00), or "Prochain cours
  · dans 25 min" (then "dans 2 h 05", "demain", "lundi 23 novembre": `untilLabel`);
- the "Contrôle" banner for an exam;
- the **room, very large and centred**: it is the main information. All rooms below it
  when there are several;
- the time range, the full name, the top line (`headline`), the badges;
- during a course, an "Ensuite" (next) banner with the following course: its time (or
  `untilLabel` if it is not today), its room, and its name truncated to 14 characters.

With no upcoming course: "Aucun cours à venir dans l'emploi du temps publié."

### Day and Week (`DayView`, `WeekView`)

**Header**:
- previous and next buttons around the title ("jeudi 19 novembre", "Semaine du 16
  novembre");
- below, "Aujourd'hui" or "Cette semaine", otherwise a "Revenir à aujourd'hui" link.

**Week**:
- Monday to Sunday; a Saturday or Sunday without courses is not shown;
- each day title ("Vendredi 18", the month is in the page title) links to the Day view;
- the current day title uses the accent colour;
- **a time grid shared by every day**: a single CSS grid with one column per day and one
  row per quarter hour, hour labels on the left and a line every hour. Each course is
  placed by its start and end time, so a late start, an early finish or a gap is visible
  at a glance. The grid always covers 08:00 to 18:00, and widens to whole hours when a
  course starts earlier or ends later;
- the lunch break (12:00 to 13:30) is a shaded band across every day;
- rows have a minimum height, and grow when a card needs more room (an expanded card, a
  long room name). A row grows for every day at once, so days stay aligned;
- courses of an hour or less hide their top line, to save room;
- overlapping courses (none seen in ADE so far) share one grid area, stacked.

**Week on mobile** (under 960 px wide) has two modes, toggled by the icon at the top
right of the header (`#week-toggle`, only visible on this screen):
- **2 days** (default): days side by side, two on screen, scrolling horizontally with
  each swipe stopping on a day, while the hour labels stay in place. The view opens on
  today, and keeps its position when a card expands (`positionWeek` in `app.js`).
- **Week**: every day on screen, with compact cards (start time, name, room; short day
  title such as "lun. 16/11"). Cards never expand there: tapping a course switches back
  to 2-day mode on that day, with the course expanded.

On large screens the toggle is hidden and days are always shown as columns.

**Empty list**: "Pas de cours.", or "En dehors de la période récupérée." when the day is
outside `window` (see [API.md](API.md#get-apicourses)).

### Changes (`ChangesView`)

One item per change, in API order:

- **What**: the kind labels, separated by "·" ("Salle modifiée · Enseignant modifié").
- **Which course**: "jeu. 19/11 · SQL TP". The type is left out when it equals the name.
- **Details**, for a modified course, one line per field showing the old and new value:
  room, time range (preceded by the old day if the course moved to another day),
  teacher, title.
- **Details**, for an added or removed course: time range and rooms.
- **When**: "détecté il y a 2 h".

Formatting:
- a change that only affects the teacher or the title is dimmed (`minor`);
- for a removal, the course line is struck through;
- a mass change shows its label (`MASS_LABELS`), the numbers of courses and the range.

Empty list: "Aucun changement sur les cours à venir depuis 14 jours."

A "‹ Réglages" link leads back to the settings.

### Settings (`SettingsView`)

Opened from the gear icon at the top right. It holds a "Groupe" row (the current group)
leading to the group picker (`#/groupe`), a "Changements récents" row (with their
count) leading to the list, and the sign-out button, a `POST /logout` form. Changes are
mostly useful to check the collector, which is why they live here rather than in a tab.

### Group picker (`GroupPicker`)

A grid of buttons, one per group from `/api/groups`, with the current group outlined.
Picking a group stores it in `localStorage`, clears all data in memory (it belongs to
the previous group) and goes back to Next course.

### Status bar (`StatusBar`)

The group in bold, then "Mis à jour il y a 2 h" (`ago`), from `last_success_at`, or
"Aucune donnée". Without a group: "Choisis ton groupe".

When `stale` is true or `last_run.status` is not `ok`, it shows a warning: "⚠" before,
and "· données anciennes" (stale data) or "· dernière collecte en échec" (last
collection failed) after.

### Dot on the gear icon

Shown (on the gear icon and on the "Changements récents" row) when an **important**
change was detected less than 48 hours ago: an addition, a removal, or a kind in
`BADGE_KINDS`. A teacher change alone does not trigger it.

## CSS

A single file, `style.css`, reusable as is in React (`className` instead of `class`).

- **Variables** on `:root`: `--bg`, `--surface`, `--text`, `--muted`, `--line`,
  `--accent`, `--exam`, `--warn`..., redefined in
  `@media (prefers-color-scheme: dark)`. The dark theme follows the iPhone's, with no
  JavaScript.
- **Subject colours**: `.subj-N` sets a `--hue`, and the `subj-*` classes derive
  `--tint` (card background) and `--edge` (border) from it. One subject, one hue;
  lightness and saturation depend on the theme. `subj-sae` and `subj-none` lower the
  saturation.
- **Week grid**: `--days` and `--slots` (set by `WeekView`) give the number of columns
  and rows; `--gutter` and `--slot` (in CSS) the width of the hour labels and the minimum
  height of a quarter hour, smaller in the compact mobile view.
- **Classes used by the components**:

| Component | Classes |
|---|---|
| Card | `card` (+ `exam`, `optional`, `subj-*`), `card-top`, `headline`, `time`, `card-name`, `card-room` (+ `pending`), `more`, `building`, `details`, `issue-note` |
| Badges | `badges`, `badge` + `exam` / `optional` / `issue` / `recent` |
| Next course | `next` (+ `exam`, `optional`, `subj-*`), `next-when`, `exam-banner`, `next-room`, `next-all-rooms`, `next-time`, `next-name`, `next-type`, `following` |
| Day, Week | `pager`, `pager-title`, `cards`, `day`, `week` (+ `all`), `week-days` (the grid), `week-day` (+ `today`, day title), `day-long`, `day-short`, `week-slot` (+ `short`), `week-gutter`, `week-hour`, `week-line`, `week-lunch`, `empty` |
| Settings | `settings`, `settings-row`, `count`, `settings-link` (gear icon), `back` |
| Group picker | `group-picker`, `group-grid`, `group-choice` (+ `active`), `group-note` |
| Changes | `changes`, `change` (+ `mass`, `minor`, `removed`, `subj-*`), `change-what`, `change-course`, `change-detail`, `change-detected`, `logout` |
| Shell | `status`, `status-line` (+ `warn`), `view`, `tabs`, `dot`, `error` |

## Constraints set by the server

The server sends strict security headers (`SECURITY_HEADERS` in `src/web.py`). Any
version of the web app has to live with them:

- **`Content-Security-Policy: default-src 'self'`**: the browser only runs what the site
  serves itself.
  - No script from a CDN (React from `unpkg.com` would be blocked): a bundle served by
    the site is required.
  - No inline `<script>` in the HTML, no `onclick="..."` attribute.
  - No `<style>` element or `style="..."` attribute in the HTML. Styles set through
    JavaScript work: `h()` takes a `style` object (grid positions of the week view) and
    applies it with `element.style.setProperty`, and React's `style={{...}}` prop does
    the same. CSS-in-JS
    libraries that inject `<style>` tags (styled-components, emotion) are blocked.
    Imported `.css` files (bundled into one file by Vite) work.
  - `fetch` only to the same site: the interface and the API must be served by the same
    server.
- **`Cache-Control: no-cache` on `/static/`**: the browser keeps CSS and JS but
  revalidates them on every load (a `304` response when unchanged). Without it, the
  iPhone web app mixed the new page with old scripts after an update.
- **The cookie is `HttpOnly`**: the code cannot know whether it is signed in. It finds
  out when the API returns `401`, and then redirects to `/login`.
- **The cookie is `Secure`**: locally, only use `http://localhost` (Chrome, Firefox),
  which browsers treat as secure.
- **The sign-in page stays the server's** (`web/login.html`): it is a real form, which
  lets iCloud Keychain fill in the access code.
- **Every data route requires `group`**: a client must first pick a group from
  `/api/groups`.
- **Text from ADE is never interpreted as HTML.** `h()` only creates text nodes, and
  React escapes text by itself. Never use `dangerouslySetInnerHTML`.
- **Times always go through `format.js`**, which sets `Europe/Paris`: the iPhone may be
  set to another time zone.

## Porting to React

### What stays as is

`format.js` (pure functions), `api.js` (`fetch`), `style.css`, the icons, the manifest,
`login.html` and the whole server.

### Equivalents

| Today | In React |
|---|---|
| `h("div", { class: "card", onclick: f }, ...)` | `<div className="card" onClick={f}>...</div>` |
| A function returning a DOM element (`Card(course, ...)`) | A component returning JSX (`<Card course={...} />`) |
| `courses.map((c) => Card(c, ...))` | `courses.map((c) => <Card key={c.uid} ... />)`: `key` is required, and the `uid` is made for it |
| The `state` object and a `render()` that rebuilds everything | `useState` / `useReducer`: React only updates what changed |
| `renderCount` (ignoring a late response) | A `useEffect` that loads the data, with an `ignore` flag set by its cleanup function |
| `parseRoute()` and `hashchange` | A small `useHashRoute()` hook, or React Router's `HashRouter` |
| `setInterval`, `visibilitychange`, `touchstart` | A `useEffect` that adds the listener and removes it on cleanup (`onTouchStart` as a prop for gestures) |
| `state.expanded` (a global `Set`) | A `useState(false)` in each `Card` is enough: with a stable `key`, React keeps the card's state |
| `state.weeks` (week cache) | A `useRef(new Map())`, or a context shared by Day and Week |
| The simulated click on `[data-nav]` after a swipe | Call the previous / next function directly |

A classic trap: React only sees a state change if the object changes. `expanded.add(uid)`
on the same `Set` does not trigger a render; use `setExpanded(new Set(expanded).add(uid))`.

### Connecting Vite to the server

React with JSX needs a build step: [Vite](https://vite.dev) handles it. The React
project can live in `frontend/`, next to `src/` and `web/`.

**In development**, two servers run:
- the Python server (`uv run python src/web.py`, port 8000), which needs a `[web]`
  section in `src/config.toml`;
- Vite (port 5173), which reloads the page on every code change.

Open `http://localhost:5173`. Vite forwards everything that is not React code to the
Python server:

```js
// frontend/vite.config.js
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

const server = "http://127.0.0.1:8000";

export default defineConfig(({ command }) => ({
  plugins: [react()],
  // Once built, the app is served under /static/app/ by FastAPI.
  base: command === "build" ? "/static/app/" : "/",
  build: { outDir: "../web/static/app", emptyOutDir: true },
  server: {
    proxy: { "/api": server, "/login": server, "/logout": server, "/static": server },
  },
}));
```

Since everything goes through `localhost:5173`, the browser only sees one site: the
cookie, `/login` and the redirect after sign-in work as in production.

**In production**, `npm run build` writes the built files to `web/static/app/`. One line
then changes in `src/web.py`: the `/` route must serve `web/static/app/index.html`
instead of `web/index.html`.

**To decide at that point**: the server may not have Node.js, and `deploy/update.sh`
only runs a `git pull`. Either the built files are committed (simple, but every build
changes unreadable files), or Node is installed on the server and the script builds.

### Suggested order

1. Create the Vite project in `frontend/`, with the proxy. Display the result of
   `/api/status`: it proves that the cookie and the proxy work.
2. Copy `format.js` and `api.js` unchanged.
3. The small components first: `Badges`, `Room`, `Card` (with its expanded state), then
   `Details`.
4. The screens: `NextScreen`, `DayView`, `WeekView`, `ChangesView`, `StatusBar`.
5. The app: navigation, data loading, refreshing, gestures.
6. Build, serve from FastAPI, check parity (below).

### Checking parity

The React version is done when, on the same data:

- [ ] Next course shows the right room in large type, "En cours" / "Prochain cours" and
      the "Ensuite" banner;
- [ ] cards have the same top line, the same truncated name, "+N", "à venir",
      "Brenier";
- [ ] subject colours, exams (week of 18/01/2027), optional courses and "Infos
      manquantes" (R1.05 on 23/10) look the same;
- [ ] Day skips empty weekends, Week hides them;
- [ ] Week on mobile: "2 days" scrolls and opens on today, "Week" fits on screen, the
      choice is remembered;
- [ ] a day outside the collected range says "En dehors de la période récupérée.";
- [ ] change badges never concern the teacher or the title;
- [ ] Changes: same order, same detail lines, dot on the gear icon;
- [ ] the status bar shows a warning when data is stale;
- [ ] expired session (clear the cookie): back to `/login`;
- [ ] first launch (clear `localStorage`): group picker; changing group in the settings
      reloads everything;
- [ ] swiping works on the iPhone; the dark theme follows the system;
- [ ] no errors in the console, and no CSP warnings.
