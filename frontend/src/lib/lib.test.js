import { describe, expect, it, vi } from 'vitest';
import { api, ApiError } from './api.js';
import { AI_LEVELS, fileIcon, groupFiles, sortFiles } from './files.js';
import { ago, formatDue, formatGrade, formatSize, isNew, sortDeadlines, timeLeft, urgency } from './format.js';
import { matchesCourse, naturalCompare, sortCourses } from './sort.js';

// 3 déc. 2026, 10:00 à Paris (UTC+1)
const NOW = Date.UTC(2026, 11, 3, 9, 0, 0);
const s = (ms) => Math.floor(ms / 1000);

describe('tri naturel', () => {
  it('met TP2 avant TP10, sans tenir compte de la casse ni des accents', () => {
    const names = ['TP10.pdf', 'tp2.pdf', 'TP1.pdf', 'Écrit.pdf', 'ecrit2.pdf'];
    expect([...names].sort(naturalCompare)).toEqual(['Écrit.pdf', 'ecrit2.pdf', 'TP1.pdf', 'tp2.pdf', 'TP10.pdf']);
  });

  it('trie les fichiers par nom', () => {
    const files = [{ filename: 'Cours 10' }, { filename: 'Cours 9' }];
    expect(sortFiles(files).map((f) => f.filename)).toEqual(['Cours 9', 'Cours 10']);
    const tp = ['TP10.pdf', 'TP2_correction.pdf', 'TP2.pdf', 'TP1.pdf'].map((filename) => ({ filename }));
    expect(sortFiles(tp).map((f) => f.filename)).toEqual(['TP1.pdf', 'TP2.pdf', 'TP2_correction.pdf', 'TP10.pdf']);
  });
});

describe('cours', () => {
  const courses = [
    { display_name: 'Réseaux', today: false },
    { display_name: 'algorithmique', today: false },
    { display_name: 'Physique', today: true },
    { display_name: 'Anglais', today: true },
  ];
  it('met les cours du jour en haut puis l’ordre alphabétique', () => {
    expect(sortCourses(courses).map((c) => c.display_name)).toEqual(['Anglais', 'Physique', 'algorithmique', 'Réseaux']);
  });
  it('sans agenda : ordre alphabétique', () => {
    const plain = courses.map((c) => ({ ...c, today: false }));
    expect(sortCourses(plain).map((c) => c.display_name)).toEqual(['algorithmique', 'Anglais', 'Physique', 'Réseaux']);
  });
  it('ne modifie pas le tableau d’origine', () => {
    const copy = [...courses];
    sortCourses(courses);
    expect(courses).toEqual(copy);
  });
  it('recherche par nom ou code, sans accents', () => {
    const c = { display_name: 'Réseaux', shortname: 'RES2000-2627', code: 'RES2000' };
    expect(matchesCourse(c, 'reseau')).toBe(true);
    expect(matchesCourse(c, 'res2000')).toBe(true);
    expect(matchesCourse(c, 'maths')).toBe(false);
    expect(matchesCourse(c, '  ')).toBe(true);
  });
});

describe('regroupement des fichiers', () => {
  const files = [
    { filename: 'TP10.pdf', category: 'tp', section_num: 2, section_name: 'TP' },
    { filename: 'TP2.pdf', category: 'tp', section_num: 2, section_name: 'TP' },
    { filename: 'Corrigé TD1.pdf', category: 'corrige', section_num: 1, section_name: 'TD' },
    { filename: 'Plan.pdf', category: 'autre', section_num: 0, section_name: 'Généralités' },
    { filename: 'Cours1.pdf', category: 'cours', section_num: 0, section_name: 'Généralités' },
    { filename: 'x.bin', category: 'inconnu', section_num: null, section_name: null },
  ];

  it('par section, dans l’ordre Moodle, tri naturel dedans', () => {
    const g = groupFiles(files, 'section');
    expect(g.map((x) => x.label)).toEqual(['Généralités', 'TD', 'TP', 'Sans section']);
    expect(g[2].files.map((f) => f.filename)).toEqual(['TP2.pdf', 'TP10.pdf']);
    expect(g[0].sectionNum).toBe(0);
  });

  it('par type, dans l’ordre cours, TD, TP, projets, corrigés, examens, autres', () => {
    const g = groupFiles(files, 'type');
    expect(g.map((x) => x.label)).toEqual(['Cours', 'TP', 'Corrigés', 'Autres']);
    expect(g[3].files.map((f) => f.filename)).toEqual(['Plan.pdf', 'x.bin']);
  });

  it('liste vide', () => {
    expect(groupFiles([], 'type')).toEqual([]);
  });

  it('icônes et niveaux IA', () => {
    expect(fileIcon('PDF')).toBe('📕');
    expect(fileIcon('inconnu')).toBe('📄');
    expect(AI_LEVELS[3].label).toBe('Piège IA');
  });
});

