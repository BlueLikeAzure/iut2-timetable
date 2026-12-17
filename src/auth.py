"""Authentification : un code d'accès par personne, un cookie de session signé.

Le site n'est pas ouvert à tous : l'administrateur (celui qui l'héberge) crée un
code par personne invitée et peut le révoquer à tout moment.

- Les codes ne sont jamais stockés en clair : seulement leur empreinte SHA-256,
  dans data/access.json (hors du dépôt). Un hachage lent comme scrypt est
  inutile : un code est aléatoire, pas un mot choisi par quelqu'un.
- Le cookie de session contient l'identifiant du code, sa date d'expiration et
  une signature HMAC faite avec session_secret. Sans ce secret, impossible de
  fabriquer ou de prolonger un cookie. À chaque requête, le serveur vérifie
  aussi que le code n'a pas été révoqué : révoquer un code déconnecte tout de
  suite les appareils de cette personne. Changer le secret déconnecte tout le monde.

Gérer les codes (sur la VM, sous le compte edt, voir DEPLOY.md) :

    python src/auth.py add "Léa"       crée un code et affiche le lien d'invitation
    python src/auth.py list            liste les codes, actifs et révoqués
    python src/auth.py revoke "Léa"    révoque un code (par nom ou identifiant)
    python src/auth.py secret          génère un session_secret pour config.toml
"""

import argparse
import base64
import hashlib
import hmac
import json
import os
import secrets
import sys
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

ACCESS_FILE = "access.json"

# Pas de 0/O, 1/I/L : un code se recopie sans ambiguïté. 12 caractères parmi 31,
# soit environ 59 bits : impossible à deviner avec 5 essais par quart d'heure.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 12


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


# --- Codes d'accès ---------------------------------------------------------------

def new_code():
    """« ABCD-EFGH-JKMN » : trois blocs de quatre, plus faciles à lire et à recopier."""
    raw = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
    return "-".join(raw[i:i + 4] for i in range(0, CODE_LENGTH, 4))


def normalize_code(code):
    """Tolère les minuscules, les espaces et les tirets oubliés ou en trop."""
    return "".join(ch for ch in code.upper() if ch.isalnum())


def code_hash(code):
    return hashlib.sha256(normalize_code(code).encode()).hexdigest()


def load_access(path):
    path = Path(path)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["codes"]


def save_access(path, codes):
    from storage import write_json_atomic  # import tardif : le serveur n'écrit jamais ce fichier
    write_json_atomic(path, {"codes": codes})


def add_code(path, name, now=None):
    """Crée un code pour `name` ; renvoie le code en clair (il n'est affiché qu'une fois)."""
    codes = load_access(path)
    if any(c["name"] == name and not c["revoked_at"] for c in codes):
        raise ValueError(f"« {name} » a déjà un code actif : le révoquer d'abord, ou choisir un autre nom")
    code = new_code()
    codes.append({
        "id": secrets.token_hex(4),
        "name": name,
        "hash": code_hash(code),
        "created_at": (now or datetime.now(timezone.utc)).isoformat(timespec="seconds"),
        "revoked_at": None,
    })
    save_access(path, codes)
    return code


