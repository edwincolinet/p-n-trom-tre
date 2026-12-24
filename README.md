# Pénétromètre — Application d'expertise arboricole

Application desktop Python dédiée au dessin
et à l'analyse de section transversale des troncs d'arbres sondés au
pénétromètre (Résistographe™ ou tout autre appareil équivalent).

## Aperçu

L'application reproduit la logique d'un classeur Excel d'expertise et
permet, pour chaque arbre d'une mission, de :

- saisir les caractéristiques (essence, rayon, port, longueur de mèche…) ;
- enregistrer des sondages au pénétromètre dans 16 directions
    (de 0 à 375 grades, par pas de 25 gr — ou en degrés, au choix) ;
- documenter les dégradations externes visibles (arcs sur l'écorce) ;
- visualiser en temps réel la section transversale du tronc avec
  cernes de croissance, cavité d'altération et flèches de sondage ;
- obtenir un diagnostic complet avec PRBS, ratio t/R, classification
  Vert / Orange / Rouge ;
- importer les mesures analysées du pénétromètre IML (fichiers `.rgp`) ;
- suivre un arbre dans le temps (nouvelle campagne, onglet Évolution) ;
- exporter une fiche d'examen approfondis (PDF) par arbre (ou un PDF global
  regroupant tous les arbres), le dessin (PNG/JPEG), des tableaux PRBS
  (XLSX, ODS, HTML), une synthèse de mission ou un CSV des sondages.

## Installation

```bash
# Prérequis : Python 3.10 ou plus récent (Python 3.13 recommandé)
pip install -r requirements.txt
```

Tkinter doit être disponible. C'est le cas par défaut sur Windows et macOS.
Sur Linux : `sudo apt install python3-tk`.

## Lancement

```bash
python3 penetrometre.py
```

Sur Windows, tu peux double-cliquer sur `Lancer_Penetrometre.bat`.

## Tests

```bash
pytest tests

# en CI (ou sans X local) pour exécuter aussi les tests Tk :
xvfb-run -a pytest tests
```

Les tests sont des `unittest.TestCase` : `python3 -m unittest discover tests`
reste fonctionnel si pytest n'est pas installé.

Un hook `pre-push` versionné (`.githooks/pre-push`) rejoue lint + tests
avant chaque `git push`. Activation (une fois par clone) :

```bash
git config core.hooksPath .githooks
```

La suite de tests unitaires couvre :

- le barème de classification Vert/Orange/Rouge ;
- les primitives polaires partagées Tk ↔ PIL ;
- le calcul PRBS, l'extrapolation pondérée, la répartition par classe
  et l'indicateur de fiabilité de l'extrapolation ;
- le résumé textuel diagnostic (`Arbre.diagnostic_summary_lines`) ;
- la migration des anciens fichiers JSON ET la robustesse aux clés
  inconnues d'un format futur, sans mutation du dict d'entrée ;
- la présence de `format_version` dans le JSON écrit ;
- l'absence du cache `alteration_par_grade` (verrouille le refactor) ;
- des **golden-image tests PIL** (arbre nu, écorce + sondages,
  dégradation externe, cépées) qui détectent toute régression du rendu
  PNG/PDF ;
- des **golden-dump tests Tk** (mêmes scénarios) qui comparent la liste
  d'items du `SectionCanvas` à des fixtures JSON. Skipped si pas
  de `DISPLAY` (CI sans Xvfb, SSH sans X11) ;
- un smoke test XLSX bout-en-bout ;
- des **property-tests** (hypothesis) sur le cœur pur : barème monotone,
  rayon d'ellipse borné, spline fermée (`tests/test_properties.py`).

Pour régénérer les fixtures après une évolution **intentionnelle** du
rendu :

```bash
# Côté PIL (PNG)
python3 -m tests.test_render --update

# Côté Tk (JSON) — DISPLAY requis, utiliser xvfb-run en CI
python3 -m tests.test_section_canvas --update
```