describe('formats', () => {
  it('tailles', () => {
    expect(formatSize(0)).toBe('0 o');
    expect(formatSize(512)).toBe('512 o');
    expect(formatSize(1536)).toBe('1,5 Ko');
    expect(formatSize(5 * 1024 * 1024)).toBe('5,0 Mo');
  });

  it('échéances en heure de Paris', () => {
    expect(formatDue(s(Date.UTC(2026, 11, 3, 13, 0)), NOW)).toBe("aujourd'hui 14:00");
    expect(formatDue(s(Date.UTC(2026, 11, 4, 22, 59)), NOW)).toBe('demain 23:59');
    // 23 h 30 UTC le 3 = 0 h 30 le 4 à Paris -> demain
    expect(formatDue(s(Date.UTC(2026, 11, 3, 23, 30)), NOW)).toBe('demain 00:30');
    expect(formatDue(s(Date.UTC(2026, 11, 8, 10, 0)), NOW)).toMatch(/^mar\. 8 déc\. 11:00$/);
  });

  it('urgence et temps restant', () => {
    expect(urgency(s(NOW - 1000), NOW)).toBe('late');
    expect(urgency(s(NOW + 3600e3), NOW)).toBe('urgent');
    expect(urgency(s(NOW + 48 * 3600e3), NOW)).toBe('soon');
    expect(urgency(s(NOW + 5 * 86400e3), NOW)).toBe('later');
    expect(timeLeft(s(NOW + 30 * 60e3), NOW)).toBe('dans 30 min');
    expect(timeLeft(s(NOW + 5 * 3600e3), NOW)).toBe('dans 5 h');
    expect(timeLeft(s(NOW + 3 * 86400e3), NOW)).toBe('dans 3 j');
    expect(timeLeft(s(NOW - 1), NOW)).toBe('en retard');
  });

  it('il y a…', () => {
    expect(ago(null, NOW)).toBe('jamais');
    expect(ago(s(NOW - 10e3), NOW)).toBe("à l'instant");
    expect(ago(s(NOW - 5 * 60e3), NOW)).toBe('il y a 5 min');
    expect(ago(s(NOW - 3 * 3600e3), NOW)).toBe('il y a 3 h');
    expect(ago(s(NOW - 30 * 3600e3), NOW)).toBe('hier');
  });

  it('badge NEW pendant 12 h', () => {
    expect(isNew(s(NOW - 11 * 3600e3), NOW)).toBe(true);
    expect(isNew(s(NOW - 13 * 3600e3), NOW)).toBe(false);
    expect(isNew(null, NOW)).toBe(false);
  });

  it('tri des échéances : à faire d’abord, du plus urgent au plus lointain', () => {
    const ev = [
      { id: 1, timesort: 30, done: false },
      { id: 2, timesort: 10, done: true },
      { id: 3, timesort: 20, done: false },
    ];
    expect(sortDeadlines(ev).map((e) => e.id)).toEqual([3, 1, 2]);
  });

  it('notes', () => {
    expect(formatGrade({ graderaw: null })).toBe('—');
    expect(formatGrade({ graderaw: 15.5, gradeformatted: '15,50', grademax: 20 })).toBe('15,50 / 20');
    expect(formatGrade({ graderaw: 12, gradeformatted: '12,00 / 20,00', grademax: 20 })).toBe('12,00 / 20,00');
    expect(formatGrade({ graderaw: 7.5 })).toBe('7,5');
  });
});

describe('api', () => {
  const ok = (data, status = 200) => ({ ok: status < 400, status, text: async () => JSON.stringify(data) });

  it('envoie l’en-tête X-App et le JSON', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(ok({ ok: true }));
    await api('/api/x', { method: 'POST', body: { a: 1 }, fetchImpl });
    const [, init] = fetchImpl.mock.calls[0];
    expect(init.headers['X-App']).toBe('my-moodle');
    expect(init.headers['Content-Type']).toBe('application/json');
    expect(init.body).toBe('{"a":1}');
  });

  it('remonte le message d’erreur du serveur', async () => {
    const fetchImpl = vi.fn().mockResolvedValue(ok({ detail: 'Token expiré' }, 409));
    await expect(api('/api/x', { fetchImpl })).rejects.toMatchObject({ message: 'Token expiré', status: 409 });
  });

  it('serveur injoignable', async () => {
    const fetchImpl = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    await expect(api('/api/x', { fetchImpl })).rejects.toBeInstanceOf(ApiError);
  });
});
