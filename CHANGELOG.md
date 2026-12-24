# Journal des versions — Pénétromètre

La version applicative vit dans `penetrometre.__version__` (affichée
dans « À propos » et journalisée au démarrage). Format : `MAJEUR.MINEUR.CORRECTIF`.

## 4.4.0 — 2026-12-24 (tout le bois sain des sondages importés, t/R au rayon local, case « Douteux » retirée)

- **Case « Douteux (~) » retirée** de l'onglet Sondages et de la fenêtre
  d'édition d'un sondage : simple marquage, sans effet sur le t/R, la classe
  ni le dessin. Les exports (PDF, XLSX, HTML, CSV) ne préfixent plus le n° de
  sondage d'un « ~ ». Les missions existantes s'ouvrent normalement (la clé
  `incertain` du JSON est ignorée) ; le marquage déjà saisi est perdu.
- **t/R supérieurs à 100 % corrigés** : la fiche PDF, le CSV des sondages et
  le tableau de l'onglet Diagnostic divisaient la PRBS de chaque sondage par
  le rayon général de l'arbre au lieu du rayon local de la direction. Une
  direction saine jusqu'au centre pouvait afficher 101 %, et la classe d'un
  sondage proche d'un seuil pouvait être fausse. Ces trois sorties donnent
  désormais les mêmes t/R que les tableaux Excel, ODS et HTML. Le t/R minimal
  et la classe de l'arbre étaient déjà justes et ne changent pas.
- **Sondages importés (.rgp) : tout le bois sain compte dans le t/R.** La
  PRBS s'arrêtait à la première dégradation : un défaut de 1 cm près de
  l'écorce classait l'arbre en rouge. Elle additionne désormais tout le bois
  sain mesuré par le sondage, jusqu'au centre, y compris derrière une zone
  dégradée ou une cavité. La saisie manuelle ne change pas.
- **Fichier → « Recalculer les sondages importés… »** applique cette règle
  aux missions déjà importées (relevés archivés compris), après
  confirmation ; annulable avec Ctrl+Z.

## 4.3.0 — 2026-12-17 (courbes importées : évolution, dessin près de l'écorce, seule l'analyse compte)

### Évolution (ré-inspection)

- **« Nouvelle campagne » ne concerne plus que l'arbre sélectionné** :
  elle archivait le relevé de tous les arbres mesurés de la mission et
  marquait tous leurs sondages « à confirmer », ce qui bloquait l'export
  (PDF, PNG…) des arbres qui n'étaient pas re-sondés. Chaque arbre porte
  désormais la date de son propre relevé (reprise sur sa fiche PDF et ses
  exports PRBS) ; la date de la mission ne change plus.
- **« Annuler la dernière campagne… »** (onglet Évolution et menu
  Comparaison) : tant qu'aucun sondage n'a été saisi ou validé pour la
  nouvelle visite, le relevé archivé redevient le relevé actuel, à sa
  date. Sert à réparer les missions où la campagne avait été ouverte sur
  tous les arbres.
- **Le dessin « Évolution » suit les courbes importées (.rgp)** : il
  reprenait l'ancienne hypothèse « bois dégradé depuis le centre » alors que
  les dessins Référence et Actuel montrent la reconstitution des profils
  (bois dégradé, cavité, non mesuré). Les trois dessins concordent
  désormais ; la progression (orange) n'est jamais dessinée dans une partie
  non mesurée à l'une ou l'autre date.
- **Forage arrêté dans le bois sain = non concluant** : la comparaison ne
  conclut plus « pas de progression » sur une direction dont le forage
  s'est arrêté dans le bois sain avant le centre. Le tableau « Par
  direction » affiche la paroi réellement forée (« ≥ 20.0 cm ») au lieu du
  rayon, la direction est marquée « non concluant », et une progression
  n'est retenue que si l'altération actuelle dépasse la zone forée à la
  référence.
- **Comparaison des courbes importées, direction par direction** : quand
  une direction a été forée et importée aux deux dates, la comparaison lit
  les tronçons des deux profils. Elle tolère un écart de 1 cm (on ne refore
  jamais exactement le même trou) : en deçà, ni progression ni écart de
  mesure, dans les chiffres comme sur le dessin. Elle signale aussi une
  **cavité qui s'étend** dans le bois déjà dégradé, sur la profondeur forée
  aux deux dates (« ▲ cavité +x cm », ligne « Cavité étendue »), même quand
  la paroi saine n'a pas bougé. Les sondages saisis à la main restent
  comparés sans tolérance.

### Dessin des courbes PD-Tools Pro importées

- **Plus de mélange dégradation externe / extrapolation** : le tronçon
  « dégradé dès l'écorce » d'un sondage importé était dessiné deux fois,
  étalé vers les sondages voisins par la reconstitution ET en secteur sur
  sa seule direction par-dessus (bords en escalier). Quand la
  reconstitution est affichée, seul l'étalement reste ; le secteur
  revient avec la flèche classique (case « Détail des sondages importés »
  décochée). Dessin seulement : PRBS, t/R et classes inchangés.
- **Import : seule l'analyse du technicien compte** (décision du
  17/12/2026). Ce qui précède la première analyse n'appartient pas à
  l'arbre : la surface est prise au début de l'analyse, ces centimètres
  ne sont plus comptés comme de l'écorce (écorce pincée à presque rien
  sur l'arbre 55). Ce qui suit la dernière analyse n'est pas mesuré :
  « non mesuré » dans le dessin, et la règle « non concluant » ne compte
  plus comme bois sain foré la fin de mesure non interprétée. Un trou au
  milieu de l'analyse bloque l'import. Sans tronçon « Écorce », l'écorce
  de la direction est celle de l'arbre et la dégradation dès la surface la
  comprend. **Change le calcul** des nouveaux imports (rayon local, t/R ;
  les missions déjà importées ne bougent pas).
