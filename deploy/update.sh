#!/bin/sh
# Met le site à jour avec la dernière version poussée sur GitHub.
# Depuis ta machine : ssh <serveur> /srv/edt/deploy/update.sh
#
# Ne touche ni aux unités systemd ni à Caddy (voir DEPLOY.md) : un git pull ne
# doit jamais pouvoir changer ce qui tourne en root, ni sous quel compte.
set -eu

cd /srv/edt
# --ff-only : refuse si le code du serveur a été modifié sur place au lieu d'écraser.
git pull --ff-only
# Python est installé par uv dans /srv/edt/.python, pas dans le dossier personnel
# de ubuntu que le compte edt ne peut pas lire. --locked : exactement uv.lock.
UV_PYTHON_INSTALL_DIR=/srv/edt/.python ~/.local/bin/uv sync --locked --no-dev
sudo systemctl restart timetable-web.service
# La collecte n'a pas besoin d'être relancée : elle prendra le nouveau code à son prochain passage.
systemctl --no-pager --lines=0 status timetable-web.service
