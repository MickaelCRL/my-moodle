<script>
  import { onMount } from 'svelte';
  import { get, patch, post } from './lib/api.js';
  import { ago } from './lib/format.js';
  import Deadlines from './components/Deadlines.svelte';
  import CourseList from './components/CourseList.svelte';
  import CourseDetail from './components/CourseDetail.svelte';
  import Settings from './components/Settings.svelte';
  import Notifications from './components/Notifications.svelte';

  let status = $state(null);
  let courses = $state({ groups: [], ignored: [], agenda: false });
  let deadlines = $state([]);
  let route = $state(parseHash());
  let version = $state(0);
  let toast = $state('');
  let loadError = $state('');
  let wasSyncing = false;
  let pollTimer;
  let toastTimer;

  function parseHash() {
    const h = location.hash.replace(/^#\/?/, '');
    const m = h.match(/^cours\/(\d+)/);
    if (m) return { view: 'courses', courseId: +m[1] };
    if (h === 'reglages') return { view: 'settings', courseId: null };
    if (h === 'notifications') return { view: 'notifications', courseId: null };
    return { view: 'courses', courseId: null };
  }

  function go(hash) {
    location.hash = hash;
  }

  function showToast(msg) {
    if (!msg) return;
    toast = msg;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => (toast = ''), 5000);
  }

  async function loadStatus() {
    clearTimeout(pollTimer);
    try {
      status = await get('/api/status');
      loadError = '';
      if (wasSyncing && !status.syncing) {
        await refreshAll();
        showToast(status.last_result?.message);
      }
      wasSyncing = status.syncing;
    } catch (e) {
      loadError = e.message;
    }
    pollTimer = setTimeout(loadStatus, status?.syncing ? 2000 : 30000);
  }

  async function refreshAll() {
    try {
      [courses, deadlines] = await Promise.all([get('/api/courses'), get('/api/deadlines')]);
      version += 1;
    } catch (e) {
      loadError = e.message;
    }
  }

  async function sync() {
    try {
      const r = await post('/api/sync');
      if (!r.started) showToast(r.message);
      wasSyncing = true;
      status = { ...status, syncing: true, phase: 'démarrage' };
      setTimeout(loadStatus, 800);
    } catch (e) {
      showToast(e.message);
    }
  }

  async function toggleDone(ev) {
    const done = !ev.done;
    deadlines = deadlines.map((d) => (d.id === ev.id ? { ...d, done } : d));
    try {
      await patch(`/api/deadlines/${ev.id}`, { done });
    } catch (e) {
      showToast(e.message);
      deadlines = deadlines.map((d) => (d.id === ev.id ? { ...d, done: !done } : d));
    }
  }

  onMount(() => {
    const onHash = () => (route = parseHash());
    window.addEventListener('hashchange', onHash);
    loadStatus();
    refreshAll();
    const onFocus = () => loadStatus();
    window.addEventListener('focus', onFocus);
    return () => {
      window.removeEventListener('hashchange', onHash);
      window.removeEventListener('focus', onFocus);
      clearTimeout(pollTimer);
    };
  });

  let tokenProblem = $derived(status && (!status.connected || status.token_status === 'expired'));
</script>

