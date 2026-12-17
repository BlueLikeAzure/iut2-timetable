// Composants d'interface : chacun est une fonction qui reçoit des données et
// renvoie un élément DOM, comme un composant React renvoie du JSX.

import * as f from "./format.js";

// Petit équivalent de React.createElement : h("p", { class: "x" }, "texte", enfant…).
// Le texte passe toujours par des nœuds texte, jamais par innerHTML : un nom venu
// d'ADE qui contiendrait du HTML s'afficherait tel quel, sans être interprété.
export function h(tag, props, ...children) {
  const element = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value == null || value === false) continue;
    if (key.startsWith("on")) element.addEventListener(key.slice(2), value);
    else if (key === "class") element.className = value;
    else element.setAttribute(key, value === true ? "" : value);
  }
  for (const child of children.flat(Infinity)) {
    if (child == null || child === false) continue;
    element.append(child instanceof Node ? child : String(child));
  }
  return element;
}

const classes = (...names) => names.filter(Boolean).join(" ");

export function StatusBar(status, group, now = new Date()) {
  if (!group) return h("p", { class: "status-line" }, "Choisis ton groupe");
  if (!status) return h("p", { class: "status-line" }, "Chargement…");
  const failed = status.last_run && status.last_run.status !== "ok";
  const warn = status.stale || failed;
  return h("p", { class: classes("status-line", warn && "warn") },
    h("strong", {}, group), " · ",
    warn ? "⚠ " : null,
    status.last_success_at ? `Mis à jour ${f.ago(status.last_success_at, now)}` : "Aucune donnée",
    failed ? " · dernière collecte en échec" : status.stale ? " · données anciennes" : null);
}

function Badges(course) {
  const badges = [];
  if (course.is_exam) badges.push(h("span", { class: "badge exam" }, "Contrôle"));
  if (course.is_optional) badges.push(h("span", { class: "badge optional" }, "Optionnel"));
  if (course.has_issues) badges.push(h("span", { class: "badge issue" }, "Infos manquantes"));
  for (const kind of course.recent_changes.filter((k) => f.BADGE_KINDS.includes(k))) {
    badges.push(h("span", { class: "badge recent" }, f.KIND_LABELS[kind]));
  }
  return badges.length ? h("div", { class: "badges" }, badges) : null;
}

function Room(course, className) {
  const room = f.roomInfo(course);
  return h("div", { class: classes(className, room.pending && "pending") },
    room.text,
    room.extra ? h("span", { class: "more" }, ` +${room.extra}`) : null,
    course.building === "BR" ? h("span", { class: "building" }, "Brenier") : null);
}

function Details(course) {
  const rows = [
    ["Intitulé", course.course_name.length ? course.course_name : [course.summary]],
    ["Enseignant", course.teacher ?? "—"],
    ["Salles", course.room_pending ? "à venir" : f.roomsText(course.rooms) + (course.building === "BR" ? " (Brenier)" : "")],
    ["Groupe", course.group ?? "—"],
    ["Horaire", `${f.dayTitle(f.dayOfCourse(course))}, ${f.time(course.start)} – ${f.time(course.end)}`],
    ["ADE", course.summary],
  ];
  // Un clic dans les détails ne replie pas la carte : on peut sélectionner le texte.
  return h("div", { class: "details", onclick: (event) => event.stopPropagation() },
    h("dl", {}, rows.map(([term, value]) => [
      h("dt", {}, term),
      h("dd", {}, Array.isArray(value) ? value.map((line) => h("div", {}, line)) : value),
    ])),
    course.has_issues ? h("p", { class: "issue-note" }, "Informations incomplètes dans ADE : vérifier sur l'application de l'UGA.") : null);
}

export function Card(course, { expanded, onToggle }) {
  const toggleOnKey = (event) => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onToggle(); }
  };
  return h("article", {
    class: classes("card", f.subjectClass(course), course.is_exam && "exam", course.is_optional && "optional"),
    role: "button", tabindex: "0", "aria-expanded": String(expanded),
    onclick: onToggle, onkeydown: toggleOnKey,
  },
    h("div", { class: "card-top" },
      h("span", { class: "headline" }, f.headline(course)),
      // Vue semaine compacte : seule l'heure de début reste (style.css masque `.end`).
      h("span", { class: "time" }, f.time(course.start), h("span", { class: "end" }, ` – ${f.time(course.end)}`))),
    h("div", { class: "card-name" }, f.truncate(course.label)),
    Room(course, "card-room"),
    Badges(course),
    expanded ? Details(course) : null);
}

// Une fois la moitié du cours en cours passée, le suivant devient l'information
// principale : c'est là qu'il faudra aller ensuite.
function pastHalf(course, now) {
  const start = new Date(course.start).getTime();
  return now.getTime() >= start + (new Date(course.end).getTime() - start) / 2;
}

