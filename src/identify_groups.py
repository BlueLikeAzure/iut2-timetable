"""Trouve le nom du groupe derrière un identifiant de ressource ADE, pour remplir [groups].

ADE ne montre pas les identifiants : on les lit dans le lien d'export iCalendar
(« resources=40442 », ou « resources=40441,40442,… » si plusieurs groupes sont
sélectionnés à la fois). Ce script télécharge l'export de chaque identifiant donné,
une requête par identifiant avec une pause entre deux, et regarde quel groupe
revient le plus souvent dans les cours (lignes INFO1D2… de DESCRIPTION).

Usage :
    uv run python src/identify_groups.py "<lien d'export ADE>" [autre lien ou identifiant…]
    uv run python src/identify_groups.py 40441 40442

Sortie : des lignes « INFO1D1 = 40441 » à copier dans la section [groups] de config.toml.
Un identifiant de demi-groupe (INFO1A = A1 + A2) donne presque autant de cours aux deux
groupes : s'il en revendique un déjà trouvé, on garde l'identifiant à l'écart le plus net.
Ne demande à ADE que les identifiants donnés ; n'écrit rien.
"""

import re
import sys
import time
from collections import Counter
from urllib.parse import parse_qs, urlparse

import icalendar

from collect import DEFAULT_PAUSE
from fetch import build_url, fetch_ics, load_config, window
from parser import GROUP_RE

RESOURCE_RE = re.compile(r"\d+")


def resource_ids(args):
    """Identifiants trouvés dans des liens d'export ou donnés tels quels, sans doublon, dans l'ordre."""
    ids = []
    for arg in args:
        if arg.isdigit():
            found = [arg]
        else:
            values = parse_qs(urlparse(arg).query).get("resources", [])
            found = [i for v in values for i in RESOURCE_RE.findall(v)]
            if not found:
                raise ValueError(f"pas de « resources= » dans : {arg[:80]}")
        ids += [int(i) for i in found if int(i) not in ids]
    return ids


def group_counts(data):
    """Combien de cours mentionnent chaque groupe (une fois par cours)."""
    counts = Counter()
    for event in icalendar.Calendar.from_ical(data).events:
        lines = str(event.get("DESCRIPTION", "")).split("\n")
        counts.update({line.strip() for line in lines if GROUP_RE.fullmatch(line.strip())})
    return counts


def dominant_group(counts):
    """Le groupe de l'export : celui qui revient le plus, s'il est seul en tête. Sinon None."""
    top = counts.most_common(2)
    if not top or (len(top) == 2 and top[0][1] == top[1][1]):
        return None
    return top[0][0]


def margin(counts):
    """Écart entre le premier groupe et le suivant : grand pour un vrai groupe de TP."""
    top = counts.most_common(2) + [(None, 0)]
    return top[0][1] - top[1][1]


def keep_clearest(found):
    """found : (identifiant, groupe, écart). Un seul identifiant par groupe, le plus net.

    Renvoie ({groupe: identifiant}, [(identifiant écarté, groupe), …]).
    """
    best = {}
    for resource, group, gap in found:
        if group not in best or gap > best[group][1]:
            best[group] = (resource, gap)
    kept = {group: resource for group, (resource, _) in best.items()}
    dropped = [(resource, group) for resource, group, _ in found if kept[group] != resource]
    return kept, dropped


def main(argv):
    if not argv:
        print(__doc__)
        return 1
    try:
        ids = resource_ids(argv)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1

    config = load_config()
    start, end = window(config["fetch"]["days_ahead"])
    found = []
    for i, resource in enumerate(ids):
        if i:
            time.sleep(config["fetch"].get("pause", DEFAULT_PAUSE))
        try:
            counts = group_counts(fetch_ics(build_url(config, resource, start, end), config["fetch"]["timeout"]))
        except Exception as e:
            print(f"# {resource} : export impossible ({type(e).__name__})", file=sys.stderr)
            continue
        group = dominant_group(counts)
        detail = ", ".join(f"{g} {n}" for g, n in counts.most_common(3)) or "aucun groupe INFO1A1… reconnu"
        if group:
            found.append((resource, group, margin(counts)))
            print(f"# {resource} -> {group}  ({detail})", file=sys.stderr)
        else:
            print(f"# {resource} -> indéterminé ({detail}) : à vérifier dans ADE", file=sys.stderr)

    kept, dropped = keep_clearest(found)
    for resource, group in dropped:
        print(f"# {resource} écarté : {group} est déjà {kept[group]}, plus net "
              f"(sans doute un demi-groupe)", file=sys.stderr)
    print("\n[groups]")
    for group in sorted(kept):
        print(f"{group} = {kept[group]}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