- **Écorce dégradée dessinée comme telle** : quand l'analyse commence
  par du dégradé sans tronçon « Écorce », la zone reconstituée traverse
  l'écorce et se peint après elle. Avant, l'écorce restait dessinée
  intacte par-dessus et pouvait faire croire à une écorce saine.
- **La bande d'un sondage montre sa propre mesure** : la fin d'un forage
  passé au-delà de la moelle tombe sur l'axe du sondage opposé et masquait
  sa bande (du dégradé affiché près de l'écorce alors que ce sondage y
  mesure du bois sain, et que la section n'en dessine pas). Elle est
  désormais dessinée dessous.

## 4.2.4 — 2026-12-17

### Interface

- **Redimensionnement des panneaux plus fluide (Windows)** : pendant le
  glissé d'une poignée, seul un trait suit la souris ; les panneaux et le
  dessin sont redimensionnés une seule fois au relâchement.

## 4.2.3 — 2026-12-16 (mise à jour en un clic réparée)

Les versions 4.2.1 et 4.2.2, publiées le même jour, étaient des versions
de test de cette correction (même contenu, seul le numéro change).

### Mises à jour

- **Le bouton « Installer maintenant » est de nouveau visible** : la
  bannière « Nouvelle version disponible » s'affichait sous la zone de
  travail et n'obtenait aucune place dès que la fenêtre était plus petite
  que l'écran d'un grand moniteur (cas de tout ordinateur portable). La
  mise à jour était détectée (message en barre d'état) mais impossible à
  lancer depuis l'application. Elle s'affiche désormais toujours au-dessus
  de la barre d'état ; même correction pour la bannière « Redémarrer
  maintenant ».
- **Vérification automatique au démarrage fiabilisée** : elle souffrait du
  même défaut d'affichage, et le résultat de la vérification réseau n'est
  plus remis à l'interface depuis le thread de fond (relevé sur la boucle
  Tk à la place).

## 4.2.0 — 2026-12-13 (Délai, pré-remplissage de l'import .rgp)

### Préconisation

- **« Urgence » devient « Délai »** dans l'onglet Diagnostic (libellé,
  filtre de la liste d'arbres, gestion des délais personnalisés) et dans
  tous les livrables : fiche PDF (« Délai : »), colonne « Délai » de la
  synthèse de mission (XLSX, ODS, CSV), avertissements de mission.
  Traductions anglaise (« Timeframe ») et italienne (« Tempistica »).
  Les fichiers de mission ne changent pas : les anciennes missions se
  rouvrent telles quelles.
- **Validité du suivi encadrée comme le délai** : sur la fiche PDF et dans
  la synthèse XLSX/ODS, la validité du suivi a désormais le même encadré
  neutre que le délai d'intervention (seul le délai l'avait).

### Import des mesures IML (.rgp)

- **Dialogue pré-rempli** : hauteur de mesure (« 5 cm », « 1 m » convertie en
  cm), direction (« 345 grade »), essence et Ø sont lus dans les champs de
  PD-Tools Pro et restent modifiables. Une direction écrite sans unité fait
  demander l'unité ; une direction écrite avec son unité ne la redemande pas.
  Une direction hors des 16 est **pré-sélectionnée sur la plus proche**,
  l'arrondi est signalé (« arrondi de 5 gr ») et reste modifiable.
- **Ø local par sondage** : le diamètre de chaque sondage, mesuré dans son
  axe (sur écorce), devient le Ø local de sa direction au lieu de
  retomber sur le premier diamètre de l'arbre. Le Ø général proposé est la
  médiane de ceux des sondages. La PRBS n'est jamais retouchée.
- **Essence** reprise du fichier pour un arbre créé ; l'essence d'un arbre
  déjà présent dans la mission est conservée (écart signalé).
