import { naturalCompare } from './sort.js';

export const CATEGORY_ORDER = ['cours', 'td', 'tp', 'projet', 'corrige', 'examen', 'autre'];
export const CATEGORY_LABELS = {
  cours: 'Cours',
  td: 'TD',
  tp: 'TP',
  projet: 'Projets',
  corrige: 'Corrigés',
  examen: 'Examens',
  autre: 'Autres',
};

const stem = (name) => (name || '').replace(/\.[A-Za-z0-9]{1,8}$/, '');

/** Tri naturel sur le nom sans extension (TP2.pdf avant TP2_correction.pdf avant TP10.pdf). */
export function sortFiles(files) {
  return [...files].sort(
    (a, b) => naturalCompare(stem(a.filename), stem(b.filename)) || naturalCompare(a.filename, b.filename),
  );
}

/**
 * Regroupe les fichiers par section (ordre Moodle) ou par type deviné.
 * @returns {{key: string, label: string, sectionNum?: number|null, files: object[]}[]}
 */
export function groupFiles(files, mode = 'section') {
  const groups = new Map();
  for (const f of files) {
    let key, label, order;
    if (mode === 'type') {
      const cat = CATEGORY_LABELS[f.category] ? f.category : 'autre';
      key = `t:${cat}`;
      label = CATEGORY_LABELS[cat];
      order = CATEGORY_ORDER.indexOf(cat);
    } else {
      const num = f.section_num ?? null;
      key = `s:${num}`;
      label = f.section_name || (num === null ? 'Sans section' : `Section ${num}`);
      order = num === null ? Number.MAX_SAFE_INTEGER : num;
    }
    if (!groups.has(key)) groups.set(key, { key, label, order, sectionNum: mode === 'section' ? f.section_num ?? null : undefined, files: [] });
    groups.get(key).files.push(f);
  }
  return [...groups.values()]
    .sort((a, b) => a.order - b.order || naturalCompare(a.label, b.label))
    .map(({ order, ...g }) => ({ ...g, files: sortFiles(g.files) }));
}

const ICONS = {
  pdf: '📕', doc: '📘', docx: '📘', odt: '📘', ppt: '📙', pptx: '📙', odp: '📙',
  xls: '📗', xlsx: '📗', ods: '📗', csv: '📗', zip: '🗜️', rar: '🗜️', '7z': '🗜️',
  png: '🖼️', jpg: '🖼️', jpeg: '🖼️', gif: '🖼️', webp: '🖼️', svg: '🖼️',
  mp4: '🎬', mkv: '🎬', mov: '🎬', mp3: '🎧', wav: '🎧',
  py: '💻', c: '💻', cpp: '💻', java: '💻', js: '💻', html: '💻', ipynb: '💻', sql: '💻',
  txt: '📄', md: '📄',
};

export function fileIcon(ext) {
  return ICONS[(ext || '').toLowerCase()] || '📄';
}

export const AI_LEVELS = {
  0: { label: 'aucune', cls: '' },
  1: { label: 'Règle IA', cls: 'ai-info' },
  2: { label: 'Alerte IA', cls: 'ai-medium' },
  3: { label: 'Piège IA', cls: 'ai-high' },
};
