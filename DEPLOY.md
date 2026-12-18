# Deployment

This guide installs the app on a Linux server with systemd, behind a reverse proxy that
handles HTTPS. The commands below use Ubuntu and Caddy, but any distribution with
systemd and any reverse proxy will do.

```mermaid
flowchart LR
    phone[Browser /<br/>iPhone] -->|HTTPS| proxy[Reverse proxy<br/>:443]
    proxy -->|HTTP| web[timetable-web<br/>127.0.0.1:8090]
    web -->|reads| data[(/srv/edt/data)]
    timer[timetable-collect.timer<br/>16 times a week] --> collect[collect.py]
    collect -->|one request per group| ADE[(ADE)]
    collect -->|writes| data
```

- **The reverse proxy** receives visits, handles the HTTPS certificate and forwards to
  the app. The app only listens on `127.0.0.1`, so it can only be reached through the
  proxy, and therefore only over HTTPS.
- **`timetable-web.service`** runs the web app (uvicorn). It only reads `data/`.
- **`timetable-collect.timer`** starts **`timetable-collect.service`**: one ADE
  collection per group in `[groups]`, one after the other, with a 3 s pause in between.
  A visit never triggers a request to ADE.
- **Access is by invitation**: each person signs in with their own access code, which
  you create and can revoke (see [Access codes](#access-codes)), then picks their group.

The app does not know its own domain name: its links are relative and the session
cookie has no `Domain` attribute. The domain only appears in the reverse proxy
configuration.

## Requirements

- A Linux server with systemd and a public IP address.
- A domain name pointing to that address. Without one, [sslip.io](https://sslip.io)
  provides a name for any IP (`203-0-113-10.sslip.io` resolves to `203.0.113.10`), which
  is enough to get a certificate.
- A reverse proxy that provides HTTPS. [Caddy](https://caddyserver.com) obtains and
  renews certificates automatically.
- [uv](https://docs.astral.sh/uv/getting-started/installation/), installed for your
  admin account. It installs Python 3.14 and the dependencies.

## Security model

Both services run as `edt`, a system account with no password, no shell and no `sudo`.
The site is exposed to the Internet: if a flaw let someone run code in it, they would
be `edt`, and would see neither `/home` nor the admin account's `sudo` rights.

| Path | Owner | Why |
|---|---|---|
| `/srv/edt` (code, `.venv`, `.python`) | your admin account, group `edt`, `750` | The admin account runs `git pull`. `edt` can read the code but not change it. Other accounts cannot enter. |
| `/srv/edt/data` | `edt`, `750` | The only folder the collector writes to. Snapshots and `access.json` (the access codes) are `600`, so the site, the collector and `auth.py` must all run as the same account. |
| `/srv/edt/src/config.toml` | your admin account, group `edt`, `640` | Holds the session secret. |

The systemd units add their own hardening: read-only system, no access to `/home`, no
privilege escalation. The units and the update script expect the paths and account
above. If you change them, edit `deploy/` accordingly.

## Installation

Run these commands on the server, as your admin account.

### 1. Service account and folder

```sh
sudo useradd --system --user-group --home-dir /srv/edt --no-create-home --shell /usr/sbin/nologin edt
sudo install -d -o "$USER" -g edt -m 750 /srv/edt
```

### 2. Code and Python

```sh
git clone https://github.com/BlueLikeAzure/iut2-timetable.git /srv/edt
cd /srv/edt
UV_PYTHON_INSTALL_DIR=/srv/edt/.python ~/.local/bin/uv sync --locked --no-dev
sudo install -d -o edt -g edt -m 750 data
```

`UV_PYTHON_INSTALL_DIR` makes uv install Python inside `/srv/edt`. By default it would
go to your home folder, which `edt` cannot read. `--no-dev` leaves pytest out.

If you deploy from a private fork, give the server a read-only
[deploy key](https://docs.github.com/en/authentication/connecting-to-github-with-ssh/managing-deploy-keys)
for that repository only.

### 3. Configuration

```sh
cp src/config.example.toml src/config.toml
.venv/bin/python src/auth.py secret       # prints a session_secret line
nano src/config.toml                      # fill in [ade], [groups] and the secret in [web]
sudo chgrp edt src/config.toml && chmod 640 src/config.toml
```

- `[ade] project_id` and the ids in `[groups]` change every academic year. See
  [Adding a group](#adding-a-group) to find them.
- Optional: `public_url = "https://..."` in `[web]` makes `auth.py add` print a
  ready-to-send invitation link.

### 4. Services

```sh
sudo install -m 644 deploy/timetable-web.service deploy/timetable-collect.service \
    deploy/timetable-collect.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start timetable-collect.service        # a first collection, to check
journalctl -u timetable-collect.service -n 20 --no-pager
sudo systemctl enable --now timetable-collect.timer timetable-web.service
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8090/login   # 200
sudo ls /srv/edt/data/groups              # one folder per collected group
```

### 5. Reverse proxy

The proxy must forward to `127.0.0.1:8090` and set `X-Forwarded-For`. The app trusts
that header only from `127.0.0.1` and uses it for the per-IP login rate limit. With
Caddy, add this block to `/etc/caddy/Caddyfile`:

```
timetable.example.com {
	encode zstd gzip
	reverse_proxy 127.0.0.1:8090
}
```

```sh
caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile
sudo systemctl reload caddy
```

`reload` applies the new configuration without interrupting other sites, and keeps the
old one if the new one is rejected. Caddy obtains the certificate by itself.

### 6. First access code

Create your own code (see [Access codes](#access-codes)), open the site, sign in and
pick your group. On an iPhone, Safari's Share menu then offers "Add to Home Screen".

## Access codes

There is one code per invited person: you know who has access, and you can revoke one
person without affecting the others. The commands run as `edt`, the owner of `data/`:

```sh
cd /srv/edt
sudo -u edt .venv/bin/python src/auth.py add "Alex"      # prints the code, only once
sudo -u edt .venv/bin/python src/auth.py list            # who has a code, active or revoked
sudo -u edt .venv/bin/python src/auth.py revoke "Alex"   # signs their devices out immediately
```

- With `public_url` set in `[web]`, `add` also prints an **invitation link**
  (`/login?code=...`) that pre-fills the code.
- The code is shown only once: only its SHA-256 hash is stored in `data/access.json`. If
  a code is lost, revoke it and add a new one.
- Nothing needs restarting: the app reloads `access.json` when it changes.
- A code gives access to every group. Each device picks its own.

## Adding a group

1. **Find its ADE resource id.** ADE requires a login, so the ids come from an export
   link. In ADE, select one or more groups, export the calendar as iCalendar and copy
   the link. Then, on any machine with the repository and a `src/config.toml` whose
   `[ade]` section is filled in:

   ```sh
   uv run python src/identify_groups.py "<export link>"
   ```

   The script downloads the export of each id in the link (one request each, with a
   pause in between), recognises the group and prints the lines for `[groups]`, for
   example `INFO1D1 = 40441`. Half-group ids (`INFO1A`, covering A1 and A2) are reported
   and left out. The script uses the `project_id` of your configuration, not the one in
   the link: update it first when ADE moves to a new academic year.
2. **Add the lines** to `[groups]` in `/srv/edt/src/config.toml`.
3. **Restart and collect.** `sudo systemctl restart timetable-web.service` (the app
   reads `[groups]` at startup), then `sudo systemctl start timetable-collect.service`
   for an immediate first collection instead of waiting for the timer.

Each group adds one request to ADE per timer run. The pause between groups is set with
`pause` in `[fetch]`.

Short subject names (`src/short_names.toml`) only cover first-year modules (`R1.xx`).
For other years, the site shows the full ADE title until the table is extended.

## Updating

Try the change on the [test instance](#test-instance) first, then:

```sh
ssh <server> /srv/edt/deploy/update.sh
```

The script runs `git pull --ff-only`, `uv sync` and restarts the web app. The collector
picks up the new code on its next run.

If a file in `deploy/` changed, copy it again by hand (step 4), then run
`sudo systemctl daemon-reload` and restart the service. This is deliberately left out
of the script: a `git pull` must never be able to change what `root` runs, or under
which account.

## Test instance

A second copy of the app, to try a branch on a phone before it reaches the people
using the site. It has its own account (`edt-test`), folder (`/srv/edt-test`), access
codes and address, and no timer. Each deployment copies the production data into it,
so it shows the same timetables without querying ADE.

### Setup (once)

```sh
sudo useradd --system --user-group --home-dir /srv/edt-test --no-create-home --shell /usr/sbin/nologin edt-test
sudo install -d -o "$USER" -g edt-test -m 750 /srv/edt-test
git clone <repository> /srv/edt-test
cd /srv/edt-test
sudo install -d -o edt-test -g edt-test -m 750 data
cp /srv/edt/src/config.toml src/config.toml   # same ADE ids and groups
/srv/edt/.venv/bin/python /srv/edt/src/auth.py secret
nano src/config.toml                          # paste the new session_secret, set public_url
sudo chgrp edt-test src/config.toml && chmod 640 src/config.toml
sudo install -m 644 deploy/timetable-web-test.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable timetable-web-test.service
/srv/edt/deploy/update-test.sh main
sudo -u edt-test .venv/bin/python src/auth.py add "me"
```

Then add a site for it to the reverse proxy, forwarding to `127.0.0.1:8091`:

```
test.timetable.example.com {
	encode zstd gzip
	reverse_proxy 127.0.0.1:8091
}
```

### Testing a branch

```sh
git push origin my-branch
ssh <server> /srv/edt/deploy/update-test.sh my-branch
```

The script checks the branch out on the test instance, installs its dependencies, copies
the production data (`data/groups/`, not the access codes) and restarts the test site.
It runs from the production checkout, so a branch cannot change it.

When a branch changes the collector, run a collection on the test instance, for a single
group to keep ADE requests down:

```sh
cd /srv/edt-test && sudo -u edt-test .venv/bin/python src/collect.py --group INFO1D2
```

Once the branch works, merge it into `main` and [update](#updating) production.

## Changing the domain

1. Point the new name to the server (an **A** record), and wait until
   `dig +short timetable.example.com` returns its address.
2. Replace the site name in the reverse proxy configuration, then reload it.

Nothing changes in the code or in `config.toml`. The session cookie is bound to the site
name, so everyone has to sign in again and re-add the home screen icon.

## Monitoring and troubleshooting

| Command | Shows |
|---|---|
| `systemctl list-timers timetable-collect.timer` | Next collection |
| `journalctl -u timetable-collect.service -n 50` | Recent collections (also in `data/collect.log`) |
| `journalctl -u timetable-web.service -f` | The web app, live |
| `systemctl status timetable-web.service` | Whether the web app is running |

- **502 Bad Gateway**: the proxy cannot reach the app. Check
  `systemctl status timetable-web.service`.
- **The app restarts in a loop**, with a message about `[web]` or `[groups]`: the
  configuration is incomplete (step 3).
- **"Code incorrect ou révoqué" for everyone**: `access.json` is missing or unreadable
  by `edt`. Check with `sudo -u edt .venv/bin/python src/auth.py list`.
- **"⚠ données anciennes" on the site**: collections are failing. Check
  `journalctl -u timetable-collect.service`.

## Data

```
data/
  access.json                 access codes (hashes)
  collect.log
  groups/<GROUP>/snapshots/   one snapshot per successful collection
  groups/<GROUP>/changes.json
  groups/<GROUP>/last_run.json
```

A snapshot holds the whole academic year (about 180 KB by the second semester), and
there are 16 per week. After each successful collection, snapshots older than
`[storage] keep_days` (30 by default) are deleted, always keeping the two latest: about
15 MB per group. The latest snapshot is enough for the site, past weeks included; the
older ones are a safety net in case ADE ever loses past courses.
