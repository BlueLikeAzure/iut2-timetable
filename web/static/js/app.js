// État, navigation et chargement des données. Tout ce qui s'affiche se déduit
// de `state` et de l'adresse (#/jour/2026-11-19…) : à chaque changement, on
// reconstruit la vue entière, comme React le ferait.

import * as api from "./api.js";
import * as f from "./format.js";
import { ChangesView, DayView, ErrorView, GroupPicker, Loading, NextScreen, SettingsView, StatusBar, WeekView } from "./components.js";

const state = {
  group: loadGroup(),    // groupe choisi sur cet appareil (« INFO1D2 »), null au premier lancement
  groups: null,          // groupes proposés par le serveur (/api/groups)
  status: null,          // réponse de /api/status
  next: null,            // réponse de /api/next
  nextLoadedAt: 0,
  weeks: new Map(),      // lundi « AAAA-MM-JJ » -> réponse de /api/courses pour la semaine
  changes: null,         // réponse de /api/changes
  expanded: new Set(),   // uid des cartes dépliées
  refreshedAt: 0,
  weekMode: loadWeekMode(),  // vue Semaine sur mobile : "two" (2 jours) ou "all" (compacte)
  weekScroll: new Map(),     // lundi -> position du défilement horizontal en « 2 jours »
  weekFocus: null,           // jour à afficher en premier au prochain rendu de la semaine
};

const $status = document.getElementById("status");
const $view = document.getElementById("view");
const REFRESH_EVERY = 10 * 60 * 1000;
const $weekToggle = document.getElementById("week-toggle");
const WIDE = window.matchMedia("(min-width: 960px)");  // grand écran : la semaine tient en colonnes

// Le choix « 2 jours » / « Semaine » est retenu par l'appareil. Le stockage peut être
// indisponible (navigation privée) : on retombe alors sur « 2 jours ».
// Le groupe est retenu par l'appareil, comme le mode de la semaine.
function loadGroup() {
  try { return localStorage.getItem("group"); } catch { return null; }
}
function chooseGroup(name) {
  try { localStorage.setItem("group", name); } catch {}
  state.group = name;
  api.setGroup(name);
  // Les données en mémoire sont celles de l'ancien groupe.
  Object.assign(state, { status: null, next: null, changes: null });
  state.weeks.clear();
  state.expanded.clear();
  state.weekScroll.clear();
  if (location.hash !== "#/") location.hash = "#/";
  refresh();
}

function forgetGroup() {
  try { localStorage.removeItem("group"); } catch {}
  state.group = null;
  state.groups = null;  // la liste a changé aussi
  render();
}

function loadWeekMode() {
  try { return localStorage.getItem("weekMode") === "all" ? "all" : "two"; } catch { return "two"; }
}
function setWeekMode(mode) {
  state.weekMode = mode;
  try { localStorage.setItem("weekMode", mode); } catch {}
  render();
}

// En « 2 jours », la semaine défile horizontalement : on garde la position entre deux
// rendus (une carte dépliée reconstruit la vue), et on ouvre sur aujourd'hui.
function positionWeek(monday) {
  const scroller = $view.querySelector(".week-days");
  if (!scroller || state.weekMode !== "two") return;
  const focus = state.weekFocus;
  state.weekFocus = null;
  const target = scroller.querySelector(`[data-day="${focus ?? f.today()}"]`);
  if (focus || !state.weekScroll.has(monday)) {
    scroller.scrollLeft = target ? target.offsetLeft - scroller.firstElementChild.offsetLeft : 0;
  } else {
    scroller.scrollLeft = state.weekScroll.get(monday);
  }
  scroller.addEventListener("scroll", () => state.weekScroll.set(monday, scroller.scrollLeft), { passive: true });
}