## Build / Distribution

Le lancement quotidien ne nécessite **aucun build** (`python3 penetrometre.py`).
Pour produire des exécutables distribuables, deux options :

**PyInstaller** (référence) — dossier autonome + installeurs natifs :

```bash
python3 build/build_icons.py     # génère les icônes
pyinstaller penetrometre.spec   # → dist/Penetrometre/
```

L'**installeur Windows** (`.exe` Inno Setup) est produit automatiquement par
`.github/workflows/build.yml` **au push d'un tag `vX.Y.Z`**, puis publié en
GitHub Release (avec son `.sha256`). Les builds **macOS** (`.dmg`) et
**Linux** (`.AppImage`) ne partent qu'en **lancement manuel** du workflow
(`workflow_dispatch`) ; leurs fichiers sont ensuite ajoutés à la release à la
main. La signature de code est optionnelle (activée si les secrets
correspondants sont configurés ; sans eux, les builds ne sont pas signés).

**Nuitka** (option durcie) — binaire **compilé** (démarrage plus rapide, plus
difficile à décompiler qu'un bundle PyInstaller) :

```bash
python3 build/build_nuitka.py    # → dist-nuitka/  (nécessite un compilateur C)
```

## Fichiers à conserver ensemble

```text
mon-dossier/
├── penetrometre.py             ← App + main (orchestration Tk)
├── app_arbres.py               ← ArbreListMixin (liste d'arbres, filtres, CRUD)
├── app_recovery.py             ← RecoveryMixin (autosave anti-crash)
├── app_export_actions.py       ← ExportActionsMixin (action_export_*)
├── export_registry.py          ← registre des exports (type → portée → formats)
├── export_mission.py           ← tableaux PRBS de toute la mission (un fichier)
├── ods_writer.py               ← écriture ODS sans dépendance
├── dialogs_export.py           ← dialogue de choix portée + format
├── app_fichier.py              ← FichierMixin (cycle de vie fichier mission)
├── app_layout.py               ← LayoutMixin (construction de l'UI)
├── app_reglages.py             ← ReglagesMixin (préférences, mises à jour)
├── app_exports.py              ← actions d'export (adaptateur Tk)
├── app_menu.py                 ← barre de menu Tk
├── app_recent.py               ← RecentFilesStore (historique récents)
├── app_settings.py             ← SettingsStore (réglages UI persistés)
├── app_style.py                ← thème ttk (couleurs, polices, padding)
├── section_canvas.py           ← SectionCanvas (rendu Tk de la section)
├── pane_identification.py      ← onglet Identification (form + sync Ø↔R)
├── pane_sondages.py            ← onglet Sondages (grille 16 directions)
├── pane_degradations.py        ← onglet Dégradations externes
├── pane_diagnostic.py          ← onglet Diagnostic (résumé + PRBS + exports)
├── dialogs_campagne.py         ← appariement à l'import d'un relevé antérieur
├── campagnes.py                ← historique des relevés (archivage, import)
├── evolution.py                ← évolution entre campagnes (calculs purs)
├── diagnostic_comparaison.py   ← adaptation et verdict de la comparaison
├── fiche_evolution.py          ← PDF d'évolution vectoriel
├── pane_evolution.py           ← onglet Évolution (comparaison des relevés)
├── comparaison_render.py       ← rendu PIL de la comparaison (export PNG/PDF)
├── dialogs.py                  ← primitives de dialogue Tk (saisie, date, progression)
├── dialogs_saisie.py           ← édition détaillée d'un sondage / d'une dégradation
├── dialogs_cepee.py            ← disposition d'une cépée (souris)
├── dialogs_import.py           ← dialogue de vérification de l'import .rgp
├── import_rgp.py               ← lecture des fichiers .rgp (pur)
├── import_sondages.py          ← conversion .rgp → sondages, contrôles (pur)
├── reconstruction.py           ← zones reconstituées entre sondages importés (dessin)
├── export_synthesis.py         ← synthèse de mission (XLSX/ODS/CSV)
├── photo_paths.py              ← résolution confinée des chemins de photos
├── chrome_icons.py             ← icônes bitmap de secours (Windows)
├── profil_cabinet.py           ← profil cabinet appliqué au 1er lancement
├── dialogs_settings.py         ← dialogs préférences avancées (barème, logo)
├── dialogs_shared.py           ← helpers partagés entre dialogues
├── model.py                    ← dataclasses + mutateurs de cohérence
├── diagnostic.py               ← calculs purs (extrapolation, PRBS, t/R,
│                                  DiagnosticSnapshot, cépées)
├── persistence.py              ← I/O JSON des missions (save/load + migration)
├── bareme.py                   ← barème de classification (classer_prbs)
├── bareme_store.py             ← barème configurable (bareme.json)
├── geometry.py                 ← géométrie pure (spline, polaire)
├── pil_render.py               ← rendu PNG de la section
├── fiche_pdf.py                ← fiche d'examen approfondis PDF A4 vectorielle (fpdf2)
├── angle_units.py              ← unité d'affichage des angles (grades/degrés, pur)
├── export.py                   ← exports XLSX/HTML
├── palette.py                  ← couleurs partagées Tk ↔ PIL
├── i18n.py                     ← internationalisation (gettext, catalogues)
├── update_checker.py           ← vérification mises à jour GitHub Releases
├── template_store.py           ← modèles de mission réutilisables
├── photo_gallery.py            ← galerie photos par arbre
├── undo.py                     ← pile undo/redo (50 snapshots)
├── tooltip.py                  ← infobulle Tk légère
├── aide_repliable.py           ← widget d'aide repliable
├── ui_fonts.py                 ← échelle des polices (facteur global)
├── translations/               ← catalogues i18n (en.py, it.py ; le français est la langue source)
├── exemples/
│   └── mission_demo.json       ← mission fictive (5 arbres, variété de cas)
├── docs/
│   └── guide_demarrage.html    ← guide de démarrage autonome (3 pages A4)
├── assets/
│   ├── Icone.png               ← icône bureau (.desktop) et source des icônes natives
│   ├── cropped-logo-silvavenir.png
│   └── fonts/                  ← Jost, Source Sans 3 (charte) + DejaVu embarquées
└── Lancer_Penetrometre.bat     ← double-clic Windows (optionnel)
```

Les missions sont enregistrées au format JSON.

## Fonctionnalités

### Mission multi-arbres

Une **mission** regroupe plusieurs arbres dans un seul fichier `.json`.
Liste à gauche, ajout / duplication / suppression d'arbres en un clic
(également via **clic droit** sur un arbre — menu contextuel
Renommer/Dupliquer/Supprimer).

Chaque arbre affiche **deux indicateurs distincts** dans la liste, pour
ne pas mélanger « où en est la saisie » et « quel est le risque » :

- colonne **État** = avancement de la saisie, porté par la **forme**
  (lisible même en cas de daltonisme) :
  - ○ : aucun sondage (ou rayon non renseigné)
  - ◐ : 1 à 3 sondages (diagnostic non fiable)
  - ● : 4 sondages ou plus (diagnostic fiable)
- colonne **Risque** = classe globale **Vert / Orange / Rouge** (le mot)
  dès que le diagnostic est fiable, « — » sinon.

Le seuil fiable (● = ≥ 4 sondages) est **aligné** sur la règle de
publication du diagnostic global. La **couleur de la ligne** ne code plus
qu'une seule chose — la **classe de risque** (les arbres encore
incomplets restent en gris neutre) — pour repérer les arbres dangereux
d'un coup d'œil sans ouvrir l'onglet Diagnostic. Un footer sous la liste
donne la vue de triage de toute la mission : « N rouge · N orange ·
N vert · N à finir (total) ». Le bouton **⏭ Prochain arbre à finir**
saute à l'arbre suivant dont le diagnostic n'est pas encore fiable.