- **La mesure de l'outil fait foi** : un forage traversant (profil terminé
  par « Écorce ») mesure lui-même le diamètre le long de son axe ; si le Ø
  saisi dans PD-Tools Pro diffère, la mesure de l'outil est retenue
  (52 P4 : 26,4 cm au lieu de 30) et l'écart de 1 cm ou plus est signalé
  dans la ligne (« Ø mesuré par l'outil »).
- **Zones reconstituées bornées au contour** : le bois dégradé extrapolé
  entre deux sondages ne sort plus de l'arbre quand les rayons locaux
  diffèrent (arbre 57).
- **Ø local valable sur tout l'axe** : un diamètre mesuré dans l'axe d'un
  sondage écarte le rayon de la moitié de l'écart à **chaque** extrémité
  (arbre de 80 cm, Ø local de 82 cm au N : +1 cm au N et +1 cm au S).
  Une direction opposée qui porte son propre Ø local garde sa valeur.
  Dessin, reconstitution, t/R, exports et grille Sondages suivent (la PRBS
  n'est jamais retouchée) ; l'ordre d'import des sondages n'a plus
  d'effet sur la PRBS convertie. Les missions déjà saisies avec des Ø
  locaux sont redessinées avec cette règle.
- **Sondages de référence « PREF » / « PREF2 »** (ex. « 57 PREF ») reconnus
  et écartés comme les « REF », au lieu d'un nom non conforme.

### Réglages

- **Changer la langue, la taille du texte ou le contraste ne fait plus
  rien perdre** : « Redémarrer maintenant » relance l'application et
  rouvre la mission en cours, au même arbre, sans question — avec ou sans
  modifications non enregistrées (elles restent signalées comme telles).
  Si la mission ne peut pas être sauvegardée avant la relance, le
  redémarrage est annulé.

## 4.1.0 — 2026-12-12 (import des mesures du pénétromètre IML)

### Diagnostic

- **Diagnostic fiable à partir de 4 directions sondées** (au lieu de 3) :
  sous ce seuil, t/R minimal et classe restent masqués dans l'app et les
  livrables, l'arbre est « ◐ en cours » dans la liste.

### Import des mesures IML (.rgp)

- **Fichier → Importer des sondages (.rgp)** : lecture des mesures analysées
  dans PD-Tools Pro (pénétromètre IML) ; mesures de référence, sans analyse
  ou en double écartées.
- **Dialogue de vérification avant écriture**, par arbre : unité des
  directions (grades ou degrés, toujours demandée), direction ramenée sur
  l'une des 16, nom suspect à corriger, diamètre **sur écorce**. Un arbre
  dont les sondages ne sont pas dans un même plan (écart de hauteur ≥ 5 cm)
  n'est pas importé.
- **Règles de conversion** : écorce lue dans le profil ; PRBS = paroi saine
  externe jusqu'à la première altération (les îlots sains intérieurs sont
  dessinés mais pas comptés) ; bois dégradé dès l'écorce = dégradation
  externe limitée à cette direction.
- **Profil conservé** dans le sondage (oublié si la PRBS est retapée) et
  dessiné le long de la direction, en couleur par tronçon (écorce, bois
  sain, bois dégradé, cavité), avec la case « Détail des sondages
  importés » pour revenir à la flèche classique.
- **Section reconstituée entre les sondages** (détail coché) : bois dégradé
  et cavité distincts, interpolés linéairement ; partie non mesurée hachurée
  quand un forage n'atteint pas le cœur ; un forage qui traverse la moelle
  renseigne la direction opposée. Dessin seulement : le diagnostic n'en
  dépend pas.
- **Sondage non concluant** : un forage arrêté dans le bois sain avant le
  centre n'est classé Vert que si la paroi forée atteint déjà le seuil vert ;
  sinon il n'est ni classé ni compté dans les 4 sondages, et c'est signalé
  dans l'onglet Diagnostic, la fiche et les exports.
- Les missions sans import s'enregistrent et se dessinent comme avant.
- **Guide de démarrage** : nouvelle page 3 sur l'import des mesures IML
  (dialogue, blocages, dessin, sondage non concluant).

### Corrections

- Fiche PDF : le message « diagnostic indisponible » citait encore
  « 2 directions sondées » au lieu du seuil de fiabilité.

## 4.0.0 — 2026-12-06 (suivi dans le temps, onglet Contreforts retiré)

### Évolution entre deux relevés

- **Le dessin d'évolution suit les cases « Afficher sondages » et « Afficher
  les cernes »**, comme la section réelle (onglet Évolution, PDF, PNG/JPEG).
- **Bois sain en hausse = écart de mesure, compté comme stable.** Un recul de
  la dégradation est physiquement impossible : ce n'est plus une conclusion
  « à vérifier » (qui remplaçait la règle de la 3.9.0) mais un écart de mesure
  ou d'extrapolation, sans couleur d'alerte. Sur le dessin, la zone concernée
  est en gris hachuré.
- **Onglet et livrables allégés** : verdict sur une ligne, plus de paragraphe
  qui redit les tableaux ; les explications passent dans des aides repliables ;
  un recul impossible s'affiche « = » dans le tableau par direction.
- **Dessin plus lisible** : plus de pointillés ni d'anneau « bois formé
  depuis », légende limitée aux éléments réellement dessinés, lettres
  cardinales toujours entières (cadrage sur le plus grand Ø local), brin de
  cépée dessiné seul et centré.
- **PDF d'évolution** : page des dessins en paysage, référence / actuel /
  évolution côte à côte avec repères de couleur et flèches, état sous chaque
  date.

### Exports

- **Évolution en JPEG** (arbre courant), en plus du PDF et du PNG.
- **Évolution de toute la mission** : PDF en un seul fichier, ou PNG/JPEG avec
  un fichier par arbre suivi. Chaque arbre compare son dernier relevé archivé
  à l'état actuel ; les arbres sans historique sont ignorés.

### Saisie

- **Onglet Contreforts retiré.** C'était un dessin seul (aucun effet sur le
  diagnostic ni sur les tableaux), posé à la hauteur du sondage alors qu'un
  empattement est à la base du tronc. La forme réelle de la section se saisit
  avec le **Ø local** de chaque direction (grille Sondages).
- Missions existantes : leurs contreforts sont recopiés en texte à la fin du
  **commentaire de l'arbre** à l'ouverture (direction, saillie, largeur,
  commentaire). Ils ne sont pas convertis en Ø local, qui changerait le t/R
  et la classe des arbres déjà expertisés. Format de fichier inchangé (v4).
- **« Nouvelle mission » conserve les infos déjà saisies** (mission, adresse,
  client, opérateur, date) tant qu'aucun fichier n'est ouvert, et ne demande
  plus de confirmation s'il n'y a aucun arbre à perdre. Une mission ouverte
  depuis un fichier repart toujours de champs vierges.

## 3.9.0 — 2026-12-04 (comparaison ré-inspection)

- **Mise à jour silencieuse depuis l'app** (Windows) : bouton « Installer
  maintenant » sur la bannière de mise à jour — télécharge l'installeur de
  la dernière release GitHub (ou le localise dans le dossier partagé du
  cabinet), vérifie son empreinte SHA256, l'installe en silencieux et
  relance l'app (déjà publié en 3.8.1, embarqué ici aussi).
- **La croissance ne masque plus la progression** : le verdict porte sur
  l'avancée de la dégradation, mesurée par rapport au centre du tronc
  (altération interne et fond des dégradations externes). Le t/R minimal reste
  indiqué à part. Auparavant, une cavité qui grandissait moins vite que le
  tronc pouvait être annoncée « amélioration ».
- Seules les directions **sondées aux deux dates** concluent sur l'altération
  interne. Aucune tolérance de mesure n'est appliquée.
- Un bois dégradé qui redevient sain est signalé **« à vérifier »** ; une
  dégradation externe **recouverte** par du bois neuf est un progrès.
