// Appels à l'API JSON du serveur (voir docs/API.md).
// Le cookie de session part tout seul avec chaque requête vers le même site.
// Chaque route de données porte le groupe choisi sur cet appareil.

let group = null;
export const setGroup = (name) => { group = name; };

async function get(path) {
  const response = await fetch(path, { headers: { Accept: "application/json" } });
  if (response.status === 401) {
    // Session expirée, absente, ou code révoqué : retour à la page de connexion.
    location.href = "/login";
    throw new Error("auth");
  }
  if (!response.ok) throw Object.assign(new Error(`Erreur ${response.status}`), { status: response.status });
  return response.json();
}

const withGroup = (path) => `${path}${path.includes("?") ? "&" : "?"}group=${encodeURIComponent(group)}`;

export const getGroups = () => get("/api/groups");
export const getStatus = () => get(withGroup("/api/status"));
export const getNext = () => get(withGroup("/api/next"));
export const getCourses = (from, to) => get(withGroup(`/api/courses?from=${from}&to=${to}`));
export const getChanges = (days = 14) => get(withGroup(`/api/changes?days=${days}`));