Le menu **Fichier → Ouvrir récent** garde un historique des 8 dernières
missions ouvertes (persisté dans `~/.penetrometre/recent.json`).

### Identification d'un arbre

Le formulaire est groupé en 4 blocs pour clarifier les unités :

- **Arbre** : N° (doit contenir au moins un chiffre — « 1 », « 42 »,
  « 12 bis » acceptés ; « bis » seul refusé), essence, hauteur de
  l'arbre (m), port (libre / semi-libre / délaissé / architecturé /
  traumatique)
- **Tronc** : diamètre **sur écorce** (cm, tel que mesuré au ruban) ↔ rayon
  sous écorce (cm) (synchro bidirectionnelle : rayon = (Ø − 2 × écorce) ÷ 2),
  épaisseur d'écorce (cm). Modifier l'épaisseur garde le Ø mesuré et recalcule
  le bois. Une épaisseur d'écorce et un Ø propres à chaque direction se
  saisissent dans l'onglet Sondages
- **Sondage** : longueur de mèche (cm, limite la profondeur des
  flèches), hauteur du sondage (cm)
- **Notes** : commentaire libre

Tous les champs numériques **filtrent la frappe** : seuls les chiffres
et un séparateur décimal (`,` ou `.`) sont acceptés. Le format français
(`2,5`) est interprété comme `2.5`.