<header class="topbar">
  <button class="ghost title" onclick={() => go('/')} aria-label="Accueil">
    <span class="logo" aria-hidden="true">M</span>
    <span class="name">Mon Moodle</span>
  </button>
  <div class="grow sync-info small muted ellipsis">
    {#if status?.syncing}
      <span class="spin" aria-hidden="true">⟳</span> {status.phase || 'Synchro…'}
    {:else if status?.last_sync}
      Synchro {ago(status.last_sync)}
    {/if}
  </div>
  <button class="primary" onclick={sync} disabled={status?.syncing || tokenProblem} aria-label="Synchroniser">
    <span class:spin={status?.syncing} aria-hidden="true">⟳</span><span class="hide-xs">Synchroniser</span>
  </button>
  <button class="icon ghost bell" onclick={() => go('/notifications')} aria-label="Notifications">
    🔔{#if status?.unread_notifications}<span class="count">{status.unread_notifications}</span>{/if}
  </button>
  <button class="icon ghost" onclick={() => go('/reglages')} aria-label="Réglages">⚙️</button>
</header>

<main>
  {#if loadError}
    <p class="error">{loadError}</p>
  {/if}
  {#if tokenProblem && route.view !== 'settings'}
    <a class="token-banner" href="#/reglages">
      {#if status.token_status === 'expired'}
        ⚠️ Token Moodle expiré : les synchros sont en pause. <strong>Recoller un token</strong>
      {:else}
        👋 Pas encore connecté à Moodle. <strong>Obtenir un token</strong>
      {/if}
    </a>
  {/if}

  {#if route.view === 'settings'}
    <Settings {status} courses={[...courses.groups.flatMap((g) => g.courses), ...courses.ignored]}
      onChanged={async () => { await loadStatus(); await refreshAll(); }} onToast={showToast} />
  {:else if route.view === 'notifications'}
    <Notifications onRead={loadStatus} />
  {:else}
    <div class="top-deadlines" class:in-detail={route.courseId}>
      <Deadlines items={deadlines} onToggle={toggleDone} />
    </div>
    <div class="layout" class:has-detail={route.courseId}>
      <aside class="col-courses">
        <CourseList data={courses} selectedId={route.courseId} onSelect={(id) => go(`/cours/${id}`)} />
      </aside>
      <section class="col-detail">
        {#if route.courseId}
          {#key route.courseId}
            <CourseDetail id={route.courseId} {version} onBack={() => go('/')} onChanged={refreshAll}
              onToast={showToast} {deadlines} onToggleDone={toggleDone} soffice={status?.soffice} />
          {/key}
        {:else}
          <p class="empty card">Choisis un cours dans la liste.</p>
        {/if}
      </section>
    </div>
  {/if}
</main>

{#if toast}
  <div class="toast" role="status">{toast}</div>
{/if}

<style>
  .topbar {
    position: sticky;
    top: 0;
    z-index: 20;
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 6px 10px;
    padding-top: max(6px, env(safe-area-inset-top));
    background: rgba(255, 255, 255, 0.96);
    border-bottom: 1px solid var(--line);
    backdrop-filter: blur(6px);
  }
  .title { font-weight: 750; font-size: 1.05rem; padding: 0 6px; }
  .logo {
    width: 30px; height: 30px; border-radius: 8px; background: var(--accent); color: #fff;
    display: inline-grid; place-items: center; font-weight: 800;
  }
  .bell { position: relative; }
  .count {
    position: absolute; top: 4px; right: 2px; min-width: 18px; height: 18px; padding: 0 4px;
    border-radius: 9px; background: var(--danger); color: #fff; font-size: 0.7rem; font-weight: 700;
    display: grid; place-items: center;
  }
  main { max-width: 1280px; margin: 0 auto; padding: 10px; padding-bottom: 80px; }
  .token-banner {
    display: block; margin-bottom: 10px; padding: 12px 14px; border-radius: var(--radius);
    background: var(--warn-soft); color: #6b4300; text-decoration: none; min-height: var(--tap);
  }
  .layout { margin-top: 10px; }
  /* Sur téléphone, dans un cours, ses propres échéances suffisent */
  @media (max-width: 899px) { .top-deadlines.in-detail { display: none; } }
  .layout.has-detail .col-courses { display: none; }
  .layout:not(.has-detail) .col-detail { display: none; }
  .toast {
    position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); z-index: 50;
    background: #1c2230; color: #fff; padding: 12px 16px; border-radius: 12px; max-width: min(92vw, 520px);
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.2);
  }
  @media (max-width: 480px) {
    .hide-xs, .name { display: none; }
    .sync-info { font-size: 0.75rem; }
  }
  @media (min-width: 900px) {
    .layout { display: grid; grid-template-columns: 340px 1fr; gap: 14px; align-items: start; }
    .layout .col-courses, .layout .col-detail { display: block !important; }
    .col-courses { position: sticky; top: 66px; max-height: calc(100vh - 80px); overflow: auto; }
  }
</style>
