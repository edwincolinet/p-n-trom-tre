"""
Modèle de données du Pénétromètre.

Dataclasses sérialisables qui forment le cœur métier de l'application :

- `Sondage`           — une mesure ponctuelle dans une direction.
- `DegradationExterne`— un arc d'écorce dégradée.
- `Arbre`             — un arbre avec ses sondages et ses dégradations.
                        Porte UNIQUEMENT les
                        mutateurs de cohérence (`set_rayon`,
                        `renumeroter_*`) et la propriété d'identité
                        (`display_name`).
- `Chantier`          — une mission qui regroupe plusieurs arbres.

Module sans dépendance externe (stdlib + `geometry`). Volontairement
isolé de Tkinter, de PIL et de la couche d'export, ce qui permet à la
suite de tests unittest de couvrir la logique sans embarquer l'UI.

Les **calculs de diagnostic** (extrapolation, PRBS par grade, ratio
t/R, répartition par classe, `DiagnosticSnapshot`, lignes de résumé
textuel) vivent dans `diagnostic.py` sous forme de fonctions pures
(non-méthodes). C'est délibéré : `Arbre` redevient une dataclass de
données pure, et les renderers/exports consomment les calculs via
`from diagnostic import …` plutôt que via une méthode sur l'objet.

La persistance JSON (chargement, sauvegarde, migration de format) vit
dans `persistence.py` pour garder le modèle métier focalisé sur ses
dataclasses.
"""

from __future__ import annotations

import copy
import math
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from geometry import GRADES

# Niveaux d'urgence d'intervention (préconisation par arbre). Ordonnés du
# plus urgent au moins urgent ; `""` (non listé) = non renseignée. Sert au
# combobox de l'onglet Diagnostic, au tri/couleur de la synthèse de mission
# et à la fiche PDF. `URGENCE_RANG` donne l'ordre de priorité (0 = plus
# urgent) pour trier la synthèse.
URGENCE_NIVEAUX = (
    "Immédiate",
    "< 6 mois",
    "< 1 an",
    "< 2 ans",
)
URGENCE_RANG = {niveau: i for i, niveau in enumerate(URGENCE_NIVEAUX)}


def nouvel_id() -> str:
    """Identifiant stable d'un arbre ou d'un brin : il suit la tige d'une
    campagne à l'autre, quels que soient son numéro, son libellé ou son
    rang dans la liste."""
    return uuid.uuid4().hex


# Natures d'un tronçon de profil de forage (mêmes valeurs que
# `import_rgp.NATURES`, testé) : l'ordre n'a pas de sens.
NATURE_ECORCE = "ecorce"
NATURE_SAIN = "sain"
NATURE_DEGRADE = "degrade"
NATURE_CAVITE = "cavite"
NATURE_NON_RECONNU = "non_reconnu"
NATURES_PROFIL = (NATURE_ECORCE, NATURE_SAIN, NATURE_DEGRADE,
                  NATURE_CAVITE, NATURE_NON_RECONNU)


@dataclass(frozen=True)
class SegmentProfil:
    """Un tronçon du profil mesuré le long du forage (cm depuis la surface
    de l'écorce, inclinaison non corrigée). Mesure brute conservée telle
    que l'opérateur l'a analysée : le diagnostic ne la lit pas."""
    debut_cm: float
    fin_cm: float
    nature: str
    libelle: str = ""   # texte de l'opérateur, tel quel

    def __post_init__(self) -> None:
        debut = max(0.0, float(self.debut_cm))
        fin = max(debut, float(self.fin_cm))
        object.__setattr__(self, "debut_cm", debut)
        object.__setattr__(self, "fin_cm", fin)
        if self.nature not in NATURES_PROFIL:
            object.__setattr__(self, "nature", NATURE_NON_RECONNU)
        object.__setattr__(self, "libelle", str(self.libelle or ""))

    @property
    def longueur_cm(self) -> float:
        return self.fin_cm - self.debut_cm


@dataclass
class Sondage:
    numero: int = 1
    grade: int = 0
    bois_sain_cm: float = 0.0
    bois_altere_cm: float = 0.0
    compartimentation: str = "non renseignée"
    commentaire: str = ""
    incertain: bool = False   # sondage douteux (angle, pression, accès)
    # Valeur reprise du relevé précédent, pas encore re-mesurée : elle ne
    # compte pas comme mesure dans la comparaison (cf. `evolution`).
    a_confirmer: bool = False
    # Profil complet importé (PD-Tools Pro, ajout 2026-12) : tronçons dans
    # l'ordre du forage + longueur forée + origine. Vide = saisie manuelle.
    # Conservé tel quel même si la PRBS est retouchée à la main : c'est la
    # trace de la mesure, pas une donnée de calcul.
    profil: List[SegmentProfil] = field(default_factory=list)
    profondeur_forage_cm: Optional[float] = None
    profil_source: str = ""

    def __post_init__(self) -> None:
        if self.grade not in GRADES:
            raise ValueError(
                f"grade={self.grade} invalide (attendu: multiple de 25, 0–375)")
        self.bois_sain_cm = max(0.0, float(self.bois_sain_cm))
        self.bois_altere_cm = max(0.0, float(self.bois_altere_cm))
        segs: List[SegmentProfil] = []
        for seg in self.profil:
            if isinstance(seg, dict):
                try:
                    seg = segment_profil_depuis_dict(seg)
                except (TypeError, ValueError):
                    continue   # tronçon illisible : ignoré, pas d'échec
            if isinstance(seg, SegmentProfil):
                segs.append(seg)
        self.profil = sorted(segs, key=lambda sg: (sg.debut_cm, sg.fin_cm))
        if self.profondeur_forage_cm is not None:
            self.profondeur_forage_cm = max(
                0.0, float(self.profondeur_forage_cm))
        self.profil_source = str(self.profil_source or "")

    @property
    def a_profil(self) -> bool:
        return bool(self.profil)

    def oublier_profil(self) -> None:
        """La PRBS a été retapée à la main avec une autre valeur : le profil
        importé ne décrit plus ce sondage (sinon le dessin le contredirait)."""
        self.profil = []
        self.profondeur_forage_cm = None
        self.profil_source = ""

    @property
    def prbs_cm(self) -> float:
        """Paroi Résiduelle de Bois Sain (alias métier de bois_sain_cm).

        Terme utilisé dans la méthode VTA de Claus Mattheck :
        épaisseur de bois sain mesurée par le résistographe entre
        l'écorce et la zone altérée.
        """
        return self.bois_sain_cm

    def ratio_tR_brut(self, rayon_cm: float) -> float:
        """Ratio t/R *brut* (Mattheck) : PRBS / Rayon, en valeur décimale 0-1.

        Brut = ne tient PAS compte de la dégradation externe qui peut
        couvrir la direction du sondage. Pour le diagnostic, utiliser
        plutôt `diagnostic.ratio_tR_par_grade(arbre)`, qui retranche la
        dégradation externe avant de calculer le ratio.

        Cette méthode reste exposée parce que l'export CSV conserve une
        colonne « t/R brut » (compat ré-analyses existantes) à côté de
        la colonne ajustée.
        """
        if rayon_cm <= 0:
            return 0.0
        return min(1.0, self.prbs_cm / rayon_cm)