### Sondages

Chaque sondage est associé à une direction (16 grades disponibles ; affichables en
degrés, cf. « Unité des angles » plus bas).
Une seule mesure par direction (doublon interdit). La PRBS (bois sain)
et le bois altéré sont liés par le rayon (`sain + altéré = rayon`) avec
calcul automatique. La compartimentation peut être renseignée
(active / absente / non renseignée).

**Robustesse** : si le rayon est corrigé après saisie de sondages, la PRBS
(mesure physique du pénétromètre) est conservée et le bois altéré est
recalculé automatiquement (`altéré = rayon − sain`).

### Extrapolation

Pour les directions non sondées, le bois altéré est estimé par
**moyenne pondérée linéaire** entre les deux sondages voisins
(à partir de 2 sondages minimum).

### Dégradations externes

Une dégradation externe est un arc continu sur l'écorce, défini par :

- un grade de début et un grade de fin (sens horaire) ;
- une profondeur radiale en cm depuis l'écorce.

Trois modes de saisie liés automatiquement : grade de fin, largeur en
grades ou largeur en cm sur l'écorce. Les arcs ne doivent pas se
chevaucher (les arcs mitoyens bout-à-bout sont autorisés). Les
dégradations externes sont **intégrées au calcul PRBS** : elles
soustraient leur profondeur de la PRBS de la direction concernée.

### Contreforts (retirés)

L'onglet Contreforts a été retiré : c'était un élément purement visuel,
posé sur la section à la hauteur du sondage alors qu'un empattement est à
la base du tronc. La forme réelle de la section se décrit par le **Ø local**
de chaque direction (grille Sondages). À l'ouverture d'une mission
antérieure, ses contreforts sont recopiés en texte à la fin du
**commentaire de l'arbre** (direction, saillie, largeur, commentaire) ;
ils ne sont pas convertis en Ø local, qui changerait t/R et classe.

### Diagnostic

- **PRBS ajustée** par sondage (= bois sain mesuré – dégradation externe
  qui couvre la direction)
- **Ratio t/R** = PRBS / Rayon, et classification Vert / Orange / Rouge
  selon le port
- **Répartition** sur les 16 directions du pourtour (extrapolées)
- **Classe** = barème appliqué au **t/R minimal** des 16 directions
  (la rupture part de la paroi la plus mince : aucune moyenne n'est
  calculée ni publiée)