// Écran principal : où aller maintenant.
export function NextScreen(data, now = new Date()) {
  // Seulement si le suivant est le même jour : en fin de journée, on garde le cours en cours.
  const switched = data.current != null && data.next != null && pastHalf(data.current, now) &&
    f.dayOfCourse(data.next) === f.dayOfCourse(data.current);
  const course = switched ? data.next : data.current ?? data.next;
  if (!course) return h("section", { class: "next" }, h("p", { class: "empty" }, "Aucun cours à venir dans l'emploi du temps publié."));
  const isCurrent = data.current != null && !switched;
  return h("section", { class: classes("next", f.subjectClass(course), course.is_exam && "exam", course.is_optional && "optional") },
    h("p", { class: "next-when" }, isCurrent ? `En cours · jusqu'à ${f.time(course.end)}` : `Prochain cours · ${f.untilLabel(course, now)}`),
    course.is_exam ? h("p", { class: "exam-banner" }, "Contrôle") : null,
    Room(course, "next-room"),
    course.rooms.length > 1 ? h("p", { class: "next-all-rooms" }, course.rooms.join(" · ")) : null,
    h("p", { class: "next-time" }, `${f.time(course.start)} – ${f.time(course.end)}`),
    h("p", { class: "next-name" }, course.label),
    h("p", { class: "next-type" }, f.headline(course)),
    Badges(course),
    isCurrent && data.next
      ? Following(data.next, `Ensuite · ${f.dayOfCourse(data.next) === f.dayKeyOf(now) ? f.time(data.next.start) : f.untilLabel(data.next, now)}`)
      : null,
    switched ? Following(data.current, `En cours · jusqu'à ${f.time(data.current.end)}`) : null);
}

// Bandeau d'un autre cours sous le principal : « Ensuite » ou « En cours ».
function Following(course, when) {
  const room = f.roomInfo(course);
  return h("div", { class: classes("following", f.subjectClass(course)) },
    h("span", {}, when),
    h("strong", { class: room.pending ? "pending" : null }, room.text + (room.extra ? ` +${room.extra}` : "")),
    h("span", {}, f.truncate(course.label, 14)));
}

function Pager({ title, subtitle, onPrev, onNext, todayHref }) {
  return h("div", { class: "pager" },
    h("button", { type: "button", "data-nav": "prev", "aria-label": "Précédent", onclick: onPrev }, "‹"),
    h("div", { class: "pager-title" },
      h("h2", {}, title),
      subtitle ? h("p", {}, subtitle) : todayHref ? h("a", { href: todayHref }, "Revenir à aujourd'hui") : null),
    h("button", { type: "button", "data-nav": "next", "aria-label": "Suivant", onclick: onNext }, "›"));
}

function Cards(courses, { expanded, onToggle }) {
  return h("div", { class: "cards" },
    courses.map((course) => Card(course, { expanded: expanded.has(course.uid), onToggle: () => onToggle(course.uid) })));
}

function emptyText(day, window) {
  const outside = window && (day < window.start || day > window.end);
  return outside ? "En dehors de la période récupérée." : "Pas de cours.";
}

export function DayView({ day, courses, window, expanded, onToggle, onPrev, onNext }) {
  const isToday = day === f.today();
  return h("section", { class: "day" },
    Pager({ title: f.dayTitle(day), subtitle: isToday ? "Aujourd'hui" : null, onPrev, onNext, todayHref: "#/jour" }),
    courses.length ? Cards(courses, { expanded, onToggle }) : h("p", { class: "empty" }, emptyText(day, window)));
}

// Sur mobile, `mode` vaut « two » (deux jours à l'écran, défilement horizontal) ou « all »
// (tous les jours dans l'écran, cartes compactes). Le bouton qui bascule est dans l'en-tête.
export function WeekView({ monday, courses, window, expanded, onToggle, onPrev, onNext, mode, onPick }) {
  const days = [0, 1, 2, 3, 4, 5, 6].map((n) => f.addDays(monday, n));
  const isThisWeek = monday === f.mondayOf(f.today());
  return h("section", { class: classes("week", mode === "all" && "all") },
    Pager({ title: `Semaine du ${f.dayTitle(monday).replace(/^\S+ /, "")}`, subtitle: isThisWeek ? "Cette semaine" : null,
      onPrev, onNext, todayHref: "#/semaine" }),
    h("div", { class: "week-days" }, days.map((day) => {
      const ofDay = courses.filter((course) => f.dayOfCourse(course) === day);
      if (f.weekday(day) >= 5 && ofDay.length === 0) return null;  // week-end vide : masqué
      // Vue compacte : toucher un cours rouvre ce jour en « 2 jours », cours déplié.
      // Les cartes n'y sont jamais dépliées : trop étroit pour les détails.
      const cards = mode === "all"
        ? { expanded: new Set(), onToggle: (uid) => onPick(day, uid) }
        : { expanded, onToggle };
      return h("div", { class: classes("week-day", day === f.today() && "today"), "data-day": day },
        h("h3", {}, h("a", { href: `#/jour/${day}` },
          h("span", { class: "day-long" }, f.dayTitle(day)),
          h("span", { class: "day-short" }, f.shortDay(`${day}T12:00:00Z`)))),
        ofDay.length ? Cards(ofDay, cards) : h("p", { class: "empty" }, emptyText(day, window)));
    })));
}

