// Formats d'affichage (français, heure de Paris).
const TZ = 'Europe/Paris';
const NEW_MS = 12 * 3600 * 1000;

export function formatSize(bytes) {
  if (!bytes) return '0 o';
  const units = ['o', 'Ko', 'Mo', 'Go'];
  let size = bytes;
  let i = 0;
  while (size >= 1024 && i < units.length - 1) {
    size /= 1024;
    i += 1;
  }
  return i === 0 ? `${size} o` : `${size.toFixed(1).replace('.', ',')} ${units[i]}`;
}

function dayKey(date) {
  return new Intl.DateTimeFormat('fr-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(date);
}

function time(date) {
  return new Intl.DateTimeFormat('fr-FR', { timeZone: TZ, hour: '2-digit', minute: '2-digit' }).format(date);
}

function dayDiff(a, b) {
  return Math.round((Date.parse(dayKey(b)) - Date.parse(dayKey(a))) / 86400000);
}

/** « aujourd'hui 14:00 », « demain 08:30 », « lun. 8 déc. 23:59 » */
export function formatDue(tsSeconds, nowMs = Date.now()) {
  const due = new Date(tsSeconds * 1000);
  const now = new Date(nowMs);
  const diff = dayDiff(now, due);
  if (diff === 0) return `aujourd'hui ${time(due)}`;
  if (diff === 1) return `demain ${time(due)}`;
  const opts = { timeZone: TZ, weekday: 'short', day: 'numeric', month: 'short' };
  if (due.getFullYear() !== now.getFullYear()) opts.year = 'numeric';
  return `${new Intl.DateTimeFormat('fr-FR', opts).format(due)} ${time(due)}`;
}

/** Urgence : 'late' | 'urgent' (< 24 h) | 'soon' (< 3 j) | 'later' */
export function urgency(tsSeconds, nowMs = Date.now()) {
  const delta = tsSeconds * 1000 - nowMs;
  if (delta < 0) return 'late';
  if (delta < 24 * 3600 * 1000) return 'urgent';
  if (delta < 3 * 24 * 3600 * 1000) return 'soon';
  return 'later';
}

/** « dans 3 h », « dans 2 j » */
export function timeLeft(tsSeconds, nowMs = Date.now()) {
  const delta = tsSeconds * 1000 - nowMs;
  if (delta < 0) return 'en retard';
  const h = Math.floor(delta / 3600000);
  if (h < 1) return `dans ${Math.max(1, Math.round(delta / 60000))} min`;
  if (h < 48) return `dans ${h} h`;
  return `dans ${Math.floor(h / 24)} j`;
}

export function formatDate(tsSeconds) {
  if (!tsSeconds) return '';
  return new Intl.DateTimeFormat('fr-FR', { timeZone: TZ, day: 'numeric', month: 'short', year: 'numeric' }).format(
    new Date(tsSeconds * 1000),
  );
}

/** « il y a 5 min », « il y a 3 h », « hier », date sinon */
export function ago(tsSeconds, nowMs = Date.now()) {
  if (!tsSeconds) return 'jamais';
  const delta = nowMs - tsSeconds * 1000;
  if (delta < 60000) return "à l'instant";
  if (delta < 3600000) return `il y a ${Math.floor(delta / 60000)} min`;
  if (delta < 86400000) return `il y a ${Math.floor(delta / 3600000)} h`;
  if (dayDiff(new Date(tsSeconds * 1000), new Date(nowMs)) === 1) return 'hier';
  return formatDate(tsSeconds);
}

/** Badge NEW : moins de 12 h. (Le serveur le calcule aussi ; utile pour les données en cache.) */
export function isNew(firstSeenSeconds, nowMs = Date.now()) {
  return !!firstSeenSeconds && nowMs - firstSeenSeconds * 1000 < NEW_MS;
}

/** Échéances : non faites d'abord (plus urgentes en tête), faites ensuite. */
export function sortDeadlines(events) {
  return [...events].sort((a, b) => (a.done === b.done ? a.timesort - b.timesort : a.done ? 1 : -1));
}

export function formatGrade(g) {
  if (g.graderaw === null || g.graderaw === undefined) return '—';
  const shown = g.gradeformatted || String(g.graderaw).replace('.', ',');
  if (g.grademax && !shown.includes('/')) {
    return `${shown} / ${String(+g.grademax).replace('.', ',')}`;
  }
  return shown;
}
