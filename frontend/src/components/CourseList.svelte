<script>
  import { AI_LEVELS } from '../lib/files.js';
  import { matchesCourse, sortCourses } from '../lib/sort.js';

  let { data, selectedId = null, onSelect } = $props();
  let query = $state('');

  let groups = $derived(
    data.groups
      .map((g) => ({ ...g, courses: sortCourses(g.courses.filter((c) => matchesCourse(c, query))) }))
      .filter((g) => g.courses.length),
  );
  let ignored = $derived(sortCourses(data.ignored.filter((c) => matchesCourse(c, query))));
  let total = $derived(data.groups.reduce((n, g) => n + g.courses.length, 0));
</script>

{#snippet item(c)}
  <li>
    <button class="course" class:selected={c.id === selectedId} onclick={() => onSelect(c.id)}>
      <span class="grow">
        <span class="cname">{c.display_name}</span>
        <span class="meta small muted ellipsis">{(c.code || c.shortname) + (c.files ? ` · ${c.files} fichier${c.files > 1 ? 's' : ''}` : '')}</span>
      </span>
      <span class="badges">
        {#if c.today}<span class="badge today">aujourd'hui</span>{/if}
        {#if c.is_new || c.new_files}<span class="badge new">NEW{#if c.new_files} {c.new_files}{/if}</span>{/if}
        {#if c.deadlines}<span class="badge warn" title="Échéances">⏰ {c.deadlines}</span>{/if}
        {#if c.ai_level >= 2}<span class="badge {AI_LEVELS[c.ai_level].cls}" title="Consigne IA">IA</span>{/if}
        {#if c.auto_download}<span class="badge grey" title="Téléchargement auto">⬇</span>{/if}
      </span>
    </button>
  </li>
{/snippet}

<div class="courses">
  {#if total > 8}
    <input type="search" placeholder="Rechercher un cours…" bind:value={query} aria-label="Rechercher un cours" />
  {/if}
  {#if !total && !data.ignored.length}
    <p class="empty card">Aucun cours pour l'instant. Connecte-toi puis lance une synchro.</p>
  {/if}
  {#each groups as g (g.key)}
    <h2 class="group">{g.label}</h2>
    <ul class="card list">
      {#each g.courses as c (c.id)}{@render item(c)}{/each}
    </ul>
  {/each}
  {#if ignored.length}
    <details class="block ignored">
      <summary><span class="grow">Cours ignorés</span><span class="badge grey">{ignored.length}</span></summary>
      <div class="content">
        <ul class="list">
          {#each ignored as c (c.id)}{@render item(c)}{/each}
        </ul>
      </div>
    </details>
  {/if}
</div>

<style>
  .courses input[type='search'] { margin-bottom: 8px; }
  .group { font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin: 14px 4px 6px; }
  .group:first-of-type { margin-top: 4px; }
  .list { list-style: none; margin: 0; padding: 4px; }
  .course {
    width: 100%; text-align: left; border: none; border-radius: 10px; padding: 8px 10px; min-height: 56px;
    background: transparent; justify-content: flex-start;
  }
  .course:hover { background: #f2f4f8; }
  .course.selected { background: var(--accent-soft); }
  .cname { display: block; font-weight: 600; }
  .meta { display: block; }
  .badges { display: flex; gap: 4px; flex-wrap: wrap; justify-content: flex-end; max-width: 45%; }
  .ignored { margin-top: 14px; }
  .ignored .cname { color: var(--muted); }
</style>