- **Préconisation** (la décision d'expertise) : par arbre, un
  **délai** d'intervention (Immédiate / < 6 mois / < 1 an / < 2 ans,
  plus des délais personnalisés), une **échéance** facultative et une
  **action recommandée** en texte libre. Reprise dans la synthèse de
  mission (colonnes triables, délai encadré) et sur la fiche PDF.
- **Suivi dans le temps (ré-inspection)** : *Comparaison → Nouvelle
  campagne…* archive le relevé dans la mission et prépare la visite suivante
  (*Importer un relevé antérieur…* pour une ancienne mission). L'onglet
  **Évolution** compare deux dates au choix : **progression de la
  dégradation** (mesurée depuis le centre du tronc, la croissance ne la masque
  pas), état t/R à chaque date, détail par direction, chronologie à partir de
  trois relevés. Le dessin bascule entre **Actuel, Précédent et Évolution** ;
  la liste marque d'un ▲ les arbres en progression et peut les filtrer. Seules
  les directions sondées aux deux dates concluent ; des hauteurs de sondage
  différentes interdisent toute conclusion. Export **PDF** (A4 livrable, avec
  les photos de la comparaison) et **PNG** depuis le menu Export.
- **Fiabilité de l'extrapolation** : ligne « N/16 directions sondées —
  écart angulaire maximal entre voisins : X gr (ou X°) » affichée dans le
  diagnostic Tk et la fiche PDF. Permet de juger au coup d'œil la
  robustesse du diagnostic. Les exports XLSX/HTML ne reprennent pas ce
  bloc — il reste consultable dans l'onglet Diagnostic et sur la fiche
  PDF.
- **Diagnostic non publié si n_sondages < 4** : en-dessous de 4
  directions sondées, trop peu de mesures réelles sur le pourtour (les
  directions non sondées sont extrapolées ou supposées saines) pour
  publier un diagnostic global honnête. Le t/R minimal et la classe
  sont alors **supprimés** de la fiche PDF (et des exports
  XLSX/HTML/CSV), remplacés par un avertissement explicite ; saisir au
  moins 4 sondages dans des directions différentes pour obtenir un
  diagnostic global. Ce seuil de fiabilité est volontairement découplé
  du minimum mathématique de l'extrapolation de la cavité (2 points,
  cf. ci-dessus) : le dessin reste tracé dès 2 sondages.

### Visualisation

- Bois sain en beige doré, dégradations en brun foncé uniforme
- Cernes de croissance en trait fin noir (effacés naturellement par
  la cavité dans la zone dégradée), masquables par la case **« Afficher
  les cernes »**
- Pastilles colorées (Vert / Orange / Rouge) à l'intérieur du tronc,
  juste sous l'écorce, indiquant la classe de chaque sondage
- Lettres cardinales (N, NE, E, SE, S, SO, O, NO) à l'extérieur
- **Échelle radiale** par brin : « 0 » au centre, graduations adaptatives,
  « N cm » au bout de l'écorce, le long de l'axe Est (ou de la direction
  libre la plus proche si un sondage s'y trouve)
- Contour rond, ou **suivant les Ø locaux** saisis dans la grille Sondages
  (un tronc n'est jamais parfaitement cylindrique) ; **cépées** : un dessin
  par brin, disposition réglable à la souris (bouton « Disposition… »)
- Sondages importés (.rgp) : case **« Détail des sondages importés »**,
  profil du forage par tronçon (écorce, bois sain, bois dégradé, cavité)
- **Dessin interactif** : un clic sur une pastille de sondage, un arc
  de dégradation externe ouvre directement le
  dialogue d'édition de l'élément. Le curseur passe en main au
  survol. Pas besoin de retrouver la ligne dans la table d'onglet.
  Un clic sur une **direction libre** du dessin ajoute un sondage à ce
  grade (pré-rempli) ; un clic sur une direction déjà sondée l'édite.
- La checkbox **« Afficher l'emplacement des sondages »** sous le
  dessin contrôle l'affichage des pastilles (utile pour exporter un
  PNG vierge sans annotations).

### Exports

Le menu **Export** est le point d'entrée unique : une entrée par **type
d'export**. Un dialogue demande la portée (arbre courant ou toute la
mission) et le format, puis le fichier de destination.

