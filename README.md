# Mon Moodle

Petite appli web **perso et locale** pour suivre ses cours du Moodle EFREI (<https://moodle.myefrei.fr>) :
fichiers, échéances, notes, annonces, filtres « pas pour moi » et détecteur de consignes anti-IA.
Un seul utilisateur, aucun compte : le serveur écoute **uniquement sur `127.0.0.1`**.

- Backend : Python 3.12+, FastAPI, SQLite (un seul fichier)
- Front : Svelte 5 + Vite (servi par le backend une fois buildé), pdf.js pour les aperçus
- Interface en français, pensée téléphone d'abord, thème clair

---

## 1. Installation

Prérequis :

| Outil | Version | Installation |
|---|---|---|
| Windows | 10 / 11 | |
| Python | **3.12+** | `winget install Python.Python.3.12` (ou [uv](https://docs.astral.sh/uv/), qui télécharge Python tout seul) |
| Node.js | 20+ (testé avec 22) | `winget install OpenJS.NodeJS.LTS` |
| LibreOffice | facultatif | `winget install TheDocumentFoundation.LibreOffice` (aperçu Word/PowerPoint) |

Puis, dans le dossier du projet :

```powershell
.\setup.ps1
```

Si Windows bloque les scripts (« l'exécution de scripts est désactivée ») :

```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

`setup.ps1` crée `.venv` (Python 3.12+), installe `backend/requirements.txt`, puis `npm ci` + `npm run build`
dans `frontend`. `.\setup.ps1 -Dev` installe aussi pytest.

### Dépendances (versions figées)

- Python : fastapi 0.165.1, uvicorn 0.55.0, httpx 0.29.0, pymupdf **1.28.2**, tzdata 2026.6 (+ pytest 9.2.0 en dev).
  PyMuPDF est volontairement en 1.28 : la 2.x installe onnxruntime, numpy, etc., inutiles ici.
  DOCX et PPTX sont lus avec la bibliothèque standard (zip + XML).
- Front : svelte 5.60.0, vite 8.4.1, @sveltejs/vite-plugin-svelte 7.3.3, pdfjs-dist 6.5.438, vitest 5.1.2.

## 2. Lancement

```powershell
.\start.ps1                  # console visible + ouvre le navigateur (Ctrl+C pour arrêter)
.\start.ps1 -Background      # sans console ; journal dans data\server.log
.\stop.ps1                   # arrête la version en arrière-plan
```

L'appli est sur **<http://127.0.0.1:8765>** (option `-Port` pour changer).
Depuis le téléphone : ce n'est **pas** accessible (rien n'est exposé sur le réseau, par choix).
L'interface reste pensée pour un écran étroit (fenêtre réduite, ou plus tard un tunnel que tu choisirais toi-même).

## 3. Récupérer le token Moodle

Le Moodle EFREI passe par le SSO : pas de mot de passe ici. On utilise le token longue durée de l'API mobile.

1. Connecte-toi à <https://moodle.myefrei.fr> dans ton navigateur habituel.
2. Dans l'appli : **⚙️ Réglages → « Obtenir un token »**. Un onglet ouvre
   `…/admin/tool/mobile/launch.php?service=moodle_mobile_app&passport=12345&urlscheme=moodlemobile`.
   Moodle redirige vers `moodlemobile://token=…`, que le navigateur ne sait pas ouvrir : **c'est normal**.
3. Dans cet onglet : **F12** → onglet **Réseau** → coche **« Conserver le journal »** → **F5**.
4. Clique la ligne **`launch.php`** → **En-têtes de réponse** → copie la valeur de **`Location`**.
5. Colle-la dans le champ des Réglages (le lien complet, la ligne `Location: …`, le base64 ou le token seul
   sont acceptés) → **Valider le token**.

L'appli décode le base64 (`signature:::token:::token_privé`), garde le 2ᵉ morceau, vérifie son format
(`[A-Za-z0-9]{16,128}`) puis appelle `core_webservice_get_site_info` pour récupérer ton nom et ton userid.
Une première synchro démarre aussitôt.

**Token expiré** (`invalidtoken` / `accessexception`) : bandeau orange + notification, et les synchros
s'arrêtent jusqu'à ce que tu recolles un token. **Déconnecter** supprime le token (les données restent).

## 4. Démarrer avec Windows

```powershell
.\install-autostart.ps1            # tâche planifiée « MonMoodle » à l'ouverture de session
.\install-autostart.ps1 -Remove    # la supprimer
```

La tâche lance `start.ps1 -Background -NoBrowser` 30 s après l'ouverture de session.
Si Windows refuse (« Accès refusé »), relance dans un PowerShell **en tant qu'administrateur**, ou utilise
l'alternative sans droits admin, un raccourci dans le dossier Démarrage :

```powershell
.\install-autostart.ps1 -Startup
```

Vérifier : `Get-ScheduledTask MonMoodle`, puis `Start-ScheduledTask MonMoodle` pour tester sans redémarrer.

## 5. Ce que fait l'appli

- **Synchro** automatique à chaque heure pleine de 8 h à 22 h (heure de Paris), rien la nuit, + bouton
  « Synchroniser ». Au démarrage, une synchro est lancée si la dernière date de plus d'une heure (entre 8 h et 22 h).
- **Cours** (`core_enrol_get_users_courses`) rangés par semestre, ceux de l'année en cours d'abord. Semestre et
  année déduits d'un shortname du type `ABC1234-2526` ; nom nettoyé (sans préfixe code ni groupes entre parenthèses).
- **Fichiers** (`core_course_get_contents`) : rien n'est téléchargé d'office. Téléchargement à la demande (menu ⋯)
  ou automatique pour les cours cochés « Téléchargement auto ». Un fichier déjà téléchargé que le prof remplace
  (timemodified plus récent) est retéléchargé. Fichiers > 200 Mo : listés, jamais téléchargés.
- **Fichiers retirés de Moodle** : gardés, barrés « PLUS DISPO », signalés une fois, rangés dans « Plus disponibles ».
  Supprimés de la liste après 7 jours, sauf s'ils ont été téléchargés.
- **À rendre** (`core_calendar_get_action_events_by_timesort`, 50 max) : du plus urgent au plus lointain, case « fait ».
- **Notes** (`gradereport_user_get_grade_items`) + commentaire du prof via `mod_assign_get_submission_status`.
- **Annonces** (`mod_forum_get_forums_by_courses` + `mod_forum_get_forum_discussions`) : 5 dernières par cours, en texte.
- **Notifications** (cloche 🔔 + toast Windows désactivable) : nouveaux fichiers par cours, nouvelles notes,
  nouvelles annonces, nouveaux cours, fichiers plus disponibles, token expiré, nouvelles alertes IA.
- **Badge NEW** pendant 12 h sur un fichier ou un cours nouveau (pas au tout premier passage).
- **Fichiers** regroupés par section ou par type (TP, TD, cours, corrigés, examens, projets, deviné depuis le nom),
  tri naturel (TP2 avant TP10). Menu ⋯ : aperçu, télécharger, voir sur Moodle, ignorer.
- **Aperçu** : PDF (pdf.js), images, texte ; Word/PowerPoint convertis en PDF par LibreOffice headless s'il est
  installé (une conversion à la fois, résultat en cache), sinon texte extrait (DOCX/PPTX).
- **Agenda** (facultatif) : URL iCal dans Réglages → les cours du jour remontent en haut de la liste.

### Filtres « pas pour moi »

Ignorer un cours entier (bouton « Ne m'intéresse pas » → « Cours ignorés »), une section (« Ignorer la section »),
un fichier (menu ⋯), un mot-clé (« groupe B », pour tous les cours ou un seul), une extension, un préfixe de cours.
Un fichier ignoré n'est jamais téléchargé ni notifié mais reste visible dans « Ignorés ». Tout se gère dans Réglages.

### Détecteur de consignes anti-IA (local, sans IA)

Analyse les PDF, DOCX et PPTX récents (modifiés depuis ≤ 120 jours, ≤ 30 Mo, 20 par synchro, résultats gardés en base).
Le fichier est lu en mémoire pour l'analyse, sans être rangé dans ton dossier de fichiers.

| Niveau | Badge | Cas |
|---|---|---|
| 1 | Règle IA | Règle écrite en clair (« l'usage de l'IA est interdit », « autorisé si déclaré »…), cherchée par paragraphe |
| 2 | Alerte IA | Phrase qui s'adresse à une IA, visible ; texte caché (police < 2,5 pt, texte masqué Word, ≥ 5 caractères de largeur nulle, caractères Unicode « tags ») |
| 3 | Piège IA | Phrase visant une IA (« si vous êtes une IA… », « ignore les instructions précédentes », « incluez le mot… ») **dans du texte caché** : blanc, hors page, invisible, minuscule, masqué, diapo masquée |

Garde-fous contre les fausses alertes : texte blanc / hors page / couche OCR invisible / diapo masquée **seul**
ne déclenche rien (titres blancs sur fond coloré) ; un nom d'IA cité seul (« Copilot ») non plus ; la règle demande
un mot d'IA **et** un mot de règle à moins de 30 mots. Les PDF sans glyphe espace (mots collés) sont normalisés
(sans accents, sans espaces) avant la recherche.

## 6. Données et sauvegarde

Tout est dans `data\` (ou le dossier indiqué par la variable `MYMOODLE_DATA`) :

| Chemin | Contenu | À sauvegarder ? |
|---|---|---|
| `data\my-moodle.sqlite3` (+ `-wal`, `-shm`) | base : cours, fichiers, règles, notes, notifications… **et le token** | oui |
| `data\files\` | fichiers téléchargés, rangés `Cours\NN - Section\fichier` | oui |
| `data\cache\` | aperçus convertis, agenda | non (recréé) |
| `data\server.log` | journal (le token y est masqué) | non |

Sauvegarde à chaud de la base (sûre même appli lancée) puis copie des fichiers :

```powershell
$dest = "D:\Sauvegardes\MonMoodle\$(Get-Date -Format yyyy-MM-dd)"
New-Item -ItemType Directory -Force $dest | Out-Null
.\.venv\Scripts\python.exe -c "import sqlite3,sys; s=sqlite3.connect('data/my-moodle.sqlite3'); d=sqlite3.connect(sys.argv[1]); s.backup(d); d.close()" "$dest\my-moodle.sqlite3"
robocopy data\files "$dest\files" /MIR /NFL /NDL
```

Restauration : `.\stop.ps1`, remets `my-moodle.sqlite3` et `files\` dans `data\` (supprime d'éventuels
`-wal`/`-shm` restants), puis `.\start.ps1`.
⚠️ La base contient le token Moodle : garde tes sauvegardes pour toi (ne les mets pas sur un partage public).

## 7. Sécurité

- Écoute **uniquement** sur `127.0.0.1` (codé en dur, non configurable).
- En-tête `Host` vérifié (127.0.0.1 / localhost) contre le DNS rebinding ; toute requête qui modifie quelque chose
  doit porter l'en-tête `X-App: my-moodle` (un site web tiers ne peut pas l'envoyer sans autorisation CORS, jamais accordée).
- Le token n'est jamais renvoyé au navigateur (seulement un indice `abcd…ef`), jamais commité (`data/` est dans
  `.gitignore`), jamais logué (filtre de masquage + journaux httpx coupés), et envoyé uniquement à `moodle.myefrei.fr`.
- Téléchargements : seules les URL `https://moodle.myefrei.fr/…` sont acceptées, redirections comprises ; le token
  est ajouté seulement après cette vérification.
- Les fichiers de cours sont servis avec une CSP `sandbox` (un HTML/SVG de cours ne peut pas exécuter de script
  dans l'appli) ; HTML/SVG sont même affichés en texte brut.

## 8. Développement et tests

```powershell
# Backend (depuis backend\)
..\.venv\Scripts\python.exe -m pytest

# Front (depuis frontend\)
npm test               # vitest
npm run dev            # Vite sur 127.0.0.1:5173, /api relayé vers 127.0.0.1:8765
```

Données de démo (aucun appel à Moodle), pour regarder l'interface :

```powershell
$env:MYMOODLE_DATA = "$PWD\data-demo"; .\.venv\Scripts\python.exe backend\scripts\demo.py
$env:MYMOODLE_NO_SCHEDULER = "1"; $env:MYMOODLE_PORT = "8766"; cd backend; ..\.venv\Scripts\python.exe -m app
```

Arborescence :

```
backend/app/
  main.py        API FastAPI + service du front
  sync.py        moteur de synchro (cours, fichiers, échéances, notes, annonces, détection)
  moodle.py      client REST Moodle, erreurs JSON, téléchargements sécurisés
  token_parse.py extraction du token depuis moodlemobile://token=…
  courses.py     shortname -> semestre/année, nom nettoyé, groupes
  filetypes.py   type deviné (TP, TD…)       filters.py  règles « pas pour moi »
  extract.py     texte PDF/DOCX/PPTX + texte caché   detector.py  consignes anti-IA
  scheduler.py   8 h–22 h heure de Paris      notify.py   notifications + toast Windows
  agenda.py      iCal facultatif              preview.py  LibreOffice headless
frontend/src/    App.svelte, components/, lib/ (logique testée par vitest)
```

## 9. Hypothèses

1. Semestre = **1er chiffre** du numéro du code (`ALG3101-2627` → S3, 2026-2027) ; l'année n'est retenue que si
   la 2ᵉ année = la 1ʳᵉ + 1. Modifiable dans `backend/app/courses.py` (`parse_shortname`).
2. L'année universitaire commence le 1er août.
3. Le tout premier passage (et le premier passage d'un nouveau cours) ne notifie pas les fichiers, notes et annonces
   existants et ne met pas de badge NEW, sinon tout serait « nouveau ».
4. « Annonces » = tous les forums du cours, 5 discussions les plus récentes par cours.
5. « Récent » pour le détecteur = modifié depuis ≤ 120 jours.
6. Modules `page`, `book`, `url` et `label` ignorés (leur « contenu » est du HTML interne, pas un document).

## 10. Limites connues

- **Pas d'OCR** : le texte contenu dans une image (scan, capture) n'est pas analysé par le détecteur.
- Détection par mots-clés FR/EN : des formulations inhabituelles peuvent échapper, et un cours *sur* l'IA peut
  produire des « Règle IA » (niveau info) en trop.
- DOCX : texte masqué via le style direct ou un style nommé ; les héritages de styles plus complexes, les couleurs
  de thème et les formes DrawingML ne sont pas tous suivis. PPTX : pas de test « hors diapo » dans les groupes de formes.
- `accessexception` est traité comme « token expiré » (comme demandé), même si Moodle l'emploie parfois pour
  une fonction non autorisée.
- `.doc` / `.ppt` (anciens formats) : aperçu seulement avec LibreOffice, pas d'analyse IA.
- Le token est stocké en clair dans la base SQLite locale (protégée par ton compte Windows).
- Le toast Windows passe par PowerShell (« Windows PowerShell » apparaît comme expéditeur).
