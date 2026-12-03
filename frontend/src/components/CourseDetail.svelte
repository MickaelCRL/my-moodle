<script>
  import { get, patch, post } from '../lib/api.js';
  import { AI_LEVELS, groupFiles } from '../lib/files.js';
  import { ago, formatDate, formatGrade } from '../lib/format.js';
  import Deadlines from './Deadlines.svelte';
  import FileRow from './FileRow.svelte';
  import Preview from './Preview.svelte';

  let { id, version = 0, onBack, onChanged, onToast, deadlines = [], onToggleDone, soffice = false } = $props();

  let data = $state(null);
  let error = $state('');
  let mode = $state(localStorage.getItem('group-mode') || 'section');
  let previewFile = $state(null);
  let busy = $state(new Set());

  async function load() {
    try {
      data = await get(`/api/courses/${id}`);
      error = '';
    } catch (e) {
      error = e.message;
    }
  }

  $effect(() => {
    version; // recharger après chaque synchro
    load();
  });

  function setMode(m) {
    mode = m;
    localStorage.setItem('group-mode', m);
  }

  let groups = $derived(data ? groupFiles(data.files, mode) : []);
  let courseDeadlines = $derived(deadlines.filter((d) => d.course_id === id));
  let gradedCount = $derived(data ? data.grades.filter((g) => g.graderaw !== null && g.itemtype !== 'course').length : 0);

  async function setCourse(body, msg) {
    try {
      await patch(`/api/courses/${id}`, body);
      onToast?.(msg);
      await load();
      onChanged?.();
    } catch (e) {
      onToast?.(e.message);
    }
  }

  async function ignoreSection(g) {
    try {
      await post('/api/rules', { kind: 'section', value: String(g.sectionNum), course_id: id, label: g.label });
      onToast?.(`Section « ${g.label} » ignorée`);
      await load();
      onChanged?.();
    } catch (e) {
      onToast?.(e.message);
    }
  }

  async function action(file, act) {
    if (act === 'preview') {
      previewFile = file;
      return;
    }
    if (act === 'moodle') {
      window.open(file.module_url, '_blank', 'noopener,noreferrer');
      return;
    }
    busy = new Set([...busy, file.id]);
    try {
      if (act === 'download') {
        await post(`/api/files/${file.id}/download`);
        const a = document.createElement('a');
        a.href = `/api/files/${file.id}/content?download=1`;
        a.download = file.filename;
        document.body.appendChild(a);
        a.click();
        a.remove();
      } else if (act === 'ignore' || act === 'unignore') {
        await post(`/api/files/${file.id}/ignore`, { ignored: act === 'ignore' });
        onToast?.(act === 'ignore' ? `« ${file.filename} » ignoré` : `« ${file.filename} » n'est plus ignoré`);
        onChanged?.();
      }
      await load();
    } catch (e) {
      onToast?.(e.message);
    } finally {
      busy = new Set([...busy].filter((x) => x !== file.id));
    }
  }
</script>