def revoke_code(path, who, now=None):
    """Révoque le code actif dont le nom ou l'identifiant est `who` ; renvoie l'entrée."""
    codes = load_access(path)
    matches = [c for c in codes if who in (c["name"], c["id"]) and not c["revoked_at"]]
    if not matches:
        raise ValueError(f"aucun code actif pour « {who} »")
    for c in matches:
        c["revoked_at"] = (now or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    save_access(path, codes)
    return matches


class AccessCodes:
    """Lecture de data/access.json par le serveur, relue seulement quand le fichier change.

    Le serveur ne fait que lire : les codes se gèrent avec la ligne de commande.
    """

    def __init__(self, path):
        self.path = Path(path)
        self._stamp = None
        self._by_hash = {}
        self._active = set()

    def _refresh(self):
        try:
            stat = os.stat(self.path)
            stamp = (stat.st_mtime_ns, stat.st_size)
        except FileNotFoundError:
            stamp = None
        if stamp != self._stamp:
            active = [c for c in load_access(self.path) if not c["revoked_at"]]
            self._by_hash = {c["hash"]: c["id"] for c in active}
            self._active = {c["id"] for c in active}
            self._stamp = stamp

    def check(self, code):
        """Identifiant du code s'il est valide et actif, sinon None."""
        self._refresh()
        candidate = code_hash(code)
        # compare_digest : la durée de la réponse ne dit rien sur les empreintes connues.
        return next((cid for h, cid in self._by_hash.items() if hmac.compare_digest(h, candidate)), None)

    def is_active(self, code_id):
        self._refresh()
        return code_id in self._active


# --- Sessions ----------------------------------------------------------------------

def _sign(secret, message):
    return _b64(hmac.new(secret.encode(), message.encode(), hashlib.sha256).digest())


def new_session(secret, code_id, days, now):
    """Valeur du cookie : « <id du code>.<expiration en secondes Unix>.<signature> »."""
    expires = int(now + days * 86400)
    return f"{code_id}.{expires}.{_sign(secret, f'session:{code_id}:{expires}')}"


def session_code(secret, value, now):
    """Identifiant du code d'une session valide et non expirée, sinon None.

    Ne dit pas si le code est encore actif : voir AccessCodes.is_active.
    """
    if not value or value.count(".") != 2:
        return None
    code_id, expires, signature = value.split(".")
    if not (code_id.isalnum() and expires.isdigit()):
        return None
    if hmac.compare_digest(signature, _sign(secret, f"session:{code_id}:{expires}")) and int(expires) > now:
        return code_id
    return None


class LoginLimiter:
    """Échecs de connexion récents, par adresse IP et au total.

    La limite globale protège même contre quelqu'un qui change d'adresse à
    chaque essai. Contrepartie : pendant un blocage, une nouvelle connexion est
    impossible, mais les appareils déjà connectés gardent leur cookie.
    En mémoire : un redémarrage du serveur remet les compteurs à zéro.
    """

    def __init__(self, per_ip=5, total=20, window_seconds=15 * 60):
        self.per_ip, self.total, self.window = per_ip, total, window_seconds
        self.failures = defaultdict(deque)  # ip -> instants des échecs
        self.all_failures = deque()

    def _forget_old(self, now):
        for times in [*self.failures.values(), self.all_failures]:
            while times and times[0] <= now - self.window:
                times.popleft()

    def blocked(self, ip, now):
        self._forget_old(now)
        return len(self.failures[ip]) >= self.per_ip or len(self.all_failures) >= self.total

    def record_failure(self, ip, now):
        self.failures[ip].append(now)
        self.all_failures.append(now)

    def forget(self, ip):
        self.failures.pop(ip, None)


# --- Ligne de commande -------------------------------------------------------------

def main(argv=None):
    from fetch import load_config
    from storage import resolve_data_dir

    cli = argparse.ArgumentParser(description="Codes d'accès au site.")
    sub = cli.add_subparsers(dest="command", required=True)
    sub.add_parser("add", help="créer un code pour une personne").add_argument("name")
    sub.add_parser("list", help="lister les codes")
    sub.add_parser("revoke", help="révoquer un code (nom ou identifiant)").add_argument("who")
    sub.add_parser("secret", help="générer un session_secret")
    args = cli.parse_args(argv)

    if args.command == "secret":
        print("À copier dans la section [web] de src/config.toml :\n")
        print(f'session_secret = "{secrets.token_urlsafe(32)}"')
        print("\nLe changer plus tard déconnecte tous les appareils.")
        return 0

    config = load_config()
    path = resolve_data_dir(config) / ACCESS_FILE
    try:
        if args.command == "add":
            code = add_code(path, args.name)
            print(f"Code de {args.name} : {code}")
            url = config.get("web", {}).get("public_url")
            if url:
                print(f"Lien d'invitation : {url.rstrip('/')}/login?code={normalize_code(code)}")
            print("Il n'est affiché qu'une fois : seule son empreinte est enregistrée.")
        elif args.command == "list":
            for c in load_access(path):
                state = f"révoqué le {c['revoked_at'][:10]}" if c["revoked_at"] else "actif"
                print(f"{c['id']}  {c['name']:<24} créé le {c['created_at'][:10]}  {state}")
        elif args.command == "revoke":
            for c in revoke_code(path, args.who):
                print(f"Révoqué : {c['name']} ({c['id']}). Ses appareils sont déconnectés.")
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
