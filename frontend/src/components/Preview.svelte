<script>
  import { onMount } from 'svelte';
  import { get } from '../lib/api.js';
  import { formatSize } from '../lib/format.js';

  let { file, soffice = false, onClose } = $props();

  let info = $state(null);
  let error = $state('');
  let text = $state('');
  let pages = $state(0);
  let loading = $state(true);
  let pdfBox = $state();
  let cleanup = null;

  onMount(() => {
    const prevOverflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    (async () => {
      try {
        info = await get(`/api/files/${file.id}/preview`);
        if (info.kind === 'pdf') {
          const { renderPdf } = await import('../lib/pdfview.js');
          await Promise.resolve();
          cleanup = await renderPdf(info.url, pdfBox, { onProgress: (n) => (pages = n) });
        } else if (info.kind === 'text') {
          const res = await fetch(info.url);
          const raw = await res.text();
          text = raw.length > 500000 ? raw.slice(0, 500000) + '\n…(tronqué)' : raw;
        } else if (info.kind === 'extracted') {
          text = info.text;
        }
      } catch (e) {
        error = e.message || 'Aperçu impossible.';
      } finally {
        loading = false;
      }
    })();
    return () => {
      document.body.style.overflow = prevOverflow;
      cleanup?.();
    };
  });
</script>

<svelte:window onkeydown={(e) => e.key === 'Escape' && onClose()} />

<div class="overlay" role="dialog" aria-modal="true" aria-label="Aperçu de {file.filename}">
  <div class="bar">
    <strong class="grow ellipsis">{file.filename}</strong>
    <span class="small muted hide-xs">{formatSize(file.filesize)}{#if pages} · {pages} p.{/if}</span>
    <a class="btn icon" href="/api/files/{file.id}/content?download=1" download={file.filename} aria-label="Télécharger">⬇</a>
    <button class="icon" onclick={onClose} aria-label="Fermer">✕</button>
  </div>
  <div class="body">
    {#if loading && info?.converted}
      <p class="empty">Conversion LibreOffice en cours…</p>
    {:else if loading}
      <p class="empty">Chargement…</p>
    {/if}
    {#if error}
      <p class="error">{error}</p>
    {/if}
    {#if info?.message}
      <p class="notice small">{info.message}</p>
    {/if}
    {#if info?.kind === 'image'}
      <img src={info.url} alt={file.filename} />
    {:else if info?.kind === 'text' || info?.kind === 'extracted'}
      <pre>{text}</pre>
    {:else if info?.kind === 'none' && !info.message}
      <p class="empty">Pas d'aperçu pour ce format.</p>
    {/if}
    <div class="pdf" bind:this={pdfBox} class:hidden={info?.kind !== 'pdf'}></div>
  </div>
</div>

<style>
  .overlay { position: fixed; inset: 0; z-index: 100; background: #eceef2; display: flex; flex-direction: column; }
  .bar {
    display: flex; align-items: center; gap: 8px; padding: 6px 10px; background: #fff; border-bottom: 1px solid var(--line);
    padding-top: max(6px, env(safe-area-inset-top));
  }
  .body { flex: 1; overflow: auto; padding: 10px; }
  .pdf { max-width: 1100px; margin: 0 auto; height: 100%; overflow: auto; }
  .pdf.hidden { display: none; }
  .pdf :global(.pdf-page) { background: #fff; margin: 0 auto 10px; box-shadow: 0 1px 4px rgba(0, 0, 0, 0.15); width: 100%; }
  img { display: block; max-width: 100%; margin: 0 auto; background: #fff; }
  pre {
    background: #fff; border: 1px solid var(--line); border-radius: 10px; padding: 14px; max-width: 1000px; margin: 0 auto;
    white-space: pre-wrap; word-break: break-word; font-size: 0.9rem;
  }
  @media (max-width: 480px) { .hide-xs { display: none; } }
</style>