{#if error}
  <p class="error">{error}</p>
{:else if !data}
  <p class="empty">Chargement…</p>
{:else}
  {@const c = data.course}
  <div class="detail stack">
    <div class="head card">
      <div class="row">
        <button class="icon ghost back" onclick={onBack} aria-label="Retour à la liste">←</button>
        <div class="grow">
          <h2>{c.display_name} {#if c.is_new}<span class="badge new">NEW</span>{/if}</h2>
          <div class="small muted ellipsis" title={c.fullname}>{c.shortname}</div>
        </div>
        <a class="btn icon" href={c.url} target="_blank" rel="noopener noreferrer" aria-label="Ouvrir sur Moodle" title="Ouvrir sur Moodle">↗</a>
      </div>
      <div class="row wrap actions">
        <label class="check">
          <input type="checkbox" checked={c.auto_download}
            onchange={(e) => setCourse({ auto_download: e.currentTarget.checked },
              e.currentTarget.checked ? 'Téléchargement auto activé (prochaine synchro)' : 'Téléchargement auto désactivé')} />
          Téléchargement auto
        </label>
        {#if c.ignored_reason}
          <button onclick={() => setCourse({ ignored: false }, 'Cours réactivé')}>Réactiver ce cours</button>
          <span class="small muted">{c.ignored_reason}</span>
        {:else}
          <button class="danger" onclick={() => setCourse({ ignored: true }, 'Cours rangé dans « Cours ignorés »')}>
            Ne m'intéresse pas
          </button>
        {/if}
      </div>
    </div>

    {#if courseDeadlines.length}
      <Deadlines items={courseDeadlines} onToggle={onToggleDone} title="Échéances" storageKey="course-deadlines-open" compact />
    {/if}

    {#if data.ai.length}
      <details class="block ai" open={data.ai.some((a) => a.level >= 2)}>
        <summary>
          <span class="grow">Consignes IA</span>
          <span class="badge {AI_LEVELS[data.ai[0].level].cls}">{AI_LEVELS[data.ai[0].level].label}</span>
        </summary>
        <div class="content">
          {#each data.ai as a (a.file_id)}
            <div class="ai-file">
              <div class="row"><span class="badge {AI_LEVELS[a.level].cls}">{AI_LEVELS[a.level].label}</span>
                <strong class="grow ellipsis">{a.filename}</strong></div>
              <ul class="findings">
                {#each a.findings.slice(0, 4) as f}
                  <li><span class="small muted">{f.reason} · {f.where}</span><blockquote>{f.text}</blockquote></li>
                {/each}
                {#if a.findings.length > 4}<li class="small muted">+ {a.findings.length - 4} autre(s) passage(s)</li>{/if}
              </ul>
            </div>
          {/each}
          <p class="small muted">Détection locale par mots-clés. Le texte dans les images n'est pas lu (pas d'OCR).</p>
        </div>
      </details>
    {/if}

    {#if data.grades.length}
      <details class="block" open={gradedCount > 0}>
        <summary><span class="grow">Notes</span><span class="badge grey">{gradedCount}</span></summary>
        <div class="content">
          <ul class="grades">
            {#each data.grades as g (g.item_id)}
              <li class:total={g.itemtype === 'course'}>
                <div class="row">
                  <span class="grow">{g.itemname}</span>
                  <strong class:none={g.graderaw === null}>{formatGrade(g)}</strong>
                </div>
                {#if g.feedback}<p class="feedback small">💬 {g.feedback}</p>{/if}
              </li>
            {/each}
          </ul>
        </div>
      </details>
    {/if}

    {#if data.announcements.length}
      <details class="block" open={data.announcements.some((a) => a.is_new)}>
        <summary><span class="grow">Annonces</span><span class="badge grey">{data.announcements.length}</span></summary>
        <div class="content">
          {#each data.announcements as a (a.id)}
            <details class="ann">
              <summary>
                <span class="grow"><strong>{a.subject}</strong> {#if a.is_new}<span class="badge new">NEW</span>{/if}
                  <span class="small muted"> · {a.author || ''} · {ago(a.created)}</span></span>
              </summary>
              <p class="ann-text">{a.message}</p>
              <a class="small" href="https://moodle.myefrei.fr/mod/forum/discuss.php?d={a.id}" target="_blank"
                rel="noopener noreferrer">Voir sur Moodle ↗</a>
            </details>
          {/each}
        </div>
      </details>
    {/if}

    <section class="files card">
      <div class="row files-head">
        <h3 class="grow">Fichiers <span class="small muted">({data.files.length})</span></h3>
        <div class="seg" role="group" aria-label="Regrouper">
          <button class:on={mode === 'section'} onclick={() => setMode('section')}>Sections</button>
          <button class:on={mode === 'type'} onclick={() => setMode('type')}>Types</button>
        </div>
      </div>
      {#if !data.files.length}
        <p class="muted small">Aucun fichier.</p>
      {/if}
      {#each groups as g (g.key)}
        <div class="fgroup">
          <div class="row ghead">
            <h4 class="grow">{g.label} <span class="small muted">({g.files.length})</span></h4>
            {#if mode === 'section' && g.sectionNum !== null}
              <button class="ghost small" onclick={() => ignoreSection(g)} title="Ignorer cette section">Ignorer la section</button>
            {/if}
          </div>
          <ul>
            {#each g.files as f (f.id)}
              <FileRow file={f} busy={busy.has(f.id)} onAction={(act) => action(f, act)} />
            {/each}
          </ul>
        </div>
      {/each}
    </section>

    {#if data.ignored_files.length}
      <details class="block">
        <summary><span class="grow">Ignorés</span><span class="badge grey">{data.ignored_files.length}</span></summary>
        <div class="content">
          <ul>
            {#each data.ignored_files as f (f.id)}
              <FileRow file={f} busy={busy.has(f.id)} onAction={(act) => action(f, act)} />
            {/each}
          </ul>
          <p class="small muted">Jamais téléchargés ni notifiés. Règles modifiables dans Réglages.</p>
        </div>
      </details>
    {/if}

    {#if data.missing_files.length}
      <details class="block">
        <summary><span class="grow">Plus disponibles</span><span class="badge gone">{data.missing_files.length}</span></summary>
        <div class="content">
          <ul>
            {#each data.missing_files as f (f.id)}
              <FileRow file={f} busy={busy.has(f.id)} onAction={(act) => action(f, act)} />
            {/each}
          </ul>
          <p class="small muted">Retirés de Moodle. Gardés 7 jours, ou pour toujours s'ils ont été téléchargés.</p>
        </div>
      </details>
    {/if}
  </div>
{/if}

{#if previewFile}
  <Preview file={previewFile} {soffice} onClose={() => { previewFile = null; load(); }} />
{/if}

<style>
  .head h2 { font-size: 1.2rem; }
  .actions { margin-top: 6px; }
  @media (min-width: 900px) { .back { display: none; } }
  .ai-file + .ai-file { margin-top: 12px; }
  .findings { list-style: none; padding: 0; margin: 6px 0 0; }
  .findings li + li { margin-top: 6px; }
  blockquote { margin: 2px 0 0; padding: 6px 10px; border-left: 3px solid var(--warn); background: #fffaf0; font-size: 0.9rem; border-radius: 0 8px 8px 0; word-break: break-word; }
  .grades { list-style: none; padding: 0; margin: 0; }
  .grades li { padding: 8px 0; border-top: 1px solid var(--line); }
  .grades li:first-child { border-top: none; }
  .grades .total { font-weight: 650; }
  .none { color: var(--muted); font-weight: 400; }
  .feedback { margin: 4px 0 0; color: var(--muted); white-space: pre-wrap; }
  .ann { border-top: 1px solid var(--line); padding: 4px 0; }
  .ann > summary { min-height: var(--tap); display: flex; align-items: center; cursor: pointer; list-style: none; }
  .ann-text { white-space: pre-wrap; margin: 4px 0 8px; }
  .files-head { margin-bottom: 4px; }
  .seg { display: inline-flex; border: 1px solid var(--line); border-radius: 10px; overflow: hidden; }
  .seg button { border: none; border-radius: 0; font-size: 0.9rem; }
  .seg button.on { background: var(--accent); color: #fff; }
  .fgroup { margin-top: 10px; }
  .ghead h4 { margin: 0; font-size: 0.85rem; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
  .ghead button { min-height: 36px; font-size: 0.8rem; color: var(--muted); }
  ul { list-style: none; margin: 0; padding: 0; }
</style>