def segment_profil_depuis_dict(d: Dict[str, Any]) -> SegmentProfil:
    """Relit un tronçon sérialisé (clés inconnues ignorées)."""
    return SegmentProfil(debut_cm=float(d.get("debut_cm", 0.0)),
                         fin_cm=float(d.get("fin_cm", 0.0)),
                         nature=str(d.get("nature", NATURE_NON_RECONNU)),
                         libelle=str(d.get("libelle", "")))


@dataclass
class DegradationExterne:
    """Dégradation visible sur l'écorce : arc continu défini par un grade
    de début et un grade de fin (sens horaire), avec une profondeur radiale
    en cm depuis l'écorce vers l'intérieur.

    Exemple : "dégradation entre 50 gr et 100 gr, profondeur 3 cm" =
    arc qui couvre les directions NE→E, sur 3 cm de profondeur.
    """
    numero: int = 1
    grade_debut: int = 0       # 0 à 375 gr (inclus)
    grade_fin: int = 25        # 0 à 375 gr (inclus), sens horaire
    profondeur_cm: float = 1.0 # épaisseur radiale depuis l'écorce
    commentaire: str = ""
    # Géométrie de la dégradation vis-à-vis de l'écorce. L'écorce n'est
    # JAMAIS du bois sain (le rayon est déjà sous écorce) — ce drapeau ne
    # règle PAS cela ; il décrit d'où part la dégradation :
    #   True  (défaut) = « comprend l'écorce » : la zone dégradée part de la
    #     surface extérieure (écorce visuellement dégradée). La part de
    #     profondeur dans la bande d'écorce ne consomme pas de bois →
    #     bois perdu = max(0, profondeur − épaisseur_écorce).
    #   False = « commence sous l'écorce » : l'écorce reste intacte, la
    #     dégradation part de la surface du bois → toute la profondeur est
    #     du bois perdu.
    # Pilote à la fois `profondeur_bois_cm` (diagnostic) et le rayon de
    # départ du dessin (`geometry.degradation_externe_outline`).
    comprend_ecorce: bool = True
    # Plaie refermée par un cal (bourrelet de recouvrement) posé PAR-DESSUS :
    # la plaie (zone, profondeur, bois perdu) reste inchangée. Compte comme
    # un progrès entre deux campagnes (cf. `evolution`).
    recouverte: bool = False
    # Dégradation limitée à UNE direction (créée par l'import d'un sondage
    # dégradé dès l'écorce) : elle ne couvre que `grade_debut` et se dessine
    # centrée dessus (± 12,5 gr). Un arc ordinaire de 25 gr va d'une
    # direction à la suivante et retirerait aussi la profondeur au sondage
    # voisin. False (défaut) ⟹ comportement historique inchangé.
    direction_unique: bool = False

    def __post_init__(self) -> None:
        if self.grade_debut not in GRADES:
            raise ValueError(
                f"grade_debut={self.grade_debut} invalide (multiple de 25, 0–375)")
        if self.grade_fin not in GRADES:
            raise ValueError(
                f"grade_fin={self.grade_fin} invalide (multiple de 25, 0–375)")
        self.profondeur_cm = max(0.0, float(self.profondeur_cm))
        self.comprend_ecorce = bool(self.comprend_ecorce)
        self.recouverte = bool(self.recouverte)
        self.direction_unique = bool(self.direction_unique)
        if self.direction_unique:
            self.grade_fin = self.grade_debut

    @property
    def debut_trace_grades(self) -> float:
        """Grade où commence le DESSIN de l'arc : `grade_debut`, ou
        12,5 gr avant pour une dégradation à direction unique (centrée)."""
        if self.direction_unique:
            return (self.grade_debut - 12.5) % 400
        return float(self.grade_debut)

    def arc_saisi(self, debut: int, fin: int) -> Tuple[int, int, bool]:
        """Arc qui résulte d'une saisie début/fin dans les grilles :
        ``(début, fin, direction_unique)``.

        Pour une dégradation à direction unique, changer le seul début la
        **déplace** (la fin suit) ; choisir une fin différente du début en
        fait un arc ordinaire. Un arc ordinaire reste ordinaire."""
        if self.direction_unique:
            if fin == self.grade_fin and debut != self.grade_debut:
                fin = debut
            if fin == debut:
                return debut, debut, True
        return debut, fin, False

    def profondeur_bois_cm(self, epaisseur_ecorce_cm: float = 0.0) -> float:
        """Profondeur qui consomme effectivement du **bois sain** (cm).

        Si `comprend_ecorce`, la profondeur est radiale depuis la surface
        extérieure : la bande d'écorce traversée ne réduit pas la PRBS
        (l'écorce n'est pas du bois) → on déduit son épaisseur. Sinon, la
        dégradation part de la surface du bois et toute la profondeur compte.
        Fonction pure (utilisée par le diagnostic)."""
        if self.comprend_ecorce:
            return max(0.0, self.profondeur_cm - max(0.0, epaisseur_ecorce_cm))
        return self.profondeur_cm

    def largeur_grades(self) -> int:
        """Étendue angulaire en grades (sens horaire), de 25 à 400."""
        d = (self.grade_fin - self.grade_debut) % 400
        # Si on a saisi début == fin, on considère que c'est un secteur
        # d'au moins 25 gr (la résolution minimale du dessin).
        return d if d > 0 else 25

    def largeur_cm(self, rayon_cm: float) -> float:
        """Largeur de l'arc en cm sur le périmètre (utile pour la saisie
        en cm). 1 grade = 360°/400 = 0.9° donc largeur = R × angle_rad."""
        if rayon_cm <= 0:
            return 0.0
        angle_rad = self.largeur_grades() * math.pi / 200.0
        return rayon_cm * angle_rad

    def couvre_grade(self, grade: int) -> bool:
        """Vrai si la dégradation couvre la direction donnée.

        Bornes incluses, arc parcouru dans le sens horaire avec wrap au
        grade 0. Un grade hors grille (non multiple de 25) renvoie
        toujours False — la grille n'a que 16 directions.
        """
        if grade not in GRADES:
            return False
        if self.direction_unique:
            return grade == self.grade_debut
        offset = (grade - self.grade_debut) % 400
        return offset <= self.largeur_grades()


