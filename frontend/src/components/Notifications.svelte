<script>
  import { onMount } from 'svelte';
  import { get, post } from '../lib/api.js';
  import { ago } from '../lib/format.js';

  let { onRead } = $props();
  let items = $state([]);
  let error = $state('');

  const ICONS = { files: '📄', missing: '🗑️', grade: '📝', announcement: '📢', token: '⚠️', ai: '🤖', course: '🎓' };

  onMount(async () => {
    try {
      items = await get('/api/notifications');
      if (items.some((n) => !n.read)) {
        await post('/api/notifications/read', {});
        onRead?.();
      }
    } catch (e) {
      error = e.message;
    }
  });
</script>

<div class="notifs stack">
  <a class="btn ghost" href="#/">← Retour</a>
  <h2>Notifications</h2>
  {#if error}<p class="error">{error}</p>{/if}
  {#if !items.length && !error}
    <p class="empty card">Aucune notification.</p>
  {/if}
  <ul class="card">
    {#each items as n (n.id)}
      <li class:unread={!n.read}>
        <span class="ico" aria-hidden="true">{ICONS[n.kind] || '🔔'}</span>
        <div class="grow">
          <div class="row">
            <strong class="grow">
              {#if n.course_id}<a href="#/cours/{n.course_id}">{n.title}</a>{:else if n.kind === 'token'}<a href="#/reglages">{n.title}</a>{:else}{n.title}{/if}
            </strong>
            <span class="small muted">{ago(n.created)}</span>
          </div>
          {#if n.body}<p class="body small">{n.body}</p>{/if}
        </div>
      </li>
    {/each}
  </ul>
</div>

<style>
  .notifs { max-width: 760px; margin: 0 auto; }
  ul { list-style: none; margin: 0; padding: 4px 14px; }
  ul:empty { display: none; }
  li { display: flex; gap: 10px; padding: 10px 0; border-top: 1px solid var(--line); }
  li:first-child { border-top: none; }
  li.unread strong::before { content: '● '; color: var(--accent); }
  .ico { font-size: 1.2rem; }
  .body { margin: 2px 0 0; white-space: pre-wrap; color: var(--muted); }
  a { text-decoration: none; color: inherit; }
</style>