- **Hauteurs de sondage différentes : aucune conclusion.**
- PRBS identique malgré un diamètre différent : signalée (valeur re-mesurée ?).
- Format de mission **v4** : identifiants stables des arbres et des brins
  (les brins d'une cépée ne sont plus confondus après une suppression) et
  historique des relevés dans le fichier.
- **Comparaison → Nouvelle campagne…** : archive le relevé actuel ; tout reste
  prérempli. Les sondages repris sont grisés « à confirmer » (retaper, Entrée
  ou clic) et ne comptent pas dans la comparaison avant validation.
- **Comparaison → Importer un relevé antérieur…** : rattache une ancienne
  mission, avec validation de la correspondance des arbres.
- Onglet Sondages : colonne « Préc. / écart » et rappel du relevé précédent.
- Nouvel onglet **Évolution** à la place de la fenêtre de comparaison : choix
  des deux dates, dégradation et état séparés, détail par direction,
  chronologie, photos. Dessin **Actuel | Précédent | Évolution** (bois neuf,
  ancienne cavité en tireté, sans cernes).
- Liste d'arbres : repère ▲ et filtre « Dégradation en progression ».
- **Supprimés** : « Faire une comparaison (ré-inspection) » et la référence
  chargée le temps de la session. Ouvrir la mission puis « Nouvelle
  campagne » ; pour une ancienne mission, « Importer un relevé antérieur ».
- Dégradations externes : case **« Recouverte »**. Un cal est dessiné
  par-dessus la plaie, qui garde sa zone et sa profondeur (bois perdu
  inchangé). L'épaisseur du cal n'est pas saisie.
- **Export refusé** tant qu'un sondage repris n'a pas été actualisé.
- **PDF d'évolution vectoriel**, dans le style de la fiche (A4 portrait, deux
  pages par brin plus les photos).
- Plaies recouvertes mentionnées sur la fiche, les tableaux PRBS et le PDF
  d'évolution.
- Case **« Afficher les cernes »** (écran, dessins et PDF).
- Grille des sondages : défilement horizontal (Maj + molette).
- Dessin d'évolution : une plaie externe inchangée sur un tronc qui a grossi
  n'apparaît plus comme aggravée.

## 3.8.0 — 2026-11-23 (saisie terrain et exports)

### Saisie « terrain » : diamètre sur écorce, écorce locale

- **Diamètre saisi SUR écorce** (onglet Identification et Ø local de l'onglet
  Sondages) : c'est ce que l'on lit au ruban sur le terrain. Le Ø sous écorce
  et le rayon du bois sont déduits (`Ø sur − 2 × épaisseur d'écorce`). Le
  fichier et le diagnostic restent **sous écorce** (aucune migration).
- **Changer l'épaisseur d'écorce garde la mesure de terrain** : le Ø sur
  écorce ne bouge pas, le bois sous l'écorce est recalculé (PRBS préservée).
  Une épaisseur qui ne laisserait plus de bois est refusée et signalée.
- **Épaisseur d'écorce locale par direction** (colonne « Ép. écorce (cm) » de
  l'onglet Sondages, `Brin.epaisseurs_ecorce_locales`) : vide = épaisseur
  générale. Prise en compte par le dessin (Tk, PNG, PDF, comparaison, cépées)
  et par le diagnostic (bois perdu d'une dégradation = profondeur − écorce
  de SA direction). Sans valeur locale, rendu et calculs strictement inchangés.
- Colonne Commentaire de la grille Sondages raccourcie pour faire de la place.

### Menu Export par type d'export

- Le menu **Export** liste des **types** (Fiche d'expertise, Dessin de la
  section, Tableau PRBS, Sondages de la mission, Synthèse de la mission,
  Comparaison) au lieu de blocs par format : plus de doublons. Un clic ouvre un
  dialogue unique (portée arbre/mission + format), omis quand il n'y a rien à
  choisir ; le dernier choix est mémorisé pour la session.
- Registre pur `export_registry.py` : ajouter un format = une ligne.
- **Tableau PRBS** : export **ODS** (LibreOffice/OpenOffice, écrit sans
  dépendance : `ods_writer.py`) en plus du XLSX et du HTML, et export de
  **toute la mission en un seul fichier** : XLSX/ODS = une feuille par arbre
  (« Arbre 12 », noms valides et uniques) précédée d'une feuille « Synthèse » ;
  HTML = une page avec sommaire et une section par arbre. Chaque tableau est
  celui de l'export d'un seul arbre (mêmes fonctions de remplissage). La
  **Synthèse de la mission** s'exporte aussi en ODS.
- **Dessin de la section** : export **JPEG** (qualité 95) en plus du PNG, et
  export de **tous les dessins de la mission** d'un coup : un fichier par
  arbre (`arbre_<n°>.png|jpg`) dans un dossier choisi, avec barre de
  progression annulable. N° identiques ou caractères interdits gérés (suffixe
  `_2`, assainissement) ; confirmation avant d'écraser des fichiers existants.

## 3.7.0 — 2026-11-11 (mise en service interne)

### Distribution et mises à jour

- **Dossier des mises à jour** (Aide → Dossier des mises à jour…) : le dépôt
  GitHub étant privé, la vérification peut chercher les installeurs
  `Penetrometre-X.Y.Z-Setup.exe` dans un dossier partagé du cabinet
  (`update_checker.check_for_update_folder`, réglage de poste
  `update_folder`). Dossier vide = releases GitHub (comportement historique).
  La bannière « Nouvelle version » ouvre alors le dossier.
- **Profil du cabinet au premier lancement** (`profil_cabinet.py`,
  `assets/profil_cabinet/profil.json`) : nom du cabinet (Silvavenir) et logo
  pré-réglés sur chaque poste, une seule fois, sans jamais écraser un réglage
  existant. Peut aussi porter un barème et le dossier des mises à jour.
- **Garde-fou anti-écrasement multi-poste** : à l'enregistrement, si le
  fichier a changé sur le disque depuis son ouverture (autre poste sur un
  dossier partagé), le logiciel propose d'écraser (l'autre version est
  d'abord sauvegardée), d'enregistrer sous un autre nom, ou d'annuler
  (`persistence.file_stamp`, `FichierMixin._confirmer_ecrasement`).
