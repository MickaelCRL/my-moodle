<script>
  import { onMount } from 'svelte';
  import { del, get, post, put } from '../lib/api.js';
  import { ago } from '../lib/format.js';
  import { naturalCompare } from '../lib/sort.js';

  let { status, courses = [], onChanged, onToast } = $props();

  let pasted = $state('');
  let tokenError = $state('');
  let connecting = $state(false);
  let rules = $state([]);
  let ruleKind = $state('keyword');
  let ruleValue = $state('');
  let ruleCourse = $state('');
  let ruleError = $state('');
  let icsUrl = $state('');
  let showHelp = $state(false);

  const KIND_HELP = {
    keyword: 'Mot-clé dans le nom du fichier ou de l’activité (ex. « groupe B »)',
    extension: 'Extension de fichier (ex. zip, mp4)',
    prefix: 'Début du nom court des cours à ignorer entièrement (ex. SPORT)',
  };

  let sortedCourses = $derived([...courses].sort((a, b) => naturalCompare(a.display_name, b.display_name)));

  async function loadRules() {
    try {
      rules = await get('/api/rules');
    } catch (e) {
      ruleError = e.message;
    }
  }

  onMount(() => {
    icsUrl = status?.settings?.ics_url || '';
    loadRules();
  });

  async function connect() {
    tokenError = '';
    connecting = true;
    try {
      const r = await post('/api/token', { value: pasted });
      pasted = '';
      onToast?.(`Connecté en tant que ${r.fullname}. Première synchro lancée…`);
      await onChanged?.();
    } catch (e) {
      tokenError = e.message;
    } finally {
      connecting = false;
    }
  }

  async function disconnect() {
    if (!confirm('Oublier le token Moodle ? Les cours et fichiers déjà synchronisés sont gardés.')) return;
    await del('/api/token');
    onToast?.('Déconnecté. Le token a été supprimé.');
    await onChanged?.();
  }

  async function addRule() {
    ruleError = '';
    try {
      await post('/api/rules', { kind: ruleKind, value: ruleValue, course_id: ruleCourse ? +ruleCourse : null });
      ruleValue = '';
      await loadRules();
      onChanged?.();
    } catch (e) {
      ruleError = e.message;
    }
  }

  async function removeRule(r) {
    await del(`/api/rules/${r.id}`);
    await loadRules();
    onChanged?.();
  }

  async function saveSettings(body, msg) {
    try {
      await put('/api/settings', body);
      onToast?.(msg);
      onChanged?.();
    } catch (e) {
      onToast?.(e.message);
    }
  }

  function describe(r) {
    if (r.kind === 'course') return r.label || r.course_name || `Cours ${r.value}`;
    if (r.kind === 'section') return `${r.label || 'Section ' + r.value} (${r.course_name || 'cours'})`;
    if (r.kind === 'file') return `${r.label || r.value} (${r.course_name || 'cours'})`;
    if (r.kind === 'extension') return `.${r.value}`;
    return r.course_id ? `« ${r.value} » (${r.course_name})` : `« ${r.value} »`;
  }
</script>