function ChangeDetail(item) {
  if (item.type !== "modified") return h("p", { class: "change-detail" }, `${f.time(item.course.start)} – ${f.time(item.course.end)} · ${f.roomsText(item.course.rooms)}`);
  const { before, after, course } = item;
  const lines = [];
  if ("rooms" in before) lines.push(`Salle : ${f.roomsText(before.rooms)} → ${f.roomsText(after.rooms)}`);
  if ("start" in before || "end" in before) {
    const was = `${f.time(before.start ?? course.start)} – ${f.time(before.end ?? course.end)}`;
    const day = "start" in before && f.dayKeyOf(new Date(before.start)) !== f.dayOfCourse(course) ? `${f.shortDay(before.start)} ` : "";
    lines.push(`Horaire : ${day}${was} → ${f.time(course.start)} – ${f.time(course.end)}`);
  }
  if ("teacher" in before) lines.push(`Enseignant : ${before.teacher ?? "—"} → ${after.teacher ?? "—"}`);
  if ("course_name" in before) lines.push(`Intitulé : ${before.course_name.join(", ") || "—"} → ${after.course_name.join(", ") || "—"}`);
  return h("div", { class: "change-detail" }, lines.map((line) => h("p", {}, line)));
}

function ChangeItem(item, now) {
  const detected = h("p", { class: "change-detected" }, `détecté ${f.ago(item.detected_at, now)}`);
  if (item.type === "mass") {
    const m = item.mass;
    return h("li", { class: "change mass" },
      h("p", { class: "change-what" }, f.MASS_LABELS[m.kind]),
      h("p", { class: "change-detail" }, `${m.appeared} cours apparus, ${m.disappeared} disparus, du ${f.dayTitle(m.from_day)} au ${f.dayTitle(m.to_day)}`),
      detected);
  }
  const course = item.course;
  const kinds = item.type === "modified" ? item.kinds : [item.type];
  const minor = !kinds.some((kind) => f.BADGE_KINDS.includes(kind) || kind === "removed");
  return h("li", { class: classes("change", f.subjectClass(course), minor && "minor", item.type === "removed" && "removed") },
    h("p", { class: "change-what" }, kinds.map((kind) => f.KIND_LABELS[kind]).join(" · ")),
    h("p", { class: "change-course" },
      `${f.shortDay(course.start)} · ${course.label}${course.type && course.type !== course.label ? ` ${course.type}` : ""}`),
    ChangeDetail(item),
    detected);
}

export function ChangesView({ items, days }, now = new Date()) {
  return h("section", { class: "changes" },
    h("a", { class: "back", href: "#/reglages" }, "‹ Réglages"),
    h("h2", {}, "Changements récents"),
    items.length
      ? h("ul", {}, items.map((item) => ChangeItem(item, now)))
      : h("p", { class: "empty" }, `Aucun changement sur les cours à venir depuis ${days} jours.`));
}

// Ouvert par la roue crantée : le groupe, les changements (surtout pour vérifier la collecte)
// et la déconnexion.
export function SettingsView({ group, changes, recent }) {
  return h("section", { class: "settings" },
    h("h2", {}, "Réglages"),
    h("a", { class: "settings-row", href: "#/groupe" },
      h("span", {}, "Groupe"),
      h("span", { class: "count" }, `${group} ›`)),
    h("a", { class: "settings-row", href: "#/changements" },
      h("span", {}, "Changements récents", recent ? h("span", { class: "dot" }) : null),
      h("span", { class: "count" }, `${changes?.changes.length ?? "…"} ›`)),
    h("form", { class: "logout", method: "post", action: "/logout" }, h("button", { type: "submit" }, "Se déconnecter")));
}

// Premier lancement sur un appareil, ou « Groupe » dans les réglages.
export function GroupPicker({ groups, current, onPick }) {
  return h("section", { class: "settings group-picker" },
    h("h2", {}, "Ton groupe"),
    groups.length
      ? h("div", { class: "group-grid" }, groups.map((name) =>
          h("button", {
            type: "button",
            class: classes("group-choice", name === current && "active"),
            "aria-pressed": name === current ? "true" : "false",
            onclick: () => onPick(name),
          }, name)))
      : h("p", { class: "empty" }, "Aucun groupe n'est encore configuré sur ce serveur."),
    h("p", { class: "group-note" }, "Retenu sur cet appareil. Ton groupe n'y est pas ? Demande à la personne qui héberge le site."));
}

export const Loading = () => h("p", { class: "empty" }, "Chargement…");

export function ErrorView(error, onRetry) {
  return h("div", { class: "error" },
    h("p", {}, `Impossible de charger les données (${error.message}).`),
    h("button", { type: "button", onclick: onRetry }, "Réessayer"));
}