- **Guide d'installation Windows** : `docs/installation_windows.md`.
- **Icône Windows nette** : le `.ico` ne contenait que la taille 16×16
  (Pillow ignore `append_images` pour l'ICO) et la source n'avait que 62×100 px
  → raccourci pixélisé. `build/build_icons.py` part maintenant de 256 px
  (7 tailles : 16 → 256) et `assets/Icone.png` est régénérée en 1024×1024
  (`build/tools/regenerer_icone.py`, source conservée dans
  `assets/Icone_source_62x100.png`).
- **PDF de comparaison : photos embarquées** : le dossier de la mission était
  figé à la sélection des arbres ; une mission enregistrée ensuite (depuis la
  fenêtre de comparaison) faisait ignorer les photos. L'en-tête d'export est
  recalculé à l'export.
- **CI Windows** : test de démarrage de l'installeur (installation
  silencieuse, lancement, contrôle du journal) ; la release ne dépend plus
  que du build Windows (macOS/Linux restent disponibles en lancement manuel).

### Unité des angles (grades / degrés)

- **Affichage → Unité des angles** : grades (défaut) ou degrés, réglage de
  poste. Le modèle, les fichiers et le diagnostic restent en grades (25 gr =
  22,5°). Source unique `angle_units.py` ; bascule à chaud des grilles
  Sondages/Contreforts/Dégradations ; dialogues, diagnostic et exports (PDF,
  XLSX, HTML, CSV, synthèse, comparaison) suivent l'unité. Tests :
  `tests/test_angle_units.py`.

### Fiche PDF et comparaison

- **Fiche d'examen approfondis** : nouveau titre « Fiche d'examen approfondis
  — Pénétromètre » ; le nom de la mission n'apparaît plus (fiche et page
  photos) ; pied de page = seuils **vert / orange / rouge du seul groupe de
  l'arbre**, sans nom de groupe ni port (`bareme.description_seuils_arbre`).
- **PDF de comparaison aligné sur la fiche** : même bandeau (logo du cabinet,
  adresse, client, date, opérateur) et même pied de page (barème de l'arbre,
  cabinet, date d'édition) ; ligne « PRBS moyenne » retirée du tableau (PDF et
  fenêtre) ; légende « bois sain perdu depuis la référence » déplacée en bas à
  gauche (elle chevauchait la lettre cardinale S).
- **Verdict de comparaison = perte / gain / stable sur le t/R minimal**, et
  non plus sur la seule classe (deux arbres d'une même classe n'ont pas le
  même t/R) ; stable = même t/R au dixième de pour cent ; la classe est citée
  en complément.
- **Photos de comparaison** : la fenêtre de comparaison permet d'ajouter des
  photos de la référence et du diagnostic actuel (`Arbre.photos_comparaison_ref`
  / `_cur`, champs optionnels — fichiers antérieurs inchangés) ; elles forment
  une page « Photos » du PDF (en-tête de la page photos de la fiche, 4 photos
  par colonne, séparation entre les deux états).


### Identité visuelle

