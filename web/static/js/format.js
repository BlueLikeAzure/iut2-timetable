// Fonctions pures de mise en forme : ni DOM, ni réseau.
// Elles se reprennent telles quelles dans une version React.

// Les dates de l'API sont en UTC : on les affiche toujours en heure de Paris,
// quel que soit le fuseau de l'appareil, sans jamais coder de décalage en dur.
const TZ = "Europe/Paris";
const timeFormat = new Intl.DateTimeFormat("fr-FR", { timeZone: TZ, hour: "2-digit", minute: "2-digit" });
// « en-CA » écrit les dates en AAAA-MM-JJ : pratique pour obtenir le jour à Paris.
const dayKeyFormat = new Intl.DateTimeFormat("en-CA", { timeZone: TZ, year: "numeric", month: "2-digit", day: "2-digit" });
const longDayFormat = new Intl.DateTimeFormat("fr-FR", { timeZone: TZ, weekday: "long", day: "numeric", month: "long" });
const shortDayFormat = new Intl.DateTimeFormat("fr-FR", { timeZone: TZ, weekday: "short", day: "2-digit", month: "2-digit" });

const weekdayFormat = new Intl.DateTimeFormat("fr-FR", { timeZone: TZ, weekday: "long", day: "numeric" });

export const time = (iso) => timeFormat.format(new Date(iso));            // « 08:00 »
export const MINUTES_PER_HOUR = 60;
// Minutes since midnight in Paris: 08:30 is 510.
export function minutesOfDay(date) {
  const [hours, minutes] = time(date).split(":").map(Number);
  return hours * MINUTES_PER_HOUR + minutes;
}
export const dayKeyOf = (date) => dayKeyFormat.format(date);              // « 2026-11-19 »
export const dayOfCourse = (course) => dayKeyOf(new Date(course.start));
export const today = () => dayKeyOf(new Date());
export const shortDay = (iso) => shortDayFormat.format(new Date(iso));    // « jeu. 19/11 »

// Les jours circulent sous forme de chaînes « AAAA-MM-JJ ». Pour calculer,
// on passe par midi UTC, qui tombe le même jour à Paris en hiver comme en été.
function noonUtc(key) {
  const [y, m, d] = key.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d, 12));
}
export function addDays(key, n) {
  const date = noonUtc(key);
  date.setUTCDate(date.getUTCDate() + n);
  return date.toISOString().slice(0, 10);
}
export const weekday = (key) => (noonUtc(key).getUTCDay() + 6) % 7;      // 0 = lundi, 6 = dimanche
export const mondayOf = (key) => addDays(key, -weekday(key));
export const dayTitle = (key) => longDayFormat.format(noonUtc(key));     // « jeudi 19 novembre »
export const weekdayTitle = (key) => weekdayFormat.format(noonUtc(key)); // « jeudi 19 »

// Coupe à un espace pour ne pas couper un mot : « Tutorat Info - Maths » -> « Tutorat… »
export function truncate(text, max = 10) {
  if (text.length <= max) return text;
  const cut = text.lastIndexOf(" ", max);
  return text.slice(0, cut > 0 ? cut : max).replace(/[\s\-–:,(]+$/, "") + "…";
}

// Ligne du haut d'une carte : « TD R1.01 ». Pour une SAÉ, le type « SAE » et le
// code « SAE1.04 » répéteraient le nom court « SAE » : il n'est affiché qu'une fois.
export function headline(course) {
  const parts = [];
  if (course.type && course.type !== course.short_name) parts.push(course.type);
  if (course.code && !(course.short_name && course.code.startsWith(course.short_name))) parts.push(course.code);
  return parts.join(" ");
}

// Une couleur par matière, partout : le numéro du code (R1.07 -> 7) choisit
// l'une des 12 teintes de style.css. Les ateliers sans code mais avec un
// intitulé « R1.04 … » prennent la couleur de leur matière.
const CODE_NUMBER = /^R\d+\.(\d+)/;
export function subjectClass(course) {
  if (course.type === "SAE") return "subj-sae";
  const match = CODE_NUMBER.exec(course.code ?? course.course_name[0] ?? "");
  return match ? `subj-${((Number(match[1]) - 1) % 12) + 1}` : "subj-none";
}

// Salle principale, nombre de salles en plus, ou « à venir »
export function roomInfo(course) {
  if (course.room_pending || course.rooms.length === 0) return { text: "à venir", extra: 0, pending: true };
  return { text: course.rooms[0], extra: course.rooms.length - 1, pending: false };
}
export const roomsText = (rooms) => (rooms && rooms.length ? rooms.join(", ") : "à venir");

export function ago(iso, now = new Date()) {
  const minutes = Math.round((now - new Date(iso)) / 60000);
  if (minutes < 1) return "à l'instant";
  if (minutes < 60) return `il y a ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 48) return `il y a ${hours} h`;
  return `il y a ${Math.floor(hours / 24)} jours`;
}

// « dans 25 min », « dans 2 h 05 », « demain », « lundi 23 novembre »
export function untilLabel(course, now = new Date()) {
  const day = dayOfCourse(course);
  const todayKey = dayKeyOf(now);
  if (day === todayKey) {
    const minutes = Math.max(0, Math.round((new Date(course.start) - now) / 60000));
    if (minutes < 60) return `dans ${minutes} min`;
    return `dans ${Math.floor(minutes / 60)} h ${String(minutes % 60).padStart(2, "0")}`;
  }
  if (day === addDays(todayKey, 1)) return "demain";
  return dayTitle(day);
}

export const KIND_LABELS = {
  added: "Nouveau cours",
  removed: "Cours supprimé",
  room_assigned: "Salle attribuée",
  room_changed: "Salle modifiée",
  room_removed: "Salle retirée",
  time_changed: "Horaire modifié",
  teacher_changed: "Enseignant modifié",
  course_changed: "Intitulé modifié",
};
// Changements signalés par une pastille sur les cartes. Enseignant et intitulé
// n'apparaissent que dans la liste détaillée des changements.
export const BADGE_KINDS = ["added", "room_assigned", "room_changed", "room_removed", "time_changed"];
export const MASS_LABELS = {
  added: "Nouvelle période publiée",
  removed: "Période retirée d'ADE",
  replaced: "Emploi du temps reconstruit",
};
