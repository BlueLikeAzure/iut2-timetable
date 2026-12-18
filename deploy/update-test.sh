#!/bin/sh
# Puts a branch on the test instance, with a fresh copy of the production data.
# From your machine:  ssh <server> /srv/edt/deploy/update-test.sh <branch>
#
# Runs from the production checkout (always main), so the branch under test cannot
# change this script. Makes no request to ADE. To test the collector itself:
#   cd /srv/edt-test && sudo -u edt-test .venv/bin/python src/collect.py --group INFO1D2
set -eu

BRANCH=${1:?usage: update-test.sh <branch>}
TEST=/srv/edt-test

cd "$TEST"
git fetch --prune origin
# Detached on the remote branch: the test checkout never holds local changes.
git checkout --quiet --detach "origin/$BRANCH"
UV_PYTHON_INSTALL_DIR="$TEST/.python" ~/.local/bin/uv sync --locked --no-dev
# Production groups only: access.json stays the test instance's own.
sudo rsync -a --delete --chown=edt-test:edt-test /srv/edt/data/groups/ "$TEST/data/groups/"
sudo systemctl restart timetable-web-test.service
echo "Test instance on $(git log --oneline -1) ($BRANCH)"
systemctl --no-pager --lines=0 status timetable-web-test.service
