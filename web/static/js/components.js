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
    // Set through the CSSOM: the Content-Security-Policy blocks style attributes.
    else if (key === "style") for (const [property, css] of Object.entries(value)) element.style.setProperty(property, String(css));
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
  return h("div", { class: "details" },
    h("dl", {}, rows.map(([term, value]) => [
      h("dt", {}, term),
      h("dd", {}, Array.isArray(value) ? value.map((line) => h("div", {}, line)) : value),
    ])),
    course.has_issues ? h("p", { class: "issue-note" }, "Informations incomplètes dans ADE : vérifier sur l'application de l'UGA.") : null);
}

export function Card(course, onOpen) {
  const openOnKey = (event) => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); onOpen(course); }
  };
  return h("article", {
    class: classes("card", f.subjectClass(course), course.is_exam && "exam", course.is_optional && "optional"),
    role: "button", tabindex: "0", "aria-haspopup": "dialog",
    onclick: () => onOpen(course), onkeydown: openOnKey,
  },
    h("div", { class: "card-top" },
      h("span", { class: "headline" }, f.headline(course)),
      // Vue semaine compacte : seule l'heure de début reste (style.css masque `.end`).
      h("span", { class: "time" }, f.time(course.start), h("span", { class: "end" }, ` – ${f.time(course.end)}`))),
    h("div", { class: "card-name" }, f.truncate(course.label)),
    Room(course, "card-room"),
    Badges(course));
}