// #/ · #/jour/2026-11-19 · #/semaine/2026-11-16 · #/reglages · #/changements · #/groupe
function parseRoute() {
  if (!state.group) return { view: "group" };  // rien à afficher tant qu'aucun groupe n'est choisi
  const [, name = "", arg = ""] = location.hash.replace(/^#/, "").split("/");
  const day = /^\d{4}-\d{2}-\d{2}$/.test(arg) ? arg : f.today();
  if (name === "jour") return { view: "day", day };
  if (name === "semaine") return { view: "week", monday: f.mondayOf(day) };
  if (name === "reglages") return { view: "settings" };
  if (name === "changements") return { view: "changes" };
  if (name === "groupe") return { view: "group" };
  return { view: "now" };
}

async function weekData(monday) {
  if (!state.weeks.has(monday)) state.weeks.set(monday, await api.getCourses(monday, f.addDays(monday, 6)));
  return state.weeks.get(monday);
}

async function dayData(day) {
  const week = await weekData(f.mondayOf(day));
  return { ...week, courses: week.courses.filter((course) => f.dayOfCourse(course) === day) };
}

// Jour précédent ou suivant, en sautant le samedi et le dimanche quand ils sont vides.
async function stepDay(day, direction) {
  let target = f.addDays(day, direction);
  while (f.weekday(target) >= 5 && (await dayData(target)).courses.length === 0) {
    target = f.addDays(target, direction);
  }
  return target;
}

function toggle(uid) {
  if (state.expanded.has(uid)) state.expanded.delete(uid);
  else state.expanded.add(uid);
  render();
}

async function buildView(route) {
  const cards = { expanded: state.expanded, onToggle: toggle };
  switch (route.view) {
    case "now":
      if (!state.next || Date.now() - state.nextLoadedAt > 60_000) {
        state.next = await api.getNext();
        state.nextLoadedAt = Date.now();
      }
      return NextScreen(state.next);
    case "day":
      return DayView({
        day: route.day, ...(await dayData(route.day)), ...cards,
        onPrev: async () => { location.hash = `#/jour/${await stepDay(route.day, -1)}`; },
        onNext: async () => { location.hash = `#/jour/${await stepDay(route.day, 1)}`; },
      });
    case "week":
      return WeekView({
        monday: route.monday, ...(await weekData(route.monday)), ...cards,
        onPrev: () => { location.hash = `#/semaine/${f.addDays(route.monday, -7)}`; },
        onNext: () => { location.hash = `#/semaine/${f.addDays(route.monday, 7)}`; },
        mode: state.weekMode,
        onPick: (day, uid) => {
          if (WIDE.matches) return toggle(uid);  // grand écran : pas de vue compacte
          state.expanded.add(uid);
          state.weekFocus = day;
          setWeekMode("two");
        },
      });
    case "changes":
      state.changes ??= await api.getChanges();
      return ChangesView({ items: state.changes.changes, days: state.changes.days });
    case "settings":
      return SettingsView({ group: state.group, changes: state.changes, recent: hasRecentChange() });
    case "group":
      state.groups ??= (await api.getGroups()).groups;
      return GroupPicker({ groups: state.groups, current: state.group, onPick: chooseGroup });
  }
}

let renderCount = 0;
async function render() {
  const id = ++renderCount;  // seul le dernier rendu lancé s'affiche
  const route = parseRoute();
  for (const tab of document.querySelectorAll("[data-tab]")) {
    // Les changements et le groupe s'ouvrent depuis les réglages : la roue crantée reste allumée.
    const active = tab.dataset.tab === (["changes", "group"].includes(route.view) ? "settings" : route.view);
    tab.classList.toggle("active", active);
    if (active) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  $status.replaceChildren(StatusBar(state.status, state.group));
  // Bouton de l'en-tête « dézoomer / glisser » : seulement sur la semaine (masqué en CSS sur grand écran).
  $weekToggle.hidden = route.view !== "week";
  $weekToggle.dataset.mode = state.weekMode;
  $weekToggle.setAttribute("aria-label", state.weekMode === "all" ? "Afficher deux jours" : "Afficher toute la semaine");
  // « Chargement… » seulement si la réponse tarde : pas de clignotement sinon.
  const slow = setTimeout(() => { if (id === renderCount) $view.replaceChildren(Loading()); }, 200);
  try {
    const content = await buildView(route);
    if (id === renderCount) {
      $view.replaceChildren(content);
      if (route.view === "week") positionWeek(route.monday);
    }
  } catch (error) {
    // 404 : le groupe retenu a été retiré de la configuration du serveur. On repropose le choix.
    if (error.status === 404 && state.group) return forgetGroup();
    if (id === renderCount && error.message !== "auth") $view.replaceChildren(ErrorView(error, refresh));
  } finally {
    clearTimeout(slow);
  }
}

// Un changement important détecté depuis moins de 48 h : point sur la roue crantée
// et sur la ligne « Changements récents » des réglages.
function hasRecentChange() {
  return (state.changes?.changes ?? []).some((item) =>
    Date.now() - new Date(item.detected_at) < 48 * 3600 * 1000 &&
    (item.type !== "modified" || item.kinds.some((kind) => f.BADGE_KINDS.includes(kind))));
}
function updateChangesDot() {
  document.querySelector(".settings-link .dot").hidden = !hasRecentChange();
}

async function refresh() {
  state.refreshedAt = Date.now();
  if (!state.group) return render();
  try {
    const status = await api.getStatus();
    // Nouveau snapshot côté serveur : les données en mémoire sont périmées.
    if (status.last_success_at !== state.status?.last_success_at) {
      state.weeks.clear();
      state.next = null;
    }
    state.status = status;
    state.changes = await api.getChanges();
    updateChangesDot();
  } catch (error) {
    if (error.message === "auth") return;
  }
  render();
}

window.addEventListener("hashchange", render);
$weekToggle.addEventListener("click", () => setWeekMode(state.weekMode === "all" ? "two" : "all"));

// L'app reste en mémoire sur l'iPhone : on rafraîchit quand elle revient au premier plan.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible") refresh();
});