<div class="settings stack">
  <a class="btn ghost" href="#/">← Retour</a>

  <section class="card stack">
    <h2>Connexion à Moodle</h2>
    {#if status?.connected}
      <p>
        {#if status.token_status === 'expired'}
          <span class="badge gone">Token expiré</span> Recolle un nouveau token ci-dessous pour reprendre les synchros.
        {:else}
          <span class="badge today">Connecté</span> {status.user?.fullname} <span class="small muted">(token {status.token_hint})</span>
        {/if}
      </p>
      <p class="small muted">
        Dernière synchro : {ago(status.last_sync)}.
        {#if status.next_sync}Prochaine : {new Date(status.next_sync * 1000).toLocaleTimeString('fr-FR', { hour: '2-digit', minute: '2-digit' })}.{/if}
        Synchro auto chaque heure de 8 h à 22 h.
      </p>
    {/if}

    {#if !status?.connected || status.token_status === 'expired' || showHelp}
      <ol class="steps">
        <li>Connecte-toi à <a href="https://moodle.myefrei.fr" target="_blank" rel="noopener noreferrer">moodle.myefrei.fr</a> dans ce navigateur.</li>
        <li>
          <a class="btn primary" href={status?.launch_url} target="_blank" rel="noopener noreferrer">Obtenir un token</a>
          <span class="small muted">Un nouvel onglet s'ouvre puis reste vide ou affiche une erreur : c'est normal (lien <code>moodlemobile://</code>).</span>
        </li>
        <li>Dans cet onglet : <kbd>F12</kbd> → onglet <strong>Réseau</strong> → coche <strong>« Conserver le journal »</strong> → <kbd>F5</kbd>.</li>
        <li>Clique la ligne <code>launch.php</code> → <strong>En-têtes de réponse</strong> → copie la valeur de <code>Location</code> (elle commence par <code>moodlemobile://token=</code>).</li>
        <li>Colle-la ici (le lien complet ou le token seul) :</li>
      </ol>
      <textarea bind:value={pasted} placeholder="moodlemobile://token=…" aria-label="Lien ou token Moodle" autocomplete="off" spellcheck="false"></textarea>
      {#if tokenError}<p class="error">{tokenError}</p>{/if}
      <button class="primary" onclick={connect} disabled={!pasted.trim() || connecting}>
        {connecting ? 'Vérification…' : 'Valider le token'}
      </button>
      <p class="small muted">Le token reste sur ce PC (fichier SQLite local) et n'est envoyé qu'à moodle.myefrei.fr.</p>
    {:else}
      <button class="ghost" onclick={() => (showHelp = true)}>Recoller un autre token…</button>
    {/if}
    {#if status?.connected}
      <button class="danger" onclick={disconnect}>Déconnecter</button>
    {/if}
  </section>

  <section class="card stack">
    <h2>Filtres « pas pour moi »</h2>
    <p class="small muted">Un fichier ignoré n'est jamais téléchargé ni notifié, mais reste visible dans « Ignorés ».
      Les cours et sections s'ignorent depuis la page du cours, un fichier depuis son menu ⋯.</p>
    <div class="rule-form stack">
      <div class="row wrap">
        <select bind:value={ruleKind} aria-label="Type de règle" class="kind">
          <option value="keyword">Mot-clé</option>
          <option value="extension">Extension</option>
          <option value="prefix">Préfixe de cours</option>
        </select>
        <input type="text" class="grow" bind:value={ruleValue} placeholder={KIND_HELP[ruleKind]} aria-label="Valeur"
          onkeydown={(e) => e.key === 'Enter' && ruleValue.trim() && addRule()} />
      </div>
      {#if ruleKind === 'keyword'}
        <select bind:value={ruleCourse} aria-label="Cours concerné">
          <option value="">Tous les cours</option>
          {#each sortedCourses as c (c.id)}<option value={c.id}>{c.display_name}</option>{/each}
        </select>
      {/if}
      <button onclick={addRule} disabled={!ruleValue.trim()}>Ajouter la règle</button>
      {#if ruleError}<p class="error">{ruleError}</p>{/if}
    </div>
    {#if rules.length}
      <ul class="rules">
        {#each rules as r (r.id)}
          <li class="row">
            <span class="badge grey">{r.kind_label}</span>
            <span class="grow">{describe(r)}</span>
            <button class="icon ghost" onclick={() => removeRule(r)} aria-label="Supprimer la règle">✕</button>
          </li>
        {/each}
      </ul>
    {:else}
      <p class="small muted">Aucune règle.</p>
    {/if}
  </section>

  <section class="card stack">
    <h2>Agenda (facultatif)</h2>
    <p class="small muted">URL iCal de ton emploi du temps : les cours du jour remontent en haut de la liste.
      Cette adresse est appelée sans le token Moodle.</p>
    <div class="row">
      <input type="url" class="grow" bind:value={icsUrl} placeholder="https://… ou webcal://…" aria-label="URL iCal" />
      <button onclick={() => saveSettings({ ics_url: icsUrl }, icsUrl ? 'Agenda enregistré' : 'Agenda retiré')}>Enregistrer</button>
    </div>
  </section>

  <section class="card stack">
    <h2>Notifications</h2>
    <label class="check">
      <input type="checkbox" checked={status?.settings?.windows_notifications}
        onchange={(e) => saveSettings({ windows_notifications: e.currentTarget.checked }, 'Réglage enregistré')} />
      Notifications Windows (en plus de la cloche 🔔)
    </label>
    <p class="small muted">Aperçu Word/PowerPoint : {status?.soffice ? 'LibreOffice détecté ✓' : 'LibreOffice non installé (aperçu en texte seul)'}.</p>
  </section>
</div>

<style>
  .settings { max-width: 760px; margin: 0 auto; }
  .steps { padding-left: 20px; margin: 0; }
  .steps li { margin-bottom: 8px; }
  .steps .btn { margin: 4px 8px 4px 0; }
  kbd { background: #eef0f3; border: 1px solid var(--line); border-radius: 4px; padding: 0 5px; font-size: 0.85em; }
  code { background: #eef0f3; padding: 0 4px; border-radius: 4px; font-size: 0.85em; word-break: break-all; }
  .kind { width: auto; }
  .rules { list-style: none; margin: 0; padding: 0; }
  .rules li { border-top: 1px solid var(--line); min-height: var(--tap); }
  .rules li:first-child { border-top: none; }
</style>
