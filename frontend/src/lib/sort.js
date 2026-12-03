// Tri naturel (TP2 avant TP10), insensible à la casse et aux accents.
const collator = new Intl.Collator('fr', { numeric: true, sensitivity: 'base' });

export function naturalCompare(a, b) {
  return collator.compare(a ?? '', b ?? '');
}

/** Cours du jour (agenda) en haut, puis ordre alphabétique. */
export function sortCourses(courses) {
  return [...courses].sort((a, b) => {
    if (!!a.today !== !!b.today) return a.today ? -1 : 1;
    return naturalCompare(a.display_name, b.display_name);
  });
}

/** Filtre de recherche simple sur le nom ou le code du cours. */
export function matchesCourse(course, query) {
  const q = fold(query.trim());
  if (!q) return true;
  return [course.display_name, course.shortname, course.code].some((t) => fold(t ?? '').includes(q));
}

export function fold(text) {
  return text.normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase();
}
