<script>
  import { AI_LEVELS, fileIcon } from '../lib/files.js';
  import { formatDate, formatSize } from '../lib/format.js';

  let { file, busy = false, onAction } = $props();
  let menuOpen = $state(false);
  let showFindings = $state(false);
  let root;

  function act(a) {
    menuOpen = false;
    onAction(a);
  }

  function outside(e) {
    if (menuOpen && root && !root.contains(e.target)) menuOpen = false;
  }

  let det = $derived(file.detection);
  let canPreview = $derived(file.preview !== 'none' && !file.too_big && (!file.missing || file.downloaded));
</script>

<svelte:window onclick={outside} onkeydown={(e) => e.key === 'Escape' && (menuOpen = false)} />

<li class="file" class:missing={file.missing} class:ignored={file.ignored_reason} bind:this={root}>
  <button class="main ghost" onclick={() => (canPreview ? act('preview') : (menuOpen = !menuOpen))}
    title={canPreview ? 'Aperçu' : 'Actions'}>
    <span class="ico" aria-hidden="true">{fileIcon(file.ext)}</span>
    <span class="grow txt">
      <span class="fname">{file.filename}</span>
      <span class="meta small muted">
        {formatSize(file.filesize)} · {formatDate(file.timemodified)}
        {#if file.ignored_reason} · {file.ignored_reason}{/if}
      </span>
    </span>
  </button>
  <span class="badges">
    {#if file.is_new}<span class="badge new">NEW</span>{/if}
    {#if file.missing}<span class="badge gone">PLUS DISPO</span>{/if}
    {#if file.too_big}<span class="badge grey" title="Plus de 200 Mo : jamais téléchargé">&gt; 200 Mo</span>{/if}
    {#if file.outdated}<span class="badge warn" title="Le prof a remplacé le fichier">MAJ</span>{/if}
    {#if file.downloaded && !file.outdated}<span class="badge grey" title="Téléchargé">✓</span>{/if}
    {#if det && det.level > 0}
      <button class="badge {AI_LEVELS[det.level].cls} ai-btn" onclick={() => (showFindings = !showFindings)}
        aria-expanded={showFindings}>{AI_LEVELS[det.level].label}</button>
    {/if}
  </span>
  <div class="menu-wrap">
    <button class="icon ghost" onclick={() => (menuOpen = !menuOpen)} aria-label="Actions pour {file.filename}"
      aria-expanded={menuOpen} disabled={busy}>
      {#if busy}<span class="spin">⟳</span>{:else}⋯{/if}
    </button>
    {#if menuOpen}
      <div class="menu card" role="menu">
        {#if canPreview}<button role="menuitem" onclick={() => act('preview')}>👁 Aperçu</button>{/if}
        {#if !file.too_big && (!file.missing || file.downloaded)}
          <button role="menuitem" onclick={() => act('download')}>⬇ Télécharger</button>
        {/if}
        {#if file.module_url}<button role="menuitem" onclick={() => act('moodle')}>↗ Voir sur Moodle</button>{/if}
        {#if file.manually_ignored}
          <button role="menuitem" onclick={() => act('unignore')}>↺ Ne plus ignorer</button>
        {:else if !file.ignored_reason}
          <button role="menuitem" onclick={() => act('ignore')}>🚫 Ignorer</button>
        {/if}
      </div>
    {/if}
  </div>
  {#if showFindings && det}
    <div class="findings">
      {#each det.findings as f}
        <div><span class="small muted">{f.reason} · {f.where}</span><blockquote>{f.text}</blockquote></div>
      {/each}
    </div>
  {/if}
</li>

<style>
  .file { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; border-top: 1px solid var(--line); position: relative; }
  .file:first-child { border-top: none; }
  .main { flex: 1; min-width: 0; justify-content: flex-start; text-align: left; padding: 6px 4px; min-height: 52px; }
  .ico { font-size: 1.3rem; width: 28px; text-align: center; }
  .txt { display: block; min-width: 0; }
  .fname { display: block; overflow-wrap: anywhere; font-weight: 500; }
  .meta { display: block; }
  .missing .fname { text-decoration: line-through; color: var(--muted); }
  .ignored .fname { color: var(--muted); }
  .badges { display: flex; gap: 4px; flex-wrap: wrap; align-items: center; }
  .ai-btn { border: none; min-height: 28px; min-width: 0; padding: 2px 8px; cursor: pointer; }
  .menu-wrap { position: relative; }
  .menu { position: absolute; right: 0; top: 100%; z-index: 30; padding: 4px; min-width: 210px; box-shadow: 0 10px 30px rgba(0, 0, 0, 0.15); }
  .menu button { width: 100%; justify-content: flex-start; border: none; }
  .menu button:hover { background: #f2f4f8; }
  .findings { flex-basis: 100%; padding: 0 0 8px 36px; }
  .findings > div + div { margin-top: 6px; }
  blockquote { margin: 2px 0 0; padding: 6px 10px; border-left: 3px solid var(--warn); background: #fffaf0; font-size: 0.88rem; border-radius: 0 8px 8px 0; word-break: break-word; }
</style>