- **Le logiciel devient « Pénétromètre Silvavenir »** (changement de nom) : titres
  de fenêtre, en-tête, À propos, activation, fiche PDF, exports, guide,
  installeur, traductions. Identifiants techniques renommés (aucune clé
  n'avait été émise) : `SILVAVENIR_LICENSE_KEY`, `~/.silvavenir-keys/`
  (ex-`~/.penetrometre-keys/`, à déplacer à la main sur un autre poste),
  identifiant de bundle macOS `fr.edwincolinet.penetrometre`, skill
  `run-penetrometre`. `AppId` de l'installeur (GUID) inchangé. `LICENSE` :
  l'auteur reste Edwin Colinet. Garde-fou : `tests/test_branding.py`.
- **Charte graphique SILVAVENIR** (dossier `design system SILVAVENIR/`) :
  palette (orange de marque, vert forêt, neutres Papier/Encre), bouton
  d'action principale orange, bandeau blanc à filet orange, familles de
  polices Jost/Source Sans 3 (ou Century Gothic/Segoe UI) quand installées,
  fiche PDF, exports XLSX/HTML et comparaison. Goldens PIL/Tk régénérés
  (couleur d'encre `#404040`). `COULEUR_CLASSE` (Vert/Orange/Rouge)
  inchangée volontairement.
- **Polices de la charte embarquées** pour la fiche PDF et les rendus PIL
  (Jost 700 en titres, Source Sans 3 en corps, licence OFL) à la place de
  DejaVu ; ⚠ remplacé par ▲ dans ces rendus. Dessin de section : titres et
  cardinales dans la famille « titres » résolue.
- **Pastilles d'urgence neutres** (fiche PDF et XLSX de synthèse) : la
  charte réserve la couleur à la gravité du diagnostic.
- Boutons désactivés au gris de la charte, infobulles sur fond Sous-couche,
  « n° » suivi d'une espace insécable.

### Diagnostic

- **Classe de risque sur le t/R minimal** (et non plus sur le t/R moyen) :
  en biomécanique, la rupture d'un tronc creux part de la paroi la plus
  mince ; une moyenne pouvait classer « Vert » un arbre quasi rompu en un
  point. `DiagnosticSnapshot.tR_moyen` et `MissionSynthesisRow.tR_moyen_pct`
  sont supprimés ; `diagnostic_global` renvoie `(tR_min, classe)`. Fiche
  PDF, exports XLSX/HTML/CSV, synthèse mission et comparaison de missions
  publient désormais le t/R minimal. Les libellés « Classe globale »
  deviennent « Classe (t/R minimal) » / « Classe (pire brin) » (cépée).
  **Attention** : les seuils Vert/Orange/Rouge par défaut n'ont pas été
  modifiés ; appliqués à un minimum ils sont plus sévères — à revalider.

### Sécurité

- **Chemins de photos confinés** (`photo_paths.py`, nouveau module pur) : un
  `.json` de mission reçu d'un tiers ne peut plus faire ouvrir ni embarquer
  un fichier arbitraire du poste. Whitelist d'extensions, chemins relatifs
  jailés dans le dossier de la mission (`..` et symlinks sortants
  neutralisés), chemins absolus tolérés pour compat mais signalés. La
  visionneuse système ne reçoit un fichier qu'après vérification qu'il est
  **réellement décodable comme image** (un `.desktop` renommé `.png` était
  exécuté par `xdg-open`). Le motif de refus est affiché sur la vignette.
- **Licence durcie** (`license.py`) : toutes les décisions de date passent
  par `today_effectif()`, plancherée par un repère monotone
  (`~/.penetrometre/state.json`) — reculer l'horloge ne ressuscite plus une
  licence expirée ni un essai consommé ; une licence est refusée avant sa
  date d'émission (signée) ; la date de début d'essai est écrite en double
  pour qu'un `rm trial.json` ne rende pas 30 jours ; **le bouton « Essai
  gratuit » ne réapparaît plus après expiration** (`essai_deja_consomme()`,
  là où `get_trial_info()` renvoyait `None` aussi bien pour « jamais
  démarré » que pour « terminé » — un essai relançable indéfiniment depuis
  l'UI). `license.key`, `trial.json` et `state.json` en 0600, dossier 0700
  — **y compris sur les installations existantes** :
  `durcir_config_existante()` tourne à chaque démarrage et resserre ce qui
  est trop permissif. Une licence déjà installée n'étant jamais réécrite,
  elle serait autrement restée lisible par tous les comptes du poste.
- **Émission de licences** : `--machine-id` devient **requis**
  (`--any-machine` pour y renoncer sciemment) — une clé non liée valait
  pour un nombre illimité de postes. La clé privée vit désormais hors du
  dépôt (`~/.silvavenir-keys/`, ou `$SILVAVENIR_LICENSE_KEY`), `keygen` refuse
  d'écrire dans un dépôt git, et le hook `pre-push` bloque tout fichier de
  clé suivi par git.
- **Journal sans données personnelles** : l'email du titulaire est masqué
  (`license.masquer_email`) et les chemins de fichiers réduits au nom —
  le log est explicitement destiné à être envoyé au support.
- **URL de mise à jour validée** (`update_checker.url_de_release_sure`) :
  `html_url` vient d'une réponse HTTP distante et finissait dans
  `webbrowser.open` sans contrôle de schéma ni d'hôte.
- **CI** : actions épinglées par SHA de commit (dont l'action tierce
  `softprops/action-gh-release`, dans le job qui porte `contents: write` et
  les secrets de signature) + `permissions: contents: read` par défaut.

### Performance

- **Export PDF de mission non bloquant** : fenêtre de progression avec
  **Annuler** (`dialogs.ProgressDialog`) et boucle qui rend la main à Tk
  entre chaque fiche. Une mission de 300 arbres gelait la fenêtre ~20 s,
  jusqu'à la faire déclarer « ne répond pas » par l'OS. L'écriture du
  fichier n'a lieu qu'une fois **toutes** les fiches produites : une
  annulation ne laisse aucun PDF partiel.
- **Rendu PIL 2,5× plus rapide** : les objets police sont mémorisés
  (`pil_render._pil_font`, `lru_cache`). Chaque `d.text(...)` rouvrait le
  `.ttf` et repartait d'un cache de glyphes vide ; le halo des lettres
  cardinales tire 24 tracés par lettre. Fiche PDF : 130 → 63 ms par arbre.
  Goldens PIL byte-identiques.
- **Liste d'arbres** : `_arbre_etat` (donc `genet_diagnostic`) n'est plus
  calculé deux fois par arbre quand un filtre de risque est actif — ~60 →
  ~30 ms par frappe dans le champ de recherche sur 300 arbres.
- **Redimensionnement débouncé** : `SectionCanvas` regroupe ses
  `<Configure>` (80 ms) au lieu de se redessiner intégralement à chaque
  pixel de glissement d'une poignée de la `PanedWindow`.

### Fiabilité du livrable

- **Barème tracé dans les livrables** : les seuils Vert/Orange/Rouge sont un
  réglage de poste ; rien n'indiquait lesquels avaient produit une classe.
  Ils sont désormais enregistrés dans la mission (`Chantier.bareme_seuils`)
  et cités en pied de fiche PDF, dans les exports XLSX/HTML et en tête des
  CSV. Ouvrir une mission n'applique **pas** son barème (ce serait
  reconfigurer le poste) : l'écart est signalé en barre d'état.
- **CSV des sondages : les cépées ne sont plus tronquées.**
  `export_csv_mission` bouclait sur `Arbre.sondages`, propriété-relais vers
  `brins[0]` : les sondages des brins b, c… disparaissaient du fichier sans
  le moindre signal. L'export itère les brins et ajoute une colonne
  « Brin » (vide en mono-caule).
- **Rectangle blanc dans l'écorce à rayon variable** : peindre un anneau
  (écorce, contreforts) comme un seul polygone « contour externe + interne
  inversé » refermait la forme via deux jointures à des angles légèrement
  différents au lieu du même angle aller-retour, laissant un fin coin non
  rempli — toujours au Nord, visible dès qu'un diamètre local ou un
  contrefort était modifié. Nouveau helper `geometry.ring_polygon_points`
  (technique du trou de serrure correcte), utilisé dans les deux renderers
  (Tk + PIL).
- **Éditeur de disposition de cépée : le chevauchement réel est enfin
  visible.** `dialogs.ask_cepee_layout` ne traçait que le contour du bois,
  jamais l'écorce : deux brins qui se chevauchaient une fois l'écorce
  comptée semblaient avoir un écart. L'éditeur trace maintenant l'anneau
  d'écorce et le rayon de détection au clic/glisser en tient compte.

### Fonctionnel — Commercialisation & distribution

- **Système de licence offline Ed25519** : activation par clé + identifiant
  machine (SHA-256[:12] de `/etc/machine-id` / `ioreg` / registre Windows).
  Dialog d'activation bloquant au démarrage (bundle uniquement, sauté en
  développement). `license.py` + `dialogs_license.py`.
- **Mode essai 30 jours** : bouton dans le dialog d'activation (caché si
  essai déjà démarré) ; bannière persistante dans l'app avec compte à rebours
  et lien vers l'activation. Fichier `~/.penetrometre/trial.json` (atomique).
