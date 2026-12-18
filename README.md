# IUT2 Timetable

A readable timetable for the BUT Informatique students of IUT2 Grenoble, designed for
the iPhone home screen.

The university's scheduling software, ADE, shows course codes such as `R1.05`, buries
the room and never tells you what changed. This app collects the ADE export a few times
a day and serves a small web app that puts the useful information first.

## Features

- **Room first.** The "Next course" screen shows where to go, in large type.
- **Readable names.** "SQL" instead of "R1.05", one colour per subject, exams that are
  impossible to miss.
- **Change detection.** A room assigned or moved, a course added or cancelled, a time
  change: each one is detected and listed.
- **History.** Past weeks of the academic year stay viewable, with the rooms and
  teachers they actually had.
- **Several groups.** Each device picks its own group (INFO1A1, INFO1D2...).
- **Invite-only.** One personal access code per person, created and revoked by the host,
  so the site stays limited to the people you invite.
- **Light on ADE.** ADE is only queried on a schedule, one request per group, never
  when someone opens the page.
- **JSON API.** Documented and versioned with the code, ready for a native client.

## How it works

```mermaid
flowchart LR
    ADE[(ADE<br/>iCal export)] -->|systemd timer,<br/>16 times a week| collect[collect.py]
    collect -->|snapshots,<br/>changes log| data[(data/)]
    data --> web[web.py<br/>FastAPI]
    web -->|HTML + JSON API| client[Web app<br/>iPhone home screen]
```

1. A systemd timer runs `src/collect.py` three times each weekday and on Saturday morning.
2. For each group listed in `[groups]` in the configuration, the collector downloads the
   anonymous iCal export from ADE, from the start of the academic year to four months
   ahead, and parses it. It rejects suspicious exports (empty,
   or far fewer courses than last time), so a bad response never replaces good data.
3. Each accepted export becomes a dated JSON snapshot in `data/groups/<GROUP>/`. It is
   compared with the previous snapshot on upcoming courses, and the differences go to
   that group's change log. Snapshots older than 30 days are deleted: the latest one
   already holds the whole year.
4. `src/web.py` serves the web app and the JSON API from those files only. Only
   configured groups can be requested.

## Tech stack

- Python 3.14, managed with [uv](https://docs.astral.sh/uv/)
- [FastAPI](https://fastapi.tiangolo.com) and uvicorn for the server,
  [icalendar](https://icalendar.readthedocs.io) for parsing
- Plain HTML, CSS and JavaScript modules for the front end, with no build step
- systemd for scheduling, Caddy for HTTPS
- pytest, with real ADE exports as fixtures (teacher names replaced with pseudonyms)

## Getting started

```sh
cp src/config.example.toml src/config.toml   # fill in [ade] and [groups]
uv run python src/auth.py secret             # paste the session_secret line into [web]
uv run python src/auth.py add "me"           # create your access code
uv run python src/collect.py                 # one collection (one ADE request per group)
uv run python src/web.py                     # http://localhost:8000
uv run pytest
```

Use Chrome or Firefox locally: Safari refuses the `Secure` session cookie on plain
`http://localhost`. In production, the site is served over HTTPS.

To find the ADE resource id of a group, export its calendar from ADE and run
`uv run python src/identify_groups.py "<export link>"`. It prints the lines to paste
into `[groups]`. See [Adding a group](DEPLOY.md#adding-a-group).

## Project layout

| Path | Contents |
|---|---|
| `src/fetch.py` | Builds the ADE export URL from the configuration and downloads it |
| `src/parser.py` | Turns iCal events into `Course` objects (names, rooms, groups, flags) |
| `src/short_names.toml` | Short subject names ("R1.05" is shown as "SQL") |
| `src/collect.py` | One collection run: fetch, sanity checks, snapshot, diff |
| `src/diff.py` | Compares two snapshots: added, removed and modified courses |
| `src/storage.py` | Snapshots and change logs, written atomically |
| `src/api.py` | The JSON shape served by the API |
| `src/auth.py` | Access codes and the command to manage them, signed session cookie, login rate limit |
| `src/web.py` | The web server: login, pages, API |
| `src/identify_groups.py` | Finds which group is behind each ADE resource id |
| `web/` | The web app |
| `deploy/` | systemd units and the update scripts (production and test instance) |
| `tests/` | The test suite, with ADE exports in `src/icalender/` |

## Documentation

- [docs/API.md](docs/API.md): the JSON API, with every route and field, TypeScript
  types and notes for a native iOS client.
- [docs/FRONTEND.md](docs/FRONTEND.md): how the web app works, the display rules, and
  how to port it to React.
- [DEPLOY.md](DEPLOY.md): deployment on a Linux server, access codes, adding a group,
  updates and troubleshooting.

## Roadmap

- Rewrite the front end in React.
- An iOS widget in Swift and WidgetKit. Its authentication token is specified in
  [docs/API.md](docs/API.md#widget-token-planned) but not built yet.

## License

MIT, see [LICENSE](LICENSE).
