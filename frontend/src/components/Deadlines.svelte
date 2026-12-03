<script>
  import { untrack } from 'svelte';
  import { formatDue, sortDeadlines, timeLeft, urgency } from '../lib/format.js';

  let { items = [], onToggle, title = 'À rendre', storageKey = 'deadlines-open', compact = false } = $props();

  let open = $state(untrack(() => localStorage.getItem(storageKey) !== '0'));
  let sorted = $derived(sortDeadlines(items));
  let pending = $derived(items.filter((e) => !e.done).length);

  function toggle(e) {
    open = e.currentTarget.open;
    localStorage.setItem(storageKey, open ? '1' : '0');
  }
</script>

<details class="block deadlines" {open} ontoggle={toggle}>
  <summary>
    <span class="grow">{title}</span>
    {#if pending}<span class="badge warn">{pending}</span>{:else}<span class="badge grey">0</span>{/if}
  </summary>
  <div class="content">
    {#if !sorted.length}
      <p class="muted small">Rien à rendre pour l'instant.</p>
    {:else}
      <ul>
        {#each sorted as ev (ev.id)}
          <li class="ev {urgency(ev.timesort)}" class:done={ev.done}>
            <label class="check" title="Marquer comme fait">
              <input type="checkbox" checked={ev.done} onchange={() => onToggle(ev)} aria-label="Fait : {ev.name}" />
            </label>
            <div class="grow">
              <div class="name">
                {#if ev.url}<a href={ev.url} target="_blank" rel="noopener noreferrer">{ev.name}</a>{:else}{ev.name}{/if}
              </div>
              <div class="small muted">
                {#if !compact && ev.course_name}<span>{ev.course_name} · </span>{/if}
                <span class="due">{formatDue(ev.timesort)}</span>
                {#if !ev.done}<span class="left"> · {timeLeft(ev.timesort)}</span>{/if}
              </div>
            </div>
          </li>
        {/each}
      </ul>
    {/if}
  </div>
</details>

<style>
  ul { list-style: none; margin: 0; padding: 0; }
  .ev { display: flex; align-items: center; gap: 8px; padding: 6px 0; border-top: 1px solid var(--line); }
  .ev:first-child { border-top: none; }
  .ev.done .name { text-decoration: line-through; color: var(--muted); }
  .ev.done a { color: var(--muted); }
  .ev.urgent:not(.done) .left, .ev.late:not(.done) .left { color: var(--danger); font-weight: 650; }
  .ev.soon:not(.done) .left { color: var(--warn); font-weight: 600; }
  .name { font-weight: 550; }
  .name a { text-decoration: none; }
  .check { min-width: var(--tap); justify-content: center; }
</style>