| Type | Portée | Formats |
| --- | --- | --- |
| Fiche d'expertise | arbre / mission | PDF (un seul fichier multi-pages pour la mission) |
| Dessin de la section | arbre / mission (un fichier par arbre, dans un dossier) | PNG, JPEG |
| Tableau PRBS | arbre / mission (un seul fichier : une feuille ou section par arbre) | XLSX, ODS, HTML |
| Sondages de la mission | mission | CSV |
| Synthèse de la mission | mission | XLSX, ODS, CSV |
| Évolution (ré-inspection) | arbre (dates de l'onglet Évolution) / mission (dernier relevé de chaque arbre suivi) | PDF, PNG, JPEG |

- **Fiche d'expertise (PDF)** : fiche A4 vectorielle (texte sélectionnable)
  « Fiche d'examen approfondis » avec logo, identité de l'arbre, dessin
  annoté, tableau PRBS coloré, diagnostic avec barre de répartition
  Vert / Orange / Rouge, préconisation ; pied de page = seuils du barème de
  l'arbre. La colonne PRBS affiche la valeur pure (sans mention des
  dégradations externes).
- **Dessin (PNG / JPEG)** : image haute résolution 2400×2400, avec scaling
  automatique des polices et pastilles pour rester lisible une fois réduite
  dans un rapport Word. Elle suit les cases « Afficher l'emplacement des
  sondages », « Afficher les cernes » et « Détail des sondages importés ».