- **Machine binding** : option `--machine-id` dans `gen_license.py` pour
  lier une clé à une machine précise. Sous-commande `machine-id` pour obtenir
  l'ID sans lancer l'app.
- **Guide de démarrage** : `docs/guide_demarrage.html` autonome (2 pages A4,
  CSS embarqué, bouton Imprimer). Accessible via **Aide → Guide de démarrage**.
- **Canal de support intégré** : **Aide → Contacter le support** → dialog
  avec email/Machine ID/version (boutons Copier), lien `mailto:` pré-rempli,
  accès direct au fichier de log. Contact : `e.colinet@silvavenir.fr`.
- **Barème t/R configurable par groupes de ports librement composés** :
  l'expert compose lui-même les groupes de ports partageant un seuil
  Vert/Orange/Rouge — un port individuel, ou plusieurs regroupés, au choix
  (`bareme.GroupeBareme`). Éditeur revu (**Réglages → Barème…**,
  `dialogs_settings.ask_bareme_settings`) : liste de groupes éditables +
  tableau d'assignation port → groupe où l'appartenance à un seul groupe
  est garantie par construction (boutons radio partageant une variable par
  port), jamais par validation a posteriori. La répartition d'origine
  (libre/semi-libre/délaissé vs architecturé/traumatique) reste la valeur
  par défaut. Persisté dans `~/.penetrometre/bareme.json` ; migration
  silencieuse de l'ancien format à 2 groupes fixes (postes et missions
  existants).
- **Vérification des mises à jour** : `update_checker.py` interroge l'API
  GitHub Releases au démarrage (timeout 2 s, best-effort). Désactivable via
  **Aide → Vérification automatique au démarrage**.
- **EULA & confidentialité** : `PRIVACY.md` + `EULA.txt` ; lien dans
  **Aide → À propos**.
- **Workflow de signature de code** (`.github/workflows/build.yml`) :
  support conditionnel `signtool.exe` (Windows) et `codesign` + `notarytool`
  (macOS) — actif si les secrets `CODESIGN_P12_BASE64` sont configurés.

### Fonctionnel — Internationalisation