// A course's details, in front of the page. The caller appends it to the body and calls
// showModal(); closing removes it. The dialog itself takes the focus (autofocus), so no
// focus ring lands on the close button when it opens.
export function CourseDialog(course) {
  const closeOnBackdrop = (event) => { if (event.target === event.currentTarget) event.currentTarget.close(); };
  return h("dialog", {
    class: classes("course-dialog", f.subjectClass(course), course.is_exam && "exam"),
    "aria-label": course.label, autofocus: true,
    onclick: closeOnBackdrop, onclose: (event) => event.currentTarget.remove(),
  },
    h("div", { class: "dialog-head" },
      h("button", { type: "button", class: "dialog-close", "aria-label": "Fermer",
        onclick: (event) => event.currentTarget.closest("dialog").close() }, "×"),
      h("div", { class: "card-top" },
        h("span", { class: "headline" }, f.headline(course)),
        h("span", { class: "time" }, `${f.time(course.start)} – ${f.time(course.end)}`)),
      h("div", { class: "card-name" }, course.label),
      Room(course, "card-room"),
      Badges(course)),
    Details(course));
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

function Cards(courses, onOpen) {
  return h("div", { class: "cards" }, courses.map((course) => Card(course, onOpen)));
}

function emptyText(day, window) {
  const outside = window && (day < window.start || day > window.end);
  return outside ? "En dehors de la période récupérée." : "Pas de cours.";
}

export function DayView({ day, courses, window, onOpen, onPrev, onNext }) {
  const isToday = day === f.today();
  return h("section", { class: "day" },
    Pager({ title: f.dayTitle(day), subtitle: isToday ? "Aujourd'hui" : null, onPrev, onNext, todayHref: "#/jour" }),
    courses.length ? Cards(courses, onOpen) : h("p", { class: "empty" }, emptyText(day, window)));
}

// The week is a single CSS grid: one column per day, one row per quarter hour. Every
// day shares the same time scale, so a late start, an early finish and the lunch
// break are visible, and a row that grows (a card taller than its slots) grows for every day.
const SLOT_MINUTES = 15;
const GRID_START = 8 * f.MINUTES_PER_HOUR;   // the grid always covers 08:00 to 18:00,
const GRID_END = 18 * f.MINUTES_PER_HOUR;    // and widens when a course goes beyond
const LUNCH_START = 12 * f.MINUTES_PER_HOUR;
const LUNCH_END = 13.5 * f.MINUTES_PER_HOUR;
const SHORT_COURSE_MINUTES = 60;             // too short for the full card: no top line
const FIRST_SLOT_ROW = 2;                    // row 1 holds the day titles
const FIRST_DAY_COLUMN = 2;                  // column 1 holds the hour labels
const EMPTY_DAY_ROWS = 8;
const WEEK_DAYS = 7;
const SATURDAY = 5;

function gridBounds(courses) {
  const hour = f.MINUTES_PER_HOUR;
  return {
    start: Math.min(GRID_START, ...courses.map((course) => Math.floor(f.minutesOfDay(course.start) / hour) * hour)),
    end: Math.max(GRID_END, ...courses.map((course) => Math.ceil(f.minutesOfDay(course.end) / hour) * hour)),
  };
}

// Courses that overlap share one grid area, stacked: placed separately, they would cover
// each other. No overlap has been seen in ADE so far.
function overlapGroups(courses) {
  const groups = [];
  for (const course of courses) {
    const last = groups.at(-1);
    if (last && new Date(course.start) < new Date(last.end)) {
      last.courses.push(course);
      if (new Date(course.end) > new Date(last.end)) last.end = course.end;
    } else {
      groups.push({ courses: [course], start: course.start, end: course.end });
    }
  }
  return groups;
}

function WeekDayTitle(day, column) {
  return h("div", { class: classes("week-day", day === f.today() && "today"), "data-day": day, style: { "grid-column": column } },
    h("h3", {}, h("a", { href: `#/jour/${day}` },
      h("span", { class: "day-long" }, f.weekdayTitle(day)),
      h("span", { class: "day-short" }, f.shortDay(`${day}T12:00:00Z`)))));
}

function HourScale(bounds, rowAt) {
  const hours = [];
  for (let minutes = bounds.start; minutes <= bounds.end; minutes += f.MINUTES_PER_HOUR) hours.push(minutes);
  return [
    h("div", { class: "week-gutter", style: { "grid-row": `1 / ${rowAt(bounds.end)}` } }),
    h("div", { class: "week-lunch", style: { "grid-row": `${rowAt(LUNCH_START)} / ${rowAt(LUNCH_END)}` } }),
    hours.map((minutes) => [
      h("div", { class: "week-line", style: { "grid-row": rowAt(minutes) } }),
      h("div", { class: "week-hour", style: { "grid-row": rowAt(minutes) } }, `${minutes / f.MINUTES_PER_HOUR}h`),
    ]),
  ];
}

function WeekDayCourses({ day, column, courses, window, onOpen, rowAt }) {
  if (!courses.length) {
    return h("p", { class: "empty", style: { "grid-column": column, "grid-row": `${FIRST_SLOT_ROW} / span ${EMPTY_DAY_ROWS}` } },
      emptyText(day, window));
  }
  return overlapGroups(courses).map((group) => {
    const start = f.minutesOfDay(group.start);
    const end = f.minutesOfDay(group.end);
    return h("div", {
      class: classes("week-slot", end - start <= SHORT_COURSE_MINUTES && "short"),
      style: { "grid-column": column, "grid-row": `${rowAt(start, Math.floor)} / ${rowAt(end, Math.ceil)}` },
    }, Cards(group.courses, onOpen));
  });
}

// Sur mobile, `mode` vaut « two » (deux jours à l'écran, défilement horizontal) ou « all »
// (tous les jours dans l'écran, cartes compactes). Le bouton qui bascule est dans l'en-tête.
export function WeekView({ monday, courses, window, onOpen, onPrev, onNext, mode }) {
  const days = Array.from({ length: WEEK_DAYS }, (_, n) => f.addDays(monday, n)).filter((day) =>
    f.weekday(day) < SATURDAY || courses.some((course) => f.dayOfCourse(course) === day));  // empty weekend: hidden
  const bounds = gridBounds(courses);
  const rowAt = (minutes, round = Math.round) => FIRST_SLOT_ROW + round((minutes - bounds.start) / SLOT_MINUTES);
  const isThisWeek = monday === f.mondayOf(f.today());
  return h("section", { class: classes("week", mode === "all" && "all") },
    Pager({ title: `Semaine du ${f.dayTitle(monday).replace(/^\S+ /, "")}`, subtitle: isThisWeek ? "Cette semaine" : null,
      onPrev, onNext, todayHref: "#/semaine" }),
    h("div", { class: "week-days", style: { "--days": days.length, "--slots": (bounds.end - bounds.start) / SLOT_MINUTES } },
      // Day titles first: positionWeek (app.js) measures scrolling from the first one.
      days.map((day, index) => WeekDayTitle(day, FIRST_DAY_COLUMN + index)),
      HourScale(bounds, rowAt),
      days.map((day, index) => WeekDayCourses({
        day, column: FIRST_DAY_COLUMN + index, window, rowAt, onOpen,
        courses: courses.filter((course) => f.dayOfCourse(course) === day),
      }))));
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