def label_brin(index: int) -> str:
    """Libellé canonique du brin d'indice `index` : « a », « b », … puis
    le rang en clair au-delà de 26 brins.

    Source unique : `Arbre._relabel_brins` s'en sert pour étiqueter, et
    les exports pour **retrouver** un libellé quand `Brin.label` est vide.
    Le champ n'est peuplé que par `ajouter_brin`/`supprimer_brin` : une
    cépée reconstruite autrement (JSON édité à la main, fixture de test)
    a des labels vides, et afficher « ? » dans un livrable au lieu de la
    position réelle du brin n'aide personne.
    """
    return chr(ord("a") + index) if index < 26 else str(index + 1)


def degradations_chevauchements(
        existantes: Sequence[DegradationExterne],
        exclure: Optional[DegradationExterne],
        grade_debut: int,
        grade_fin: int,
        direction_unique: bool = False,
) -> List[Tuple[DegradationExterne, List[int]]]:
    """Dégradations existantes qui chevauchent l'arc candidat
    `grade_debut → grade_fin` (sens horaire), avec les grades partagés.

    Règle métier : les arcs ne doivent pas se chevaucher, mais deux arcs
    **mitoyens bout-à-bout** sont autorisés (la fin de l'un = le début de
    l'autre) — ces grades-frontières sont donc exclus du comptage.
    `exclure` permet d'ignorer la dégradation en cours d'édition.

    Renvoie une liste vide si l'arc candidat est valide. Partagé entre
    le dialogue `edit_degradation` et la saisie en place de l'onglet
    Dégradations (`pane_degradations`).
    """
    candidate = DegradationExterne(grade_debut=grade_debut,
                                   grade_fin=grade_fin,
                                   direction_unique=direction_unique)
    out: List[Tuple[DegradationExterne, List[int]]] = []
    for other in existantes:
        if other is exclure:
            continue
        # Une dégradation à direction unique se dessine centrée sur sa
        # direction : la toucher, même en bout d'arc, est un chevauchement.
        mitoyens = not (direction_unique or other.direction_unique)
        shared = [g for g in GRADES
                  if candidate.couvre_grade(g)
                  and other.couvre_grade(g)
                  and not (mitoyens and g == grade_debut
                           and g == other.grade_fin)
                  and not (mitoyens and g == grade_fin
                           and g == other.grade_debut)]
        if shared:
            out.append((other, shared))
    return out


def direction_opposee(grade: int) -> int:
    """Direction diamétralement opposée (+200 gr) d'un grade canonique."""
    return (int(grade) + 200) % 400