- **Tableau PRBS (XLSX / ODS / HTML)** : **une ligne par sondage**. Titre
  mission + identité de l'arbre en toutes lettres, puis les colonnes N° ·
  Direction (N/NE/…) · Grade · Rayon · PRBS bois sain · Bois altéré · t/R
  (color-codé par classe) · Classe · Compartimentation ✓ / ✗ / –. Sous le
  tableau : une ligne **Diagnostic** (t/R minimal + classe, alignée sur la
  fiche PDF), une légende des glyphes puis une légende des classes. Thème
  Pénétromètre Silvavenir (en-têtes vert forêt), alternance de lignes,
  en-tête gelé. Le XLSX nécessite
  [openpyxl](https://pypi.org/project/openpyxl/)
  (`pip install -r requirements.txt`) ; l'ODS et le HTML n'ont aucune
  dépendance (HTML autonome, CSS embarqué, imprimable).
- **Sondages de la mission (CSV)** : tous les sondages, séparateur `;`,
  encodage UTF-8 avec BOM (compatible Excel). Colonnes ajustées
  uniquement (PRBS et t/R tiennent compte des dégradations externes,
  Bois altéré inclut la dégradation externe pour que
  `PRBS + Bois altéré = Rayon`).
- **Synthèse de la mission** : une ligne par arbre (n°, essence, port,
  sondages, t/R minimal, classe, direction critique, colonnes de
  préconisation), triable ; le XLSX colore la classe et active l'autofiltre.
- **Évolution** : fiche PDF A4 ou image du dessin d'évolution ; refusée tant
  que des sondages d'une nouvelle campagne restent « à confirmer ».

Chaque export réussi est confirmé dans la **barre d'état** en bas de
fenêtre (sans pop-up à fermer), avec deux boutons **« Ouvrir le
fichier »** / **« Ouvrir le dossier »** pour accéder directement au
résultat. Le raccourci **Ctrl+E** exporte la fiche PDF de l'arbre
courant.

## Barème PRBS

Application du barème selon le port de l'arbre — répartition par défaut
(entièrement reconfigurable, cf. « Barème configurable » plus bas) :

| Port de l'arbre                | Vert      | Orange  | Rouge  |
| ------------------------------ | --------- | ------- | ------ |
| libre / semi-libre / délaissé  | t/R > 30% | 15–30%  | < 15%  |
| architecturé / traumatique     | t/R > 20% | 10–20%  | < 10%  |

## Format de fichier

Les missions sont enregistrées en **JSON lisible** (`.json`). L'écriture
est **atomique** (write-tmp-then-rename) : un crash pendant la sauvegarde
ne corrompt pas le fichier existant. Les fichiers des versions
précédentes sont migrés automatiquement à l'ouverture. Réciproquement,
un JSON contenant des champs inconnus (par exemple issu d'une version
plus récente de l'app) est chargé en ignorant silencieusement ces
champs au lieu de planter.

Note technique : la classe Python interne s'appelle toujours `Chantier`
pour rester compatible avec les fichiers déjà enregistrés. Seuls les
libellés affichés à l'utilisateur ont été changés en « Mission ».

### Internationalisation

Le menu **Affichage → Langue** permet de basculer entre le **français**,
l'**anglais** et l'**italien**. L'interface, les exports PDF/XLSX et les
labels de diagnostic s'adaptent. Un redémarrage est requis.

### Unité des angles (grades / degrés)

Le menu **Affichage → Unité des angles** bascule l'affichage entre les
**grades** (0 à 400, défaut) et les **degrés** (0 à 360 ; 25 gr = 22,5°).
C'est une préférence de poste : le modèle, les fichiers de mission et le
diagnostic restent **toujours en grades**. L'option s'applique aux grilles
de saisie (Sondages, Dégradations — à chaud), aux dialogues
(largeurs saisies dans l'unité choisie), au diagnostic et à tous les exports
(fiche PDF, XLSX, HTML, CSV, synthèse, comparaison — colonne « Angle (°) »).

### Cépées (plusieurs brins)

Un arbre peut porter plusieurs **brins** (cépée) : la barre « Brin a/b/c »
au-dessus des onglets porte les boutons « ＋ Brin », « − Brin » et
« Disposition… ». Rayon, sondages et dégradations se saisissent **par brin** ;
l'identité (n°, essence, port, préconisation) reste celle de l'arbre.
« Disposition… » place les brins à la souris (position et rotation,
purement visuelles). La classe de l'arbre est celle du **pire brin fiable**.

### Diamètre local

Dans la grille Sondages, la colonne **« Ø local (cm) »** accepte un diamètre
mesuré dans une direction donnée, **indépendamment de tout sondage** (par
exemple un méplat repéré au pied à coulisse). Les directions sans valeur
retombent sur le diamètre général ; entre deux directions mesurées, le
contour est interpolé. Le t/R est calculé sur le rayon local. Saisir un Ø
local ne modifie jamais une PRBS.

### Import des mesures du pénétromètre IML (.rgp)

**Fichier → Importer des sondages (.rgp)…** lit les mesures analysées dans
PD-Tools Pro (tronçons Écorce, Bois sain, Bois dégradé, Cavité). Les
mesures de référence (REF), l'aiguille éjectée, les mesures sans analyse et
les doublons sont écartés. Un **dialogue de vérification** (unité des
directions, direction ramenée sur l'une des 16, hauteur, Ø sur écorce, nom
suspect) précède l'écriture ; un arbre dont les sondages ne sont pas dans un
même plan (écart de hauteur ≥ 5 cm) n'est pas importé. L'import est annulable
(Ctrl+Z). Règles : PRBS = tout le bois sain du sondage additionné, jusqu'au
centre, même derrière une zone altérée (missions des versions ≤ 4.3 :
**Fichier → Recalculer les sondages importés…**) ; bois dégradé dès l'écorce = dégradation externe sur cette seule
direction. Le profil du forage est conservé et dessiné (case « Détail des
sondages importés ») ; un forage arrêté dans le bois sain avant le centre,
dont la paroi forée est sous le seuil vert, est « non concluant » (non
compté). Le dessin reconstitué n'entre pas dans le calcul. Voir la page 3 du
guide de démarrage.

### Sauvegardes et récupération

- **Autosave** toutes les 60 s si des modifications ne sont pas enregistrées :
  après un plantage, l'application propose de reprendre le travail.
- **Sauvegardes glissantes** : à chaque enregistrement, une copie horodatée
  (12 par mission) est déposée dans `~/.penetrometre/backups/`
  (**Fichier → Ouvrir le dossier des sauvegardes…**).
- **Undo / Redo** : Ctrl+Z / Ctrl+Y (50 étapes).

### Accessibilité

**Affichage → Taille du texte** (Petit / Normal / Grand / Très grand) et
**Affichage → Contraste élevé** (texte plus sombre, plein soleil) sont des
préférences de poste. Le dessin n'est pas redimensionné par la taille du
texte.

### Galerie photos

L'onglet **Identification** accueille une galerie de photos par arbre.
Les photos sont stockées dans un dossier compagnon `<mission>_photos/`
à côté du fichier `.json`. Une **page photo dédiée** peut être incluse
dans la fiche PDF (légendes « Photo N », jamais le nom de fichier ; en-tête
identique à celui de la fiche, sans nom de mission).

### Modèles de mission

**Fichier → Nouvelle mission depuis un modèle…** (et **Enregistrer comme modèle…**) : enregistrez et réutilisez un
gabarit (méta-données, opérateur, barème) pour démarrer rapidement une
nouvelle mission sans ressaisir les informations récurrentes.

### Barème configurable

Le menu **Affichage → Barème de classification…** permet de composer soi-même les **groupes
de ports** qui partagent un même seuil t/R Vert/Orange/Rouge : un seuil par
port individuel, ou plusieurs ports regroupés — au choix, sans recompiler.
Chaque port appartient toujours à un seul groupe (garanti par l'éditeur,
pas seulement vérifié) ; la répartition par défaut ci-dessus reste la
valeur d'origine et un bouton la restaure en un clic. Les groupes sont
persistés dans `~/.penetrometre/bareme.json` (poste), et les seuils
réellement appliqués à l'enregistrement sont tracés dans chaque mission et
cités dans les livrables (fiche PDF, exports XLSX/HTML/CSV) — deux
opérateurs aux réglages différents savent ainsi toujours avec quel barème
une classe Vert/Orange/Rouge a été obtenue.

### Usage interne

Pénétromètre Silvavenir est un logiciel interne de cabinet, développé par
Edwin Colinet. Contact : `e.colinet@silvavenir.fr`.

## En cas de problème

Toutes les exceptions (échec d'export PDF/PNG/XLSX/HTML, problème
d'ouverture de mission, etc.) sont journalisées avec leur stack
trace complète dans :

```text
~/.penetrometre/penetrometre.log
```

(`%USERPROFILE%\.penetrometre\penetrometre.log` sous Windows.)

Le menu **Aide → Ouvrir le fichier de log** ouvre ce fichier
directement avec l'éditeur par défaut du système — c'est ce qu'il
faut joindre quand on signale un bug. Le menu **Aide → Raccourcis
clavier…** rappelle tous les raccourcis disponibles (Ctrl+N/O/S/T,
Ctrl+E pour exporter la fiche PDF de l'arbre courant, Ctrl+Z/Y,
double-clic et clic droit sur un arbre).

## Crédits

- Algorithme d'interpolation : Catmull-Rom spline fermée (Catmull & Rom, 1974)
- Convention PRBS : méthode VTA de Mattheck & Breloer (1994)
- Barème de classification : convention Pénétromètre Silvavenir
- Logo : personnalisable (Affichage → Logo et nom du cabinet)
- Polices embarquées (`assets/fonts/`) : Jost et Source Sans 3 (charte
  SILVAVENIR, licence OFL) et DejaVu (licence Bitstream Vera). Voir
  `assets/fonts/LICENSE` et `OFL-*.txt`.