- **i18n anglais + italien** : infrastructure `i18n.py` (`_("…")` wrapper
  gettext) + catalogues `translations/en.py` et `translations/it.py`.
  Couvre UI complète, exports PDF/XLSX, dialogues, labels d'état, aide.
  Sélecteur **Affichage → Langue** (redémarre l'app). Verrouillé par
  `test_i18n.I18nCompletenessTests`.

### Fonctionnel — Nouvelles fonctionnalités

- **Galerie photos par arbre** (`photo_gallery.py`) : onglet Identification,
  dossier compagnon `<mission>_photos/`, undo-able. Page photo optionnelle
  dans la fiche PDF (intégrée via `fiche_pdf.py`).
- **Modèles de mission** (`template_store.py`) : **Fichier → Nouveau depuis
  un modèle…** sauvegarde/charge un gabarit (méta, opérateur, barème)
  sans les arbres.
- **Profil opérateur** : historique des opérateurs récents (combobox
  pré-remplie), nom visible dans les exports PDF.
- **Import CSV terrain** : **Fichier → Importer des données CSV…** — dialog
  de mapping colonnes → champs modèle (N° arbre, rayon, sondages par grade).
- **Champs Client et Référence chantier** sur la mission (méta).
- **Filtres avancés dans la liste d'arbres** : filtre par échéance +
  complétude (en plus du filtre texte et classe de risque existants).
- **Checkliste de complétude avant export mission** : avertissement si des
  arbres sont incomplets ou sans préconisation.
- **Marquage sondage incertain** : flag par sondage, visible sur la grille.
- **Colonne Commentaire inline** dans la grille des sondages.
- **Dégradation externe par clic-glissé** : tracer un arc directement sur
  le canvas en maintenant le clic (sans ouvrir le dialog).
- **Raccourcis clavier découvrables** via tooltips sur les boutons principaux.
- **Écran de bienvenue** : panneau central au démarrage (pas de mission
  ouverte) avec affordances contreforts et raccourcis.
- **Sauvegardes glissantes** (`persistence.write_backup`) : copie horodatée
  à chaque enregistrement réussi (`~/.penetrometre/backups/`, 12 max/mission).
  **Fichier → Ouvrir le dossier des sauvegardes…**.
- **Infobulle de commentaire** au survol des sondages/dégradations/contreforts
  sur le canvas.
- **Diamètre local par direction** : un tronc n'est jamais parfaitement
  cylindrique. Colonne « Ø local (cm) » dans la grille Sondages,
  **indépendante de tout sondage** (utilisable même sans PRBS mesurée à
  cette direction — méplat repéré entre deux sondages sans mesure au
  résistographe supplémentaire). Interpolation lissée par cosinus entre
  directions mesurées voisines (contour naturel, jamais de dépassement des
  valeurs mesurées). Un Ø local ne peut jamais donner un rayon inférieur au
  bois sain déjà saisi sur la même ligne (relevé au minimum valide,
  signalé). A remplacé le tronc ovale à 2 axes (jusqu'à 16 points mesurés
  au lieu de 2).
- **En-tête de mission compacté** : Client/Opérateur/Date remontés sur la
  même ligne que Mission/Adresse (gain de place et de lisibilité).

### Interne / Architecture

- **Extraction de 2 mixins supplémentaires** : `app_layout.LayoutMixin`
  (construction de l'UI) + `app_reglages.ReglagesMixin` (préférences +
  mises à jour). `App` passe de 4 à **6 mixins**.
- **Undo scopé** : `capture_undo_snapshot()` produit un snapshot arbre seul
  `{"_type":"arbre","_idx":int,"_arbre":Arbre}` (O(1)) au lieu d'un JSON
  complet du chantier. `push_undo_snapshot()` + `set_live_tip()` idempotent.
- **Cache `_etat_cache`** : `dict[int, tuple[str, str, str]]` keyed by
  `id(arbre)` évite les doublons de `genet_diagnostic()` entre
  `_refresh_tree_arbres` et `_update_etat_footer`.
- **mypy propre sur 40 fichiers** (exit 0, `python_version = 3.10`).
  Stubs PIL via `[mypy-PIL.*] ignore_missing_imports = True`.
- Retrait de toutes les références à "Silvavenir" (projet personnel d'Edwin
  Colinet — contact `e.colinet@silvavenir.fr`).

## 3.6.0

### Fonctionnel (accessibilité & ergonomie)

- **Taille du texte réglable** (menu **Affichage → Taille du texte** :
  Petit / Normal / Grand / Très grand). Agrandit tout le texte de
  l'interface pour rester lisible sur écran HiDPI ou laptop de terrain
  en plein soleil. Réglage persisté dans `~/.penetrometre/settings.json`
  (`app_settings.SettingsStore`, pur). Implémenté en multipliant la
  taille des polices (`ui_fonts`) — `tk scaling` s'avérant inopérant sur
  plusieurs builds Tk/Linux. Appliqué à chaud ; un redémarrage garantit
  une mise à jour complète. Le dessin de section n'est pas affecté.
- **Progression visible dans les onglets** : les onglets de l'étape sont
  préfixés d'un glyphe d'avancement (`○` à faire · `◐` en cours · `●`
  prêt) — Identification, Sondages, Diagnostic. Le notebook transmet
  désormais le sens du protocole (identifier → sonder → diagnostiquer),
  avec le même vocabulaire de formes que les pastilles de la liste
  d'arbres (lisible en daltonisme).

### Interne

- `app_settings.py` et `ui_fonts.py` (sections mypy strictes) ; tests
  `TestSettingsStore` (défaut, persistance, bornage, JSON corrompu),
  `TestUiFonts` (mise à l'échelle, identité à 1.0) et test de
  progression des onglets (`_refresh_tab_progress`). Total : 221 tests.

## 3.5.0

### Fonctionnel (accessibilité & lisibilité)

- **Pastilles d'état à glyphes distincts** : la liste d'arbres utilise
  désormais `○` (vide) · `◐` (partiel) · `●` (fiable) au lieu d'un `●`
  unique coloré. La **forme** porte la complétude → lisible même en cas
  de daltonisme rouge-vert (fréquent chez les opérateurs) ; la couleur
  ne fait que renforcer.
- **Classe de risque dans la liste d'arbres** : dès qu'un arbre est
  fiable (≥3 sondages), la couleur de son `●` encode la **classe globale
  Pénétromètre Silvavenir** (vert/orange/rouge) — on repère les arbres à risque d'un
  coup d'œil sans ouvrir l'onglet Diagnostic.
- **Contraste du texte secondaire** : `COLOR_MUTED` assombri
  (`#6E7B73` → `#55605A`) pour repasser au-dessus du seuil WCAG AA
  (≈6.5:1 sur blanc). Les libellés d'aide ⓘ en 9 px et les labels
  d'échelle du dessin (Tk + exports PNG/PDF) deviennent lisibles sur un
  laptop de terrain en plein jour. Golden-tests Tk régénérés
  (changement de couleur uniquement).

- **Aide contextuelle repliable** : les libellés d'aide ⓘ qui restaient
  affichés en permanence (identification, sondages, canevas) passent
  derrière un en-tête cliquable « ⓘ Aide ▸ » — repliés par défaut (écran
  désencombré pour l'opérateur expérimenté), dépliables d'un clic à la
  première utilisation. Nouveau widget réutilisable `AideRepliable`
  (`aide_repliable.py`).

### Interne

- `_arbre_diag_fiable(a)` extrait pour le compteur du footer (≥3
  sondages) ; `_arbre_etat` consulte `repartition_classes` pour la
  couleur de classe. Tests `_arbre_etat` étendus (glyphes + classe).
- `aide_repliable.py` + tests `TestAideRepliable` (replié par défaut,
  toggle). Total : 212 tests.

## 3.4.0

### Fonctionnel

- **Export XLSX (tableau d'un arbre)** aligné cellule pour cellule sur la
  fiche de référence du cabinet : 3ᵉ entrée de légende pour le glyphe
  « — » (« Non renseignée/pas d'altération »), légende des classes
  « Classe verte/orange/rouge » colorée sous le pied, et légende collée
  au tableau (sans ligne vide). Données et calculs inchangés (déjà
  conformes). Verrouillé par `test_legendes_calquees_sur_la_fiche_du_cabinet`.

### Interne (pas de changement fonctionnel)

- **Découpage de la classe `App`** (`penetrometre.py` : ~1370 → ~940 l.)
  par responsabilité, pour contenir la croissance du fichier
  d'orchestration :
  - `app_arbres.ArbreListMixin` — panneau « Arbres de la mission »
    (filtre, pastilles d'état, navigation clavier, CRUD).
  - `app_recovery.RecoveryMixin` — autosave anti-crash + récupération
    de session (détient aussi `_RECOVERY_PATH` / `_AUTOSAVE_INTERVAL_MS`).
  - `app_export_actions.ExportActionsMixin` — les `action_export_*`.
  - `app_recent.RecentFilesStore` — historique des fichiers récents
    (composition, module pur testable sans Tk).
- **Tests** : +27 (`tests/test_app.py`) couvrant `RecentFilesStore`,
  `_arbre_etat` et les mixins de `App` en headless. Total : 209.
- mypy : nouveaux modules typés et ajoutés à la liste curée
  (`app_recent` strict ; mixins Tk au régime souple des panes).

## ≤ 3.3.0

Historique antérieur non formalisé (cf. `git log`). Jalons notables :
filtre de recherche d'arbres, ajout en série (hériter du précédent),
synthèse mission / hiérarchisation du risque, autosave anti-crash,
grille de saisie 16 directions, undo/redo, écriture atomique.