// Chaque minute : « dans 12 min », « il y a 3 h » restent justes.
setInterval(() => {
  if (document.visibilityState !== "visible") return;
  if (Date.now() - state.refreshedAt > REFRESH_EVERY) refresh();
  else if (parseRoute().view === "now") render();
  else $status.replaceChildren(StatusBar(state.status, state.group));
}, 60_000);

// Balayer vers la gauche ou la droite : jour ou semaine suivant / précédent.
// Sauf dans une semaine qui défile horizontalement (« 2 jours ») : là, le geste fait
// défiler les jours, et on change de semaine avec les boutons ‹ ›.
let touchStart = null;
$view.addEventListener("touchstart", (event) => {
  const scroller = event.target.closest(".week-days");
  if (scroller && scroller.scrollWidth > scroller.clientWidth) { touchStart = null; return; }
  touchStart = { x: event.touches[0].clientX, y: event.touches[0].clientY };
}, { passive: true });
$view.addEventListener("touchend", (event) => {
  if (!touchStart) return;
  const dx = event.changedTouches[0].clientX - touchStart.x;
  const dy = event.changedTouches[0].clientY - touchStart.y;
  touchStart = null;
  if (Math.abs(dx) < 60 || Math.abs(dy) > Math.abs(dx) / 2) return;  // trop court, ou plutôt vertical
  $view.querySelector(dx < 0 ? "[data-nav=next]" : "[data-nav=prev]")?.click();
});

// Au démarrage : le groupe retenu existe-t-il encore sur le serveur ? (il a pu être retiré de la config)
async function start() {
  try {
    state.groups = (await api.getGroups()).groups;
    if (state.group && !state.groups.includes(state.group)) state.group = null;
  } catch (error) {
    if (error.message === "auth") return;
  }
  api.setGroup(state.group);
  refresh();
}

start();