def _interp_cosinus(table: Dict[int, float], grade: float) -> float:
    """Valeur d'une table `grade canonique → valeur` en une direction
    quelconque : lecture exacte aux 16 grades, sinon interpolation lissée
    par cosinus entre les deux directions voisines (strictement bornée)."""
    g = grade % 400.0
    g_int = round(g)
    if abs(g - g_int) < 1e-9 and g_int % 25 == 0:
        return table[g_int % 400]
    g_lo = (int(g // 25) * 25) % 400
    g_hi = (g_lo + 25) % 400
    v_lo, v_hi = table[g_lo], table[g_hi]
    t = (g - g_lo) / 25.0
    t_lisse = (1.0 - math.cos(math.pi * t)) / 2.0
    return v_lo + (v_hi - v_lo) * t_lisse


@dataclass
class Brin:
    """Un brin (= un *ramet*) : une tige individuelle d'un arbre.

    Au sens de l'écologie des plantes clonales, un `Brin` est un **ramet** :
    une unité physiquement distincte et mécaniquement autonome. Un arbre
    ordinaire (mono-caule) est modélisé comme un genet (`Arbre`) ne portant
    qu'**un seul** brin ; une **cépée** porte plusieurs brins, chacun avec sa
    géométrie, sa cavité et sa position propres.

    Le brin porte donc tout ce qui est **physique et propre à la tige** :
    - sa géométrie (rayon, diamètre sous écorce, épaisseur d'écorce) ;
    - ses mesures (sondages, dégradations externes) ;
    - sa **position** `(pos_x_cm, pos_y_cm)` et son orientation
      (`rotation_grades`) dans le plan du genet — (0, 0) et 0° pour un
      brin unique, centré.

    Le genet (`Arbre`) porte l'identité partagée (n° d'inventaire, essence,
    port, hauteurs, longueur de mèche) — voir `Arbre`.

    Porte UNIQUEMENT les mutateurs de cohérence (`set_rayon`,
    `renumeroter_*`). Les **calculs** (PRBS par grade, t/R, classe) restent
    dans `diagnostic.py` sous forme de fonctions pures.
    """
    label: str = ""                  # libellé du brin ("a", "b", … ; "" = unique)
    pos_x_cm: float = 0.0            # position du centre dans le plan du genet
    pos_y_cm: float = 0.0            # (0, 0) pour un brin unique, centré)
    rotation_grades: int = 0        # rotation du repère local (réservé v2)
    rayon_tronc_cm: float = 20.0
    diametre_sous_ecorce_cm: float = 0.0
    epaisseur_ecorce_cm: float = 0.0  # épaisseur radiale de l'écorce, ajoutée
    # vers l'extérieur du tronc — purement visuel, n'intervient pas dans la
    # PRBS ni le diagnostic. 0 = pas d'épaisseur (trait fin classique).
    sondages: List[Sondage] = field(default_factory=list)
    degradations_externes: List[DegradationExterne] = field(
        default_factory=list)
    # Diamètres locaux sous écorce mesurés à certaines directions (grade →
    # diamètre cm), INDÉPENDANTS de tout sondage — une direction peut porter
    # un diamètre local sans PRBS mesurée là (p. ex. mesuré au pied à
    # coulisse pour capter un méplat entre deux sondages, sans multiplier
    # les mesures au résistographe). Fixe le rayon local de sa direction ;
    # une direction absente de la table retombe sur le rayon général
    # `rayon_tronc_cm`. Permet d'approcher la vraie forme du tronc (jamais
    # parfaitement cylindrique) sans ellipse globale — cf. `rayon_a_grade`.
    diametres_locaux: Dict[int, float] = field(default_factory=dict)
    # Épaisseur d'écorce LOCALE (grade → cm), mesurée à certaines directions
    # (l'écorce n'est jamais d'épaisseur uniforme). Une direction absente de
    # la table retombe sur `epaisseur_ecorce_cm` (valeur générale) ; une
    # valeur 0 est une mesure (« pas d'écorce ici »). Vide ⟹ comportement
    # historique strictement inchangé (écorce uniforme, goldens intacts).
    epaisseurs_ecorce_locales: Dict[int, float] = field(default_factory=dict)
    id: str = field(default_factory=nouvel_id, compare=False)

    def _rayon_locaux(self) -> Dict[int, float]:
        """Rayon local (cm) aux 16 `GRADES` canoniques.

        Un diamètre local est mesuré sur un **axe** : il écarte le rayon de
        la moitié de l'écart (par rapport au diamètre général) à CHAQUE
        extrémité — rayon = Ø/2 dans sa direction **et** dans la direction
        opposée (arbre de 80 cm, Ø local de 82 cm au N : +1 cm au N et +1 cm
        au S ; décision Edwin 2026-12-13). Une direction qui porte son propre
        Ø local garde sa valeur ; sinon elle retombe sur le rayon général
        `rayon_tronc_cm`."""
        table: Dict[int, float] = {}
        for g in GRADES:
            d = self.diametres_locaux.get(g, 0.0)
            if d <= 0:
                d = self.diametres_locaux.get(direction_opposee(g), 0.0)
            table[g] = d / 2.0 if d > 0 else self.rayon_tronc_cm
        return table

    @property
    def a_rayon_variable(self) -> bool:
        """Vrai si au moins une direction a un rayon local différent du rayon
        général (un sondage y porte un diamètre mesuré propre)."""
        return any(abs(r - self.rayon_tronc_cm) > 1e-9
                   for r in self._rayon_locaux().values())

    def rayon_a_grade(self, grade: float) -> float:
        """Rayon extérieur du bois (cm) dans la direction `grade`.

        Lecture exacte dans la table des 16 rayons locaux si `grade` est un
        grade canonique ; entre deux directions mesurées, **interpolation
        lissée par cosinus** (raccord à dérivée nulle à chaque direction
        mesurée — pas d'angle vif — tout en restant **strictement bornée**
        entre les deux valeurs voisines, jamais de dépassement contrairement
        à une spline) — utilisé pour le contour dessiné, échantillonné à des
        grades quelconques (`geometry.contour_polygon`)."""
        return _interp_cosinus(self._rayon_locaux(), grade)

    # --- Écorce : épaisseur générale + locale (par direction) -----------

    def _ep_exacte(self, grade: int) -> float:
        """Épaisseur d'écorce (cm) EN une direction canonique : la valeur
        locale si elle existe, sinon la valeur générale. Jamais négative."""
        return max(0.0, self.epaisseurs_ecorce_locales.get(
            grade, self.epaisseur_ecorce_cm))

    def _ecorce_locales(self) -> Dict[int, float]:
        """Épaisseur d'écorce (cm) aux 16 `GRADES` canoniques."""
        return {g: self._ep_exacte(g) for g in GRADES}

    @property
    def a_ecorce_variable(self) -> bool:
        """Vrai si au moins une direction porte une épaisseur d'écorce
        locale DIFFÉRENTE de l'épaisseur générale."""
        gen = max(0.0, self.epaisseur_ecorce_cm)
        return any(abs(e - gen) > 1e-9
                   for e in self._ecorce_locales().values())

    def ep_a_grade(self, grade: float) -> float:
        """Épaisseur d'écorce (cm) dans la direction `grade` — même
        interpolation lissée par cosinus que `rayon_a_grade`. Sans épaisseur
        locale : renvoie exactement l'épaisseur générale (aucun calcul)."""
        if not self.epaisseurs_ecorce_locales:
            return max(0.0, self.epaisseur_ecorce_cm)
        return _interp_cosinus(self._ecorce_locales(), grade)

    @property
    def ep_max_cm(self) -> float:
        """Plus forte épaisseur d'écorce du brin (cadrage, présence d'écorce)."""
        return max(self._ecorce_locales().values(), default=0.0)

    def rayon_ext_a_grade(self, grade: float) -> float:
        """Rayon extérieur **écorce comprise** (cm) dans la direction `grade`."""
        return self.rayon_a_grade(grade) + self.ep_a_grade(grade)

    def diametre_local_sur_ecorce(self, grade: int) -> float:
        """Ø **sur écorce** (cm) mesuré à une direction — ce que l'opérateur
        lit au ruban sur le terrain : Ø sous écorce + 2 × épaisseur d'écorce
        de la direction. 0 si aucun Ø local n'est renseigné."""
        d = self.diametres_locaux.get(grade, 0.0)
        return round(d + 2.0 * self._ep_exacte(grade), 6) if d > 0 else 0.0

    def set_diametre_local_sur_ecorce(self, grade: int, sur_cm: float) -> bool:
        """Saisie d'un Ø local **sur écorce** : le Ø sous écorce stocké en
        est déduit (`sur − 2 × épaisseur`). `sur_cm <= 0` efface l'entrée.
        Renvoie `True` si le modèle a changé ; `False` aussi si la valeur est
        inadmissible (Ø sur écorce ≤ 2 × épaisseur : plus de bois) — rien
        n'est alors modifié."""
        if sur_cm <= 0:
            return self.set_diametre_local(grade, 0.0)
        sous = round(sur_cm - 2.0 * self._ep_exacte(grade), 6)
        if sous <= 0:
            return False
        return self.set_diametre_local(grade, sous)

    def set_epaisseur_ecorce(self, new_ep: float) -> bool:
        """Modifie l'épaisseur d'écorce GÉNÉRALE en **gardant les mesures
        prises sur le terrain** : le Ø sur écorce (général, et local des
        directions sans épaisseur propre) ne change pas, les Ø sous écorce
        stockés — donc le rayon du bois — sont recalculés.

        Le rayon n'est recalculé que si un Ø général a été saisi
        (`diametre_sous_ecorce_cm > 0`) ; sinon il garde sa valeur par
        défaut. Renvoie `False` sans RIEN modifier si la nouvelle épaisseur
        est inadmissible (elle ferait disparaître le bois d'une direction)."""
        new_ep = max(0.0, new_ep)
        old_ep = max(0.0, self.epaisseur_ecorce_cm)
        if abs(new_ep - old_ep) <= 1e-9:
            return True
        delta = 2.0 * (new_ep - old_ep)
        nouveau_d = self.diametre_sous_ecorce_cm - delta
        if self.diametre_sous_ecorce_cm > 0 and nouveau_d <= 0:
            return False
        nouveaux_locaux: Dict[int, float] = {}
        for g, d in self.diametres_locaux.items():
            if g in self.epaisseurs_ecorce_locales:
                continue  # écorce propre à cette direction : inchangée
            if d - delta <= 0:
                return False
            nouveaux_locaux[g] = round(d - delta, 6)
        self.epaisseur_ecorce_cm = new_ep
        if self.diametre_sous_ecorce_cm > 0:
            self.diametre_sous_ecorce_cm = round(nouveau_d, 6)
            self.set_rayon(nouveau_d / 2.0)
        for g, d in nouveaux_locaux.items():
            self.set_diametre_local(g, d)
        return True

    def set_epaisseur_locale(self, grade: int,
                             ep_cm: "Optional[float]") -> bool:
        """Définit (ou, avec `None`, efface) l'épaisseur d'écorce LOCALE d'une
        direction, en **gardant le Ø sur écorce mesuré** à cette direction
        (s'il existe) : le Ø sous écorce local est recalculé. Effacer fait
        retomber la direction sur l'épaisseur générale. Renvoie `False` sans
        rien modifier si la valeur est inadmissible (plus de bois)."""
        ancien = self._ep_exacte(grade)
        nouveau = (max(0.0, ep_cm) if ep_cm is not None
                   else max(0.0, self.epaisseur_ecorce_cm))
        deja = grade in self.epaisseurs_ecorce_locales
        if abs(nouveau - ancien) <= 1e-9 and deja == (ep_cm is not None):
            return True
        d = self.diametres_locaux.get(grade, 0.0)
        d_new = round(d - 2.0 * (nouveau - ancien), 6)
        if d > 0 and d_new <= 0:
            return False
        if ep_cm is None:
            self.epaisseurs_ecorce_locales.pop(grade, None)
        else:
            self.epaisseurs_ecorce_locales[grade] = nouveau
        if d > 0:
            self.set_diametre_local(grade, d_new)
        return True

    def rayon_cadre_cm(self) -> float:
        """Rayon de bois (cm) qui fixe le cadrage d'un brin centré : le rayon
        général, ou le plus grand rayon local s'il le dépasse (sinon la
        section déborde du dessin). Cercle ⟹ `rayon_tronc_cm` tel quel."""
        R = self.rayon_tronc_cm
        if not self.a_rayon_variable:
            return R
        return max(R, max(self.rayon_a_grade(g) for g in GRADES))

    def extent_cm(self) -> float:
        """Rayon d'encombrement (cm) : distance maximale du cœur du brin à sa
        surface, **écorce comprise**.

        Sert au cadrage d'une cépée : la *bounding box* d'un brin est son
        centre `(pos_x_cm, pos_y_cm)` ± `extent_cm` (cf.
        `geometry.brins_layout`). Pour une section circulaire ça vaut
        `rayon_tronc_cm + écorce`."""
        r_max = max((self.rayon_a_grade(g) for g in GRADES),
                    default=self.rayon_tronc_cm)
        return r_max + self.ep_max_cm

    def set_rayon(self, new_R: float) -> bool:
        """Modifie le rayon et propage la cohérence aux sondages et
        dégradations.

        Règle métier : la PRBS (`bois_sain_cm`) est la mesure physique
        du pénétromètre, on la **préserve** ; le bois altéré se
        recalcule pour rester cohérent (sain + altéré = R). Si
        `new_R < bois_sain`, la PRBS est bornée à `new_R` (cas non
        physique sinon — on ne peut pas mesurer plus de bois sain que
        le rayon).

        Idem pour les dégradations externes : la profondeur est une
        mesure physique d'épaisseur d'écorce dégradée, indépendante du
        rayon. On la borne juste à `new_R` par sécurité.

        L'ajustement n'est PAS déclenché quand l'ancien rayon vaut 0
        (cas où l'utilisateur a saisi des sondages avant de renseigner
        le rayon — on préserve les valeurs telles quelles).

        Renvoie `True` si le rayon a effectivement changé (l'UI doit
        alors rafraîchir les tables sondages et dégradations, même quand
        il n'y a aucun sondage à ajuster). Renvoie
        `False` quand le rayon est inchangé ou que l'ancien valait 0.
        """
        new_R = max(0.0, new_R)
        old_R = self.rayon_tronc_cm
        self.rayon_tronc_cm = new_R
        if old_R <= 0 or abs(new_R - old_R) <= 1e-9:
            return False
        self._resync_sondages_local()
        return True

    def _resync_sondages_local(self) -> None:
        """Réaligne le bois altéré (et la profondeur des dégradations) sur le
        rayon LOCAL de chaque direction, en **préservant la PRBS**.

        Sans diamètre local mesuré, le rayon local vaut `rayon_tronc_cm`
        partout → comportement strictement identique à l'ancien `set_rayon`.
        Avec un diamètre local sur certaines directions, chaque sondage est
        borné par le rayon de SA direction (`rayon_a_grade`). À appeler après
        tout changement de rayon (général ou local d'un sondage)."""
        for s in self.sondages:
            r_loc = self.rayon_a_grade(s.grade)
            s.bois_sain_cm = min(s.bois_sain_cm, r_loc)
            s.bois_altere_cm = max(0.0, r_loc - s.bois_sain_cm)
        for deg in self.degradations_externes:
            # Borne de sécurité : une dégradation qui comprend l'écorce part
            # de la surface extérieure (rayon du bois + écorce) ; sinon elle
            # part de la surface du bois (rayon seul).
            r_max = self.rayon_a_grade(deg.grade_debut)
            if deg.comprend_ecorce:
                r_max += self.ep_a_grade(deg.grade_debut)
            deg.profondeur_cm = min(deg.profondeur_cm, r_max)

    def set_diametre_local(self, grade: int, diametre_cm: float) -> bool:
        """Définit (ou efface) le diamètre local sous écorce mesuré à UNE
        direction — **indépendant de tout sondage** : peut être renseigné
        même sans PRBS mesurée à cette direction (p. ex. pour modéliser un
        méplat entre deux sondages sans multiplier les mesures au
        résistographe). Réaligne le bois altéré du sondage éventuellement
        présent à cette direction — **sans jamais retoucher sa PRBS**
        (`bois_sain_cm`) : contrairement à `set_rayon` (rayon général, réglé
        une fois en amont de la saisie), le Ø local peut être ajusté après
        coup, et reclamper la PRBS ici la ferait changer à CHAQUE
        ajustement dans le cas courant (mesure locale plus étroite que le
        rayon général) — la PRBS est une mesure physique du pénétromètre,
        elle ne doit jamais bouger silencieusement. La profondeur des
        dégradations de cette même direction est bornée par sécurité (même
        principe que `_resync_sondages_local`, restreint à cette direction).

        `diametre_cm <= 0` efface l'entrée ⟹ direction « non renseignée »,
        retombe sur le rayon général. Renvoie `True` si la valeur a
        effectivement changé (l'UI rafraîchit alors les tables dépendantes
        du rayon)."""
        diametre_cm = max(0.0, diametre_cm)
        old = self.diametres_locaux.get(grade, 0.0)
        if abs(diametre_cm - old) <= 1e-9:
            return False
        if diametre_cm > 0:
            self.diametres_locaux[grade] = diametre_cm
        else:
            self.diametres_locaux.pop(grade, None)
        if self.rayon_tronc_cm > 0:
            # Le Ø local vaut sur tout l'axe : la direction opposée est
            # touchée comme celle-ci (cf. `_rayon_locaux`).
            for g in (grade, direction_opposee(grade)):
                r_loc = self.rayon_a_grade(g)
                sondage = next((s for s in self.sondages if s.grade == g),
                               None)
                if sondage is not None:
                    sondage.bois_altere_cm = max(
                        0.0, r_loc - sondage.bois_sain_cm)
                for deg in self.degradations_externes:
                    if deg.grade_debut != g:
                        continue
                    r_max = r_loc
                    if deg.comprend_ecorce:
                        r_max += self.ep_a_grade(g)
                    deg.profondeur_cm = min(deg.profondeur_cm, r_max)
        return True

    def renumeroter_sondages(self) -> None:
        """Renumérote les sondages 1..N selon leur position dans la liste.
        À appeler après ajout ou suppression."""
        for i, s in enumerate(self.sondages, 1):
            s.numero = i

    def renumeroter_degradations(self) -> None:
        """Renumérote les dégradations externes 1..N selon leur position."""
        for i, deg in enumerate(self.degradations_externes, 1):
            deg.numero = i


@dataclass
class Arbre:
    """Un arbre inventorié (= un *genet*) : l'individu génétique.

    Au sens de l'écologie des plantes clonales, un `Arbre` est un **genet** :
    tout ce qui descend d'un seul événement sexué (une graine), donc un
    génotype unique. C'est l'unité **inventoriée** (« arbre n°12 »). Il porte
    l'**identité partagée** (n° d'inventaire, essence, port, hauteurs, mèche)
    et un ou plusieurs **brins** (`Brin`, = ramets) qui portent, eux, la
    géométrie et les mesures physiques propres à chaque tige.

    Un arbre ordinaire (mono-caule) a exactement **un** brin ; une **cépée**
    en a plusieurs.

    Compatibilité : la géométrie et les mesures vivaient auparavant directement
    sur `Arbre`. Des **propriétés-relais** (`rayon_tronc_cm`, `sondages`, …) et
    des méthodes-relais (`set_rayon`, `renumeroter_*`) délèguent au **premier
    brin** (`brins[0]`) pour que le code mono-caule (panes, renderers, exports,
    diagnostic) continue de fonctionner sans changement.
    """
    numero_arbre: str = "1"
    essence: str = ""
    hauteur_sondage_cm: float = 0.0
    hauteur_arbre_m: float = 0.0
    port_arbre: str = "libre"
    meche_cm: float = 40.0   # longueur de la mèche du pénétromètre (cm)
    commentaire: str = ""
    # --- Expertise → décision (saisis dans l'onglet Diagnostic) -------
    # La classe de risque dit « quel danger » ; ces champs disent « quoi
    # faire » — c'est le livrable de l'expertise. Niveau genet (la
    # recommandation porte sur l'individu, pas sur un brin).
    urgence: str = ""        # niveau (cf. URGENCE_NIVEAUX), "" = non renseignée
    echeance: str = ""       # date limite d'intervention JJ/MM/AAAA, optionnelle
    preconisation: str = ""  # action recommandée, texte libre
    suivi_validite: str = "" # durée de validité du suivi ("1 an" … "5 ans"), "" = non renseignée
    suivi_echeance: str = "" # date de prochaine visite JJ/MM/AAAA, optionnelle
    suivi_texte: str = ""    # description du suivi, texte libre
    photos: List[str] = field(default_factory=list)  # chemins absolus des photos
    # Photos de la **comparaison** (ré-inspection), ajoutées depuis l'onglet
    # Évolution : l'état à la référence / l'état actuel du même arbre.
    # Stockées sur l'arbre COURANT (la mission de référence n'est jamais
    # réécrite) ; mêmes règles de chemin que `photos` (`photo_paths`).
    photos_comparaison_ref: List[str] = field(default_factory=list)
    photos_comparaison_cur: List[str] = field(default_factory=list)
    brins: List[Brin] = field(default_factory=lambda: [Brin()])
    id: str = field(default_factory=nouvel_id, compare=False)
    # Relevés antérieurs de CET arbre, figés, du plus ancien au plus récent.
    # L'arbre lui-même est le relevé courant (cf. `campagnes`).
    campagnes: "List[Releve]" = field(default_factory=list)
    # Date (JJ/MM/AAAA) du relevé COURANT de cet arbre quand elle diffère de
    # celle de la mission : une nouvelle campagne est ouverte arbre par
    # arbre (cf. `campagnes.nouvelle_campagne`). "" = date de la mission.
    # Lire via `date_releve_arbre`.
    date_releve: str = ""

    def __init__(
        self,
        numero_arbre: str = "1",
        essence: str = "",
        hauteur_sondage_cm: float = 0.0,
        hauteur_arbre_m: float = 0.0,
        port_arbre: str = "libre",
        meche_cm: float = 40.0,
        commentaire: str = "",
        brins: "Optional[List[Brin]]" = None,
        *,
        urgence: str = "",
        echeance: str = "",
        preconisation: str = "",
        suivi_validite: str = "",
        suivi_echeance: str = "",
        suivi_texte: str = "",
        photos: "Optional[List[str]]" = None,
        photos_comparaison_ref: "Optional[List[str]]" = None,
        photos_comparaison_cur: "Optional[List[str]]" = None,
        id: "Optional[str]" = None,
        campagnes: "Optional[List[Releve]]" = None,
        date_releve: str = "",
        # --- Compat : kwargs de géométrie/mesures hérités de l'API pré-brins.
        # Routés vers le premier brin (brins[0]) pour la compatibilité fichiers.
        rayon_tronc_cm: "Optional[float]" = None,
        diametre_sous_ecorce_cm: "Optional[float]" = None,
        epaisseur_ecorce_cm: "Optional[float]" = None,
        sondages: "Optional[List[Sondage]]" = None,
        degradations_externes: "Optional[List[DegradationExterne]]" = None,
    ) -> None:
        # `@dataclass` n'engendre PAS d'__init__ quand la classe en définit
        # un (cf. doc dataclasses) : ces défauts doivent rester en phase avec
        # les défauts des champs déclarés ci-dessus.
        self.numero_arbre = numero_arbre
        self.essence = essence
        self.hauteur_sondage_cm = hauteur_sondage_cm
        self.hauteur_arbre_m = hauteur_arbre_m
        self.port_arbre = port_arbre
        self.meche_cm = meche_cm
        self.commentaire = commentaire
        self.urgence = urgence
        self.echeance = echeance
        self.preconisation = preconisation
        self.suivi_validite = suivi_validite
        self.suivi_echeance = suivi_echeance
        self.suivi_texte = suivi_texte
        self.photos: List[str] = list(photos) if photos is not None else []
        self.photos_comparaison_ref: List[str] = (
            list(photos_comparaison_ref) if photos_comparaison_ref is not None
            else [])
        self.photos_comparaison_cur: List[str] = (
            list(photos_comparaison_cur) if photos_comparaison_cur is not None
            else [])
        self.brins = list(brins) if brins is not None else [Brin()]
        self.id = id or nouvel_id()
        self.campagnes: "List[Releve]" = (
            list(campagnes) if campagnes is not None else [])
        self.date_releve = date_releve
        b = self.brins[0]
        if rayon_tronc_cm is not None:
            b.rayon_tronc_cm = rayon_tronc_cm
        if diametre_sous_ecorce_cm is not None:
            b.diametre_sous_ecorce_cm = diametre_sous_ecorce_cm
        if epaisseur_ecorce_cm is not None:
            b.epaisseur_ecorce_cm = epaisseur_ecorce_cm
        if sondages is not None:
            b.sondages = sondages
        if degradations_externes is not None:
            b.degradations_externes = degradations_externes

    # ---- Relais de compatibilité vers le premier brin ---------------------
    # Délèguent à brins[0] pour que le code mono-caule continue de fonctionner
    # sans changement. Le brin courant de l'UI est sélectionné via App.

    @property
    def brin_courant(self) -> Brin:
        """Premier brin (brins[0]), cible des propriétés-relais de compatibilité.

        Auto-répare une liste vide issue d'une désérialisation corrompue."""
        if not self.brins:
            self.brins = [Brin()]
        return self.brins[0]

    @property
    def rayon_tronc_cm(self) -> float:
        return self.brin_courant.rayon_tronc_cm

    @rayon_tronc_cm.setter
    def rayon_tronc_cm(self, value: float) -> None:
        self.brin_courant.rayon_tronc_cm = value

    @property
    def a_rayon_variable(self) -> bool:
        return self.brin_courant.a_rayon_variable

    def rayon_a_grade(self, grade: float) -> float:
        return self.brin_courant.rayon_a_grade(grade)

    @property
    def a_ecorce_variable(self) -> bool:
        return self.brin_courant.a_ecorce_variable

    @property
    def epaisseurs_ecorce_locales(self) -> Dict[int, float]:
        return self.brin_courant.epaisseurs_ecorce_locales

    @epaisseurs_ecorce_locales.setter
    def epaisseurs_ecorce_locales(self, value: Dict[int, float]) -> None:
        self.brin_courant.epaisseurs_ecorce_locales = value

    def ep_a_grade(self, grade: float) -> float:
        return self.brin_courant.ep_a_grade(grade)

    @property
    def ep_max_cm(self) -> float:
        return self.brin_courant.ep_max_cm

    def rayon_ext_a_grade(self, grade: float) -> float:
        return self.brin_courant.rayon_ext_a_grade(grade)

    @property
    def diametre_sous_ecorce_cm(self) -> float:
        return self.brin_courant.diametre_sous_ecorce_cm

    @diametre_sous_ecorce_cm.setter
    def diametre_sous_ecorce_cm(self, value: float) -> None:
        self.brin_courant.diametre_sous_ecorce_cm = value

    @property
    def epaisseur_ecorce_cm(self) -> float:
        return self.brin_courant.epaisseur_ecorce_cm

    @epaisseur_ecorce_cm.setter
    def epaisseur_ecorce_cm(self, value: float) -> None:
        self.brin_courant.epaisseur_ecorce_cm = value

    @property
    def sondages(self) -> List[Sondage]:
        return self.brin_courant.sondages

    @sondages.setter
    def sondages(self, value: List[Sondage]) -> None:
        self.brin_courant.sondages = value

    @property
    def degradations_externes(self) -> List[DegradationExterne]:
        return self.brin_courant.degradations_externes

    @degradations_externes.setter
    def degradations_externes(self, value: List[DegradationExterne]) -> None:
        self.brin_courant.degradations_externes = value

    def set_rayon(self, new_R: float) -> bool:
        """Relais : modifie le rayon du brin courant (cf. `Brin.set_rayon`)."""
        return self.brin_courant.set_rayon(new_R)

    @property
    def diametres_locaux(self) -> Dict[int, float]:
        return self.brin_courant.diametres_locaux

    @diametres_locaux.setter
    def diametres_locaux(self, value: Dict[int, float]) -> None:
        self.brin_courant.diametres_locaux = value

    def set_diametre_local(self, grade: int, diametre_cm: float) -> bool:
        """Relais : définit le diamètre local d'une direction du brin
        courant (cf. `Brin.set_diametre_local`)."""
        return self.brin_courant.set_diametre_local(grade, diametre_cm)

    def renumeroter_sondages(self) -> None:
        self.brin_courant.renumeroter_sondages()

    def renumeroter_degradations(self) -> None:
        self.brin_courant.renumeroter_degradations()

    # ---- Gestion des brins de la cépée -----------------------------------

    def dupliquer(self) -> "Arbre":
        """Copie destinée à devenir un AUTRE arbre : mêmes saisies, nouveaux
        identifiants, pas d'historique (il appartient à l'original)."""
        historique, self.campagnes = self.campagnes, []
        try:
            copie = copy.deepcopy(self)
        finally:
            self.campagnes = historique
        copie.id = nouvel_id()
        for b in copie.brins:
            b.id = nouvel_id()
        return copie

    def _relabel_brins(self) -> None:
        """Réétiquette les brins : `""` pour un genet mono-caule (un seul
        brin), sinon `"a"`, `"b"`, `"c"`… dans l'ordre de la liste. Appelé
        après tout ajout/suppression de brin."""
        if len(self.brins) <= 1:
            for b in self.brins:
                b.label = ""
        else:
            for i, b in enumerate(self.brins):
                b.label = label_brin(i)

    def ajouter_brin(self) -> Brin:
        """Ajoute un brin à la cépée et le renvoie.

        Le nouveau brin **hérite de la forme** du brin le plus à l'Est
        (rayon, écorce, diamètre) mais PAS de ses mesures (sondages,
        dégradations — à relever sur la nouvelle tige, diamètres
        locaux compris). Il est placé à l'**Est** de la cépée, sans
        recouvrement (`pos_x` au-delà du bord droit + marge). Les labels sont
        remis à jour (a, b, c…)."""
        ref = self.brins[-1] if self.brins else Brin()
        nouveau = Brin(
            rayon_tronc_cm=ref.rayon_tronc_cm,
            epaisseur_ecorce_cm=ref.epaisseur_ecorce_cm,
            diametre_sous_ecorce_cm=ref.diametre_sous_ecorce_cm,
        )
        if self.brins:
            marge = 4.0
            bord_est = max(b.pos_x_cm + b.extent_cm() for b in self.brins)
            nouveau.pos_x_cm = bord_est + nouveau.extent_cm() + marge
        self.brins.append(nouveau)
        self._relabel_brins()
        return nouveau

    def supprimer_brin(self, index: int) -> bool:
        """Supprime le brin d'indice `index`. Refuse de descendre sous 1 brin
        (un genet a toujours ≥ 1 brin) ou un index hors bornes. Renvoie
        `True` si un brin a été retiré (les restants sont réétiquetés)."""
        if len(self.brins) <= 1 or not (0 <= index < len(self.brins)):
            return False
        del self.brins[index]
        self._relabel_brins()
        return True

    @property
    def display_name(self) -> str:
        """Nom affiché : 'Arbre n°X' ou 'Arbre n°X — Essence'."""
        base = f"Arbre n°\u00a0{self.numero_arbre}" if self.numero_arbre else "Arbre"
        if self.essence:
            return f"{base} — {self.essence}"
        return base


@dataclass
class Releve:
    """État figé d'un arbre à une date antérieure. `arbre` porte le même
    `id` que l'arbre courant et n'a pas lui-même d'historique."""
    date: str = ""            # JJ/MM/AAAA
    operateur: str = ""
    # Barème en vigueur à cette date (même forme que
    # `Chantier.bareme_seuils` ; vide = inconnu).
    bareme_seuils: "List[Dict[str, Any]]" = field(default_factory=list)
    arbre: Arbre = field(default_factory=lambda: Arbre())


def date_releve_arbre(arbre: Arbre, chantier: "Chantier") -> str:
    """Date du relevé courant de `arbre` : la sienne si une campagne a été
    ouverte pour lui seul, sinon celle de la mission."""
    return arbre.date_releve or chantier.date_releve


@dataclass
class Chantier:
    """Mission : groupe plusieurs arbres dans une même expertise.

    Pure dataclass : la sérialisation JSON, le chargement et la
    migration de format vivent dans `persistence.py` pour rester hors
    du modèle métier.
    """
    nom: str = "Nouvelle mission"
    adresse: str = ""
    client: str = ""          # Nom du client / maître d'ouvrage
    operateur: str = ""
    date_releve: str = field(
        default_factory=lambda: datetime.now().strftime("%d/%m/%Y"))
    arbres: List[Arbre] = field(default_factory=list)
    # Seuils du barème EFFECTIVEMENT utilisés pour cette mission, sous la
    # forme brute JSON `[{"nom":.., "ports":[...], "vert":.., "orange":..}, ...]`
    # (un groupe par entrée — cf. `bareme.GroupeBareme`/`groupes_vers_brut`).
    # Champ **duck-typé** (liste de dicts génériques) : `model.py` ne
    # dépend pas de `bareme.py`, qui reste sous `model` dans le graphe de
    # dépendances.
    #
    # Le barème est un réglage de POSTE (`~/.penetrometre/bareme.json`) :
    # sans cette trace, rien dans le fichier ni dans le livrable ne dit
    # avec quels seuils une classe Vert/Orange/Rouge a été obtenue, et le
    # diagnostic n'est pas reproductible d'un poste à l'autre. Rempli à
    # l'enregistrement par `persistence.chantier_to_dict` ; vide pour les
    # missions antérieures à cette trace (aucune migration : l'absence
    # signifie « inconnu », ce qui est l'information juste).
    bareme_seuils: "List[Dict[str, Any]]" = field(default_factory=list)
