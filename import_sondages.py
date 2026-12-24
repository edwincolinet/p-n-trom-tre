"""
Import de sondages analysés (fichiers IML ``.rgp``) dans une mission —
étape 2 : cœur **pur** du dialogue de vérification (aucun Tk).

Le dialogue (`dialogs_import`) ne fait que présenter et éditer ces objets ;
toutes les règles vivent ici, testées sans affichage :

- `LigneImport` : une mesure lue (`import_rgp.MesureTriee`) + ce que le
  technicien saisit ou corrige (nom, direction, hauteur, inclusion) ;
- `problemes_ligne` / `problemes_arbre` : ce qui **bloque** l'import (et ce
  qui est seulement signalé) ;
- `convertir_profil` : segments → sondage du modèle actuel ;
- `appliquer_import` : écrit les arbres valides dans la mission.

**Règles métier (décisions Edwin, 2026-12-12)** :

- Direction et hauteur ne sont **jamais** lues dans la remarque. Elles sont
  **pré-remplies** depuis les champs objet du fichier (`app.object`, ordre
  confirmé le 2026-12-13) puis restent modifiables dans le dialogue ; sinon
  saisies par le technicien. Une direction écrite sans unité (« 10 ») fait
  demander l'unité (degrés ou grades) ; une direction hors des 16 du
  logiciel doit être « mappée » par le technicien (la plus proche est
  proposée).
- Nom suspect (« 59P1190 ») : bloquant tant qu'il n'est pas corrigé.
- Diamètre **sur écorce** (terrain) ; le modèle stocke le sous-écorce
  (`sur − 2 × écorce`). Le diamètre de chaque sondage (`header.diameter`)
  est mesuré dans l'axe de ce sondage : c'est le **Ø local** de sa
  direction (`Brin.diametres_locaux`). Le Ø général de l'arbre, proposé
  par défaut, est la médiane de ceux de ses sondages. Un forage
  **traversant** (profil terminé par « Écorce ») mesure lui-même le
  diamètre : si le Ø saisi dans PD-Tools Pro diffère, la mesure de l'outil
  fait foi et l'écart est signalé.
- Hauteurs : un arbre n'est importable que si ses sondages sont dans un
  même plan (écart < 5 cm, cf. `import_rgp.controler_hauteurs`).
- PRBS en cas d'alternance : **tout le bois sain du sondage additionné**,
  de part et d'autre des zones dégradées ou des cavités, sans exception
  d'épaisseur (décision 2026-12-24 — remplace « paroi externe jusqu'au
  premier dégradé », où un défaut de 1 cm près de l'écorce suffisait à
  classer l'arbre en rouge). Compté jusqu'au centre au plus ; derrière un
  défaut, seul le bois analysé compte.
- Dégradé dès l'écorce : **dégradation externe** limitée à cette seule
  direction (`DegradationExterne.direction_unique`, dessinée centrée) ;
  le sondage porte la paroi totale (convention du logiciel :
  PRBS ajustée = sain − profondeur de la dégradation).
- Cavité et bois dégradé : même traitement dans le diagnostic.

**Choix d'implémentation (signalés à Edwin)** :

- **Seule l'analyse compte** (décision Edwin 2026-12-17) : ce qui précède
  la première analyse n'appartient pas à l'arbre (la surface est au début
  de l'analyse, `segments_analyses`) ; ce qui suit la dernière n'est pas
  mesuré (`profondeur_analysee_cm`, et non la longueur de la mesure) ; un
  trou au milieu de l'analyse **bloque** l'import.
- Pas de tronçon « Écorce » en tête : épaisseur d'écorce **inconnue** dans
  cette direction → écorce de l'arbre (médiane des écorces mesurées,
  interpolée entre directions mesurées) ; une dégradation dès la surface
  **comprend** alors l'écorce (décision Edwin 2026-12-17 : les 0,2 cm d'un
  début non analysé ne sont pas une écorce).
- Bois sain jusqu'au bout du forage sans atteindre le centre : aucune
  altération détectée → PRBS = rayon local, avec un avertissement dans le
  commentaire (« centre non atteint »).
- L'inclinaison de la mèche n'est pas corrigée (inconnue : les profondeurs
  sont reprises telles quelles).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from geometry import GRADES
from import_rgp import (
    CAVITE,
    DEGRADE,
    ECORCE,
    NON_RECONNU,
    SAIN,
    MesureTriee,
    NomMesure,
    Segment,
    controler_hauteurs,
    decouper_nom,
    direction_en_grades,
    direction_la_plus_proche,
)
from model import (
    Arbre,
    Brin,
    Chantier,
    DegradationExterne,
    SegmentProfil,
    Sondage,
    degradations_chevauchements,
)

# Deux segments séparés de moins de ça (cm) sont jointifs.
_JOINT_CM = 0.05

_LIBELLE_NATURE = {ECORCE: "écorce", SAIN: "sain", DEGRADE: "dégradé",
                   CAVITE: "cavité", NON_RECONNU: "non reconnu"}


# ----------------------------------------------------------------------
# Saisie d'une ligne
# ----------------------------------------------------------------------

@dataclass
class LigneImport:
    """Une mesure du lot, telle que le technicien la complète."""
    triee: MesureTriee
    incluse: bool
    nom: str                              # remarque, corrigeable
    direction_saisie: Optional[float] = None
    grade: Optional[int] = None           # direction retenue (16 grades)
    hauteur_cm: Optional[float] = None
    # Ø sur écorce mesuré dans l'axe de ce sondage (None = non renseigné).
    diametre_sur_ecorce_cm: Optional[float] = None
    # Unité de la direction si le fichier la porte (« 345 grade »).
    unite_propre: Optional[str] = None
    # Ø saisi dans PD-Tools Pro quand il diffère de la mesure de l'outil
    # (forage traversant) : seule la mesure de l'outil fait foi, l'écart
    # est signalé (`note_diametre`).
    diametre_saisi_cm: Optional[float] = None

    @classmethod
    def depuis(cls, triee: MesureTriee) -> "LigneImport":
        """Ligne pré-remplie depuis les champs du fichier (hauteur,
        direction, Ø) ; tout reste modifiable."""
        m = triee.mesure
        obj = m.objet
        li = cls(triee=triee, incluse=triee.importee, nom=m.remarque,
                 direction_saisie=obj.direction, hauteur_cm=obj.hauteur_cm,
                 diametre_sur_ecorce_cm=m.diametre_sur_ecorce_cm,
                 unite_propre=obj.unite_direction)
        mesure = m.diametre_mesure_outil_cm
        if mesure is not None:
            if m.diametre_sur_ecorce_cm is not None:
                li.diametre_saisi_cm = m.diametre_sur_ecorce_cm
            li.diametre_sur_ecorce_cm = mesure
        li.preselectionner_direction(None)
        return li

    def preselectionner_direction(self, unite: Optional[str]) -> None:
        """Retient d'office la direction des 16 la plus proche de la saisie
        (l'écart éventuel est signalé par `ecart_arrondi`, le technicien
        peut choisir une autre direction). Sans valeur ni unité : rien."""
        u = self.unite_effective(unite)
        if self.direction_saisie is None or u is None:
            self.grade = None
            return
        self.grade = proposer_direction(self.direction_saisie, u)[1]

    def ecart_arrondi(self, unite: Optional[str]) -> float:
        """Écart (gr) entre la direction saisie et la direction retenue ;
        0 si elle tombe pile dessus ou si rien n'est retenu."""
        u = self.unite_effective(unite)
        if self.direction_saisie is None or u is None or self.grade is None:
            return 0.0
        g = direction_en_grades(self.direction_saisie, u)
        d = abs(g - self.grade) % 400.0
        return round(min(d, 400.0 - d), 4)

    def note_diametre(self) -> str:
        """Signalement discret d'un écart ≥ 1 cm entre le Ø saisi dans
        PD-Tools Pro et la mesure de l'outil retenue (vide sinon)."""
        mesure = self.triee.mesure.diametre_mesure_outil_cm
        if (mesure is None or self.diametre_saisi_cm is None
                or self.diametre_sur_ecorce_cm != mesure
                or abs(self.diametre_saisi_cm - mesure) < 1.0):
            return ""
        def f(x: float) -> str:
            return f"{x:.1f}".replace(".", ",").replace(",0", "")
        return (f"Ø mesuré par l'outil {f(mesure)} cm "
                f"(saisi : {f(self.diametre_saisi_cm)} cm)")

    def unite_effective(self, unite: Optional[str]) -> Optional[str]:
        """Unité propre à la mesure, sinon celle choisie pour le lot."""
        return self.unite_propre or unite or None

    @property
    def nom_decoupe(self) -> NomMesure:
        return decouper_nom(self.nom)

    @property
    def arbre(self) -> str:
        return self.nom_decoupe.arbre

    @property
    def segments(self) -> List[Segment]:
        """Tronçons analysés, profondeurs comptées depuis la surface de
        l'arbre (= début de la première analyse)."""
        return segments_analyses(self.triee.mesure.segments)

    @property
    def profondeur_analysee_cm(self) -> float:
        """Profondeur réellement interprétée par le technicien, depuis la
        surface de l'arbre : au-delà, rien n'est mesuré."""
        return max((sg.fin_cm for sg in self.segments), default=0.0)


def segments_analyses(segments: Sequence[Segment]) -> List[Segment]:
    """Ramène les tronçons à la surface de l'arbre : ce qui précède la
    première analyse n'appartient pas à l'arbre (décision Edwin
    2026-12-17), le début de l'analyse devient la profondeur 0."""
    segs = sorted(segments, key=lambda x: (x.debut_cm, x.fin_cm))
    if not segs or segs[0].debut_cm <= 0:
        return list(segs)
    d0 = segs[0].debut_cm
    return [Segment(sg.debut_cm - d0, sg.fin_cm - d0, sg.nature, sg.libelle)
            for sg in segs]


def trous_analyse(segments: Sequence[Segment]
                  ) -> List[Tuple[float, float]]:
    """Intervalles non analysés ENTRE deux tronçons (cm le long du
    forage). Un trou au milieu de l'analyse n'est pas normal : il bloque
    l'import (décision Edwin 2026-12-17)."""
    out: List[Tuple[float, float]] = []
    fin = None
    for sg in sorted(segments, key=lambda x: (x.debut_cm, x.fin_cm)):
        if fin is not None and sg.debut_cm > fin + _JOINT_CM:
            out.append((fin, sg.debut_cm))
        fin = sg.fin_cm if fin is None else max(fin, sg.fin_cm)
    return out


def proposer_direction(valeur: Optional[float], unite: Optional[str]
                       ) -> Tuple[Optional[int], Optional[int], float]:
    """Pour une direction saisie : ``(grade_exact, suggestion, écart)``.

    `grade_exact` n'est renseigné que si la saisie tombe pile sur une des
    16 directions (retenue d'office) ; sinon le technicien doit choisir,
    `suggestion` étant la plus proche. Sans valeur ou sans unité : rien.
    """
    if valeur is None or unite is None:
        return None, None, 0.0
    g = direction_en_grades(valeur, unite)
    proche, ecart = direction_la_plus_proche(g)
    return (proche if ecart < 1e-6 else None), proche, ecart


def resume_segments(segments: Sequence[Segment]) -> str:
    """« écorce 0–1,4 · sain 1,4–13,4 · dégradé 13,4–28,0 » (cm)."""
    def f(x: float) -> str:
        return f"{x:.1f}".replace(".", ",")
    return " · ".join(f"{_LIBELLE_NATURE.get(s.nature, s.nature)} "
                      f"{f(s.debut_cm)}–{f(s.fin_cm)}" for s in segments)


# ----------------------------------------------------------------------
# Profil → sondage
# ----------------------------------------------------------------------

#: Note du commentaire quand du bois sain est compté derrière un défaut.
NOTE_BOIS_SAIN_ADDITIONNE = (
    "Bois sain additionné de part et d'autre des zones altérées : "
    "{cm:.2f} cm comptés derrière la première")
#: Note écrite par les versions ≤ 4.3 (PRBS arrêtée au premier défaut).
_NOTE_ILOTS_NON_COMPTES = (
    "Îlots de bois sain après la zone dégradée : "
    "dessinés plus tard, non comptés dans la PRBS")


@dataclass
class ProfilConverti:
    """Ce qu'un profil devient dans le modèle actuel (une direction)."""
    ecorce_cm: float                 # épaisseur d'écorce de la direction
    bois_sain_cm: float              # PRBS stockée (paroi totale)
    # Profondeur de la dégradation externe à enregistrer (0 = aucune),
    # depuis la surface d'où elle part (`degradation_comprend_ecorce`).
    degradation_externe_cm: float
    degradation_comprend_ecorce: bool
    notes: List[str] = field(default_factory=list)
    # Faux : pas de tronçon « Écorce » en tête, `ecorce_cm` est l'écorce de
    # l'arbre passée en défaut (jamais retenue comme mesure locale).
    ecorce_mesuree: bool = True


def _fusionner(segments: Sequence[Segment]) -> List[Segment]:
    """Fusionne les segments jointifs de même nature (tri par début)."""
    out: List[Segment] = []
    for s in sorted(segments, key=lambda x: x.debut_cm):
        if (out and out[-1].nature == s.nature
                and s.debut_cm <= out[-1].fin_cm + _JOINT_CM):
            prev = out[-1]
            out[-1] = Segment(prev.debut_cm, max(prev.fin_cm, s.fin_cm),
                              prev.nature, prev.libelle)
        else:
            out.append(s)
    return out


def convertir_profil(segments: Sequence[Segment],
                     rayon_local_cm: float,
                     ecorce_defaut_cm: float = 0.0) -> ProfilConverti:
    """Convertit l'analyse d'une mesure (le long du forage, depuis la
    surface) en écorce locale + PRBS + éventuelle dégradation externe.

    Ce qui précède la première analyse n'appartient pas à l'arbre
    (`segments_analyses`). Sans tronçon « Écorce » en tête, l'écorce de
    cette direction est inconnue : `ecorce_defaut_cm` (écorce de l'arbre)
    est retenue et une dégradation dès la surface comprend l'écorce.

    Suppose les libellés reconnus (`NON_RECONNU` est bloquant en amont) ;
    un segment non reconnu n'est jamais compté comme sain, par prudence.
    """
    segs = _fusionner(segments_analyses(segments))
    notes: List[str] = []
    if not segs:
        return ProfilConverti(0.0, 0.0, 0.0, True, ["Aucune analyse"],
                              ecorce_mesuree=False)

    # 1. Écorce : segment « écorce » en tête, sinon écorce de l'arbre.
    i = 0
    a_segment_ecorce = segs[0].nature == ECORCE
    if a_segment_ecorce:
        ecorce = segs[0].fin_cm
        i = 1
    else:
        ecorce = max(0.0, ecorce_defaut_cm)
        notes.append(f"Pas de tronçon « Écorce » : écorce de l'arbre "
                     f"retenue ({ecorce:.2f} cm)")
    bois = [(max(0.0, s.debut_cm - ecorce), max(0.0, s.fin_cm - ecorce),
             s.nature) for s in segs[i:]]
    R = max(0.0, rayon_local_cm)

    # 2. Dégradé (ou cavité) dès la surface du bois → dégradation externe.
    deg_ext = 0.0
    j = 0
    pos = 0.0
    while (j < len(bois) and bois[j][2] in (DEGRADE, CAVITE)
           and bois[j][0] <= pos + _JOINT_CM):
        pos = bois[j][1]
        j += 1
    if j > 0:
        deg_ext = min(pos, R) if R > 0 else pos
        notes.append(f"Dégradé dès l'écorce sur {deg_ext:.2f} cm de bois : "
                     "dégradation externe créée")

    # 3. Paroi saine contiguë qui suit.
    sain_fin = pos
    while (j < len(bois) and bois[j][2] == SAIN
           and bois[j][0] <= sain_fin + _JOINT_CM):
        sain_fin = bois[j][1]
        j += 1
    reste = bois[j:]
    # Bois sain derrière une altération, jusqu'au centre au plus (au-delà,
    # le forage traverse la paroi opposée).
    limite = R if R > 0 else float("inf")
    derriere = sum(max(0.0, min(f, limite) - d)
                   for d, f, n in reste if n == SAIN)
    if derriere > 0:
        notes.append(NOTE_BOIS_SAIN_ADDITIONNE.format(cm=derriere))

    # 4. Total : paroi externe + bois sain derrière les altérations, ou
    #    forage épuisé sans altération.
    if not reste and sain_fin > pos:
        if R > 0 and sain_fin < R - _JOINT_CM:
            notes.append(f"Centre non atteint ({sain_fin:.2f} cm de bois "
                         f"forés pour un rayon de {R:.2f} cm) : aucune "
                         "altération détectée")
        paroi = R if R > 0 else sain_fin
    else:
        paroi = min(sain_fin, limite) + derriere
    if R > 0:
        paroi = min(paroi, R)
    # Sans écorce mesurée, la dégradation part de la surface de l'arbre :
    # sa profondeur se compte depuis l'écorce, qu'elle comprend.
    comprend = not a_segment_ecorce
    prof_deg = deg_ext + ecorce if (comprend and deg_ext > 0) else deg_ext
    return ProfilConverti(
        ecorce_cm=round(ecorce, 4),
        bois_sain_cm=round(paroi, 4),
        degradation_externe_cm=round(prof_deg, 4),
        degradation_comprend_ecorce=comprend,
        notes=notes,
        ecorce_mesuree=a_segment_ecorce)


# ----------------------------------------------------------------------
# Contrôles
# ----------------------------------------------------------------------

def problemes_ligne(ligne: LigneImport, unite: Optional[str]) -> List[str]:
    """Ce qui **bloque** l'import de cette mesure (vide = prête)."""
    if not ligne.incluse:
        return []
    out: List[str] = []
    nom = ligne.nom_decoupe
    if nom.anomalie:
        out.append(nom.anomalie)
    elif nom.est_ref:
        out.append("Sondage de référence (REF) : à décocher")
    if not ligne.segments:
        out.append("Aucune analyse saisie dans PD-Tools Pro")
    for a, b in trous_analyse(ligne.triee.mesure.segments):
        out.append(f"Trou dans l'analyse entre {a:.2f} et {b:.2f} cm : "
                   "à compléter dans PD-Tools Pro")
    if ligne.triee.mesure.libelles_non_reconnus:
        libs = ", ".join(f"« {x} »"
                         for x in ligne.triee.mesure.libelles_non_reconnus)
        out.append(f"Libellé non reconnu {libs} : à corriger dans "
                   "PD-Tools Pro")
    unite = ligne.unite_effective(unite)
    if unite is None:
        out.append("Unité des directions (degrés ou grades) à choisir")
    elif ligne.direction_saisie is None and ligne.grade is None:
        out.append("Direction à saisir")
    elif ligne.grade is None:
        _e, sugg, ecart = proposer_direction(ligne.direction_saisie, unite)
        out.append(f"Direction hors des 16 du logiciel : choisir la "
                   f"direction retenue (la plus proche : {sugg} gr, "
                   f"écart {ecart:.1f} gr)")
    if ligne.hauteur_cm is None:
        out.append("Hauteur de mesure à saisir")
    return out


def diametre_general_propose(lignes: Sequence[LigneImport]
                             ) -> Optional[float]:
    """Ø général proposé pour un arbre : médiane des Ø de ses sondages."""
    vals = [li.diametre_sur_ecorce_cm for li in lignes
            if li.diametre_sur_ecorce_cm and li.diametre_sur_ecorce_cm > 0]
    return round(_mediane([float(v) for v in vals]), 4) if vals else None


def essence_proposee(lignes: Sequence[LigneImport]) -> str:
    """Première essence renseignée dans les champs objet des mesures."""
    return next((li.triee.mesure.objet.essence for li in lignes
                 if li.triee.mesure.objet.essence), "")


@dataclass
class ParametresArbre:
    """Saisie par arbre : diamètre général sur écorce, inclusion, essence."""
    diametre_sur_ecorce_cm: Optional[float] = None
    importer: bool = True
    essence: str = ""

    @classmethod
    def depuis_lignes(cls, lignes: Sequence[LigneImport]
                      ) -> "ParametresArbre":
        """Pré-remplissage : Ø médian des sondages, essence du fichier."""
        return cls(diametre_sur_ecorce_cm=diametre_general_propose(lignes),
                   essence=essence_proposee(lignes))


def arbre_existant(chantier: Chantier, numero: str) -> Optional[Arbre]:
    cle = numero.strip().lower()
    return next((a for a in chantier.arbres
                 if a.numero_arbre.strip().lower() == cle), None)


def grouper(lignes: Sequence[LigneImport]
            ) -> Dict[str, List[LigneImport]]:
    """Lignes incluses, par n° d'arbre (ordre de première apparition)."""
    out: Dict[str, List[LigneImport]] = {}
    for li in lignes:
        if li.incluse:
            out.setdefault(li.arbre, []).append(li)
    return out


def problemes_arbre(numero: str, lignes: Sequence[LigneImport],
                    params: ParametresArbre, unite: Optional[str],
                    chantier: Chantier) -> Tuple[List[str], List[str]]:
    """``(bloquants, avertissements)`` pour un arbre du lot.

    Bloquants : problème d'une de ses mesures, diamètre manquant ou trop
    petit pour l'écorce mesurée, sondages hors d'un même plan (y compris
    face à la hauteur déjà saisie sur l'arbre existant), deux mesures sur
    la même direction, deux mesures de même n° de sondage.
    """
    bloq: List[str] = []
    avert: List[str] = []
    for li in lignes:
        for p in problemes_ligne(li, unite):
            bloq.append(f"{li.nom} : {p}")
    existant = arbre_existant(chantier, numero)
    d = params.diametre_sur_ecorce_cm
    if d is None or d <= 0:
        bloq.append("Diamètre sur écorce à saisir")
    else:
        for li in lignes:
            if li.grade is None:
                continue
            d_li = li.diametre_sur_ecorce_cm or d
            p_li = convertir_profil(li.segments, d_li / 2.0)
            ep = p_li.ecorce_cm
            if p_li.ecorce_mesuree and d_li - 2.0 * ep <= 0:
                bloq.append(f"{li.nom} : diamètre trop petit pour "
                            f"l'écorce mesurée ({ep:.2f} cm)")
    hauteurs: List[Optional[float]] = [li.hauteur_cm for li in lignes]
    if existant is not None and any(b.sondages for b in existant.brins) \
            and existant.hauteur_sondage_cm > 0:
        hauteurs.append(existant.hauteur_sondage_cm)
    if all(h is not None for h in hauteurs):
        ok, _h, msg = controler_hauteurs(hauteurs)
        if not ok:
            if existant is not None and len(hauteurs) > len(lignes):
                msg += (f" (l'arbre existant est sondé à "
                        f"{existant.hauteur_sondage_cm:g} cm)")
            bloq.append(msg)
    vus: Dict[int, str] = {}
    for li in lignes:
        if li.grade is None:
            continue
        if li.grade in vus:
            bloq.append(f"{vus[li.grade]} et {li.nom} : même direction "
                        f"({li.grade} gr)")
        else:
            vus[li.grade] = li.nom
    nums: Dict[int, str] = {}
    for li in lignes:
        n = li.nom_decoupe.numero
        if n is None:
            continue
        if n in nums:
            bloq.append(f"{nums[n]} et {li.nom} : même n° de sondage")
        else:
            nums[n] = li.nom
    if existant is not None:
        brin = existant.brins[0]
        if len(existant.brins) > 1:
            avert.append(f"Cépée : import dans le brin "
                         f"{brin.label or 'a'}")
        remplaces = sorted({li.grade for li in lignes
                            if li.grade is not None}
                           & {s.grade for s in brin.sondages})
        if remplaces:
            avert.append("Remplace les sondages existants aux directions "
                         + ", ".join(f"{g} gr" for g in remplaces))
        gardees = [dg for dg in brin.degradations_externes]
        for li in lignes:
            if li.grade is None:
                continue
            if convertir_profil(li.segments, 0.0).degradation_externe_cm <= 0:
                continue
            cand = creer_degradation_externe(li.grade, 1.0, True, "")
            if degradations_chevauchements(gardees, None, cand.grade_debut,
                                           cand.grade_fin, True):
                bloq.append(f"{li.nom} : la dégradation externe créée "
                            "chevaucherait une dégradation déjà saisie sur "
                            "l'arbre (à supprimer d'abord)")
        if (params.essence and existant.essence
                and params.essence.strip().lower()
                != existant.essence.strip().lower()):
            avert.append(f"Essence « {existant.essence} » de la mission "
                         f"conservée (le fichier indique « "
                         f"{params.essence} »)")
        avert.insert(0, f"Complète l'arbre n° {existant.numero_arbre} "
                        "de la mission")
    else:
        avert.insert(0, "Nouvel arbre")
    return bloq, avert


# ----------------------------------------------------------------------
# Application
# ----------------------------------------------------------------------

@dataclass
class RapportImport:
    arbres_crees: List[str] = field(default_factory=list)
    arbres_completes: List[str] = field(default_factory=list)
    nb_sondages: int = 0
    nb_degradations: int = 0


def _date_txt(li: LigneImport) -> str:
    d = li.triee.mesure.date
    return d.strftime("%d/%m/%Y %H:%M") if d else "date inconnue"


def _commentaire(li: LigneImport, profil: ProfilConverti) -> str:
    m = li.triee.mesure
    lignes = [f"Import PD-Tools Pro {li.nom} (mesure {m.numero_mesure}, "
              f"{_date_txt(li)}, forage {m.profondeur_cm:.2f} cm)",
              "Profil : " + resume_segments(m.segments)]
    if m.segments and m.segments[0].debut_cm > _JOINT_CM:
        lignes.append(f"Analyse commençant à {m.segments[0].debut_cm:.2f} cm"
                      " : la surface de l'arbre est prise à ce point")
    fin = li.profondeur_analysee_cm
    if m.profondeur_cm - (m.segments[0].debut_cm if m.segments else 0.0) \
            > fin + _JOINT_CM:
        lignes.append(f"Analyse arrêtée à {fin:.2f} cm de la surface : "
                      "la suite du forage n'est pas mesurée")
    lignes.extend(profil.notes)
    return "\n".join(lignes)


def profil_du_sondage(li: LigneImport) -> List[SegmentProfil]:
    """Les tronçons analysés, tels que l'opérateur les a saisis (étape 3 :
    conservés dans le sondage pour le dessin et le diagnostic à venir)."""
    return [SegmentProfil(debut_cm=sg.debut_cm, fin_cm=sg.fin_cm,
                          nature=sg.nature, libelle=sg.libelle)
            for sg in li.segments]


def _source(li: LigneImport) -> str:
    m = li.triee.mesure
    return (f"PD-Tools Pro {li.nom} (mesure {m.numero_mesure}, "
            f"{_date_txt(li)})")


def _ecrire_arbre(arbre: Arbre, lignes: Sequence[LigneImport],
                  params: ParametresArbre, rapport: RapportImport) -> None:
    brin: Brin = arbre.brins[0]
    d_sur = float(params.diametre_sur_ecorce_cm or 0.0)
    # 1er passage : l'écorce ne dépend pas du rayon. Seules les écorces
    # MESURÉES (tronçon « Écorce » en tête) comptent.
    ecorces: Dict[int, float] = {}
    for li in lignes:
        p0 = convertir_profil(li.segments, 0.0)
        if p0.ecorce_mesuree:
            ecorces[id(li)] = p0.ecorce_cm
    # Écorce générale = médiane des écorces mesurées (rayon du bois
    # général) ; chaque direction mesurée garde son écorce locale exacte,
    # les autres suivent l'écorce de l'arbre (`Brin.ep_a_grade`).
    ep_gen = _mediane(list(ecorces.values()))
    brin.epaisseur_ecorce_cm = round(ep_gen, 4)
    sous = round(d_sur - 2.0 * ep_gen, 6)
    brin.diametre_sous_ecorce_cm = sous
    if brin.rayon_tronc_cm <= 0:
        brin.rayon_tronc_cm = sous / 2.0
    else:
        brin.set_rayon(sous / 2.0)
    if params.essence.strip() and not arbre.essence.strip():
        arbre.essence = params.essence.strip()
    hauteurs = [li.hauteur_cm for li in lignes if li.hauteur_cm is not None]
    ok, h, _msg = controler_hauteurs(hauteurs)
    if ok and h is not None:
        arbre.hauteur_sondage_cm = h
    # Écorces d'abord : une direction sans écorce mesurée lit celle de
    # l'arbre, interpolée entre TOUTES les directions mesurées.
    for li in lignes:
        assert li.grade is not None
        if id(li) in ecorces:
            brin.set_epaisseur_locale(li.grade, ecorces[id(li)])
    # Puis tous les Ø locaux : un Ø vaut sur tout l'axe (direction
    # opposée comprise), le rayon local d'un sondage ne doit plus bouger
    # une fois sa PRBS convertie.
    for li in lignes:
        assert li.grade is not None
        if li.diametre_sur_ecorce_cm and li.diametre_sur_ecorce_cm > 0:
            # Ø mesuré dans l'axe de CE sondage = Ø local de sa direction
            # (déduit de l'écorce locale, jamais de la PRBS).
            brin.set_diametre_local_sur_ecorce(
                li.grade, li.diametre_sur_ecorce_cm)
    for li in lignes:
        assert li.grade is not None
        g = li.grade
        brin.sondages = [s for s in brin.sondages if s.grade != g]
        r_loc = brin.rayon_a_grade(g)
        # 2e passage, au rayon local du bois de cette direction.
        profil = convertir_profil(li.segments, r_loc, brin.ep_a_grade(g))
        sain = min(profil.bois_sain_cm, r_loc)
        brin.sondages.append(Sondage(
            grade=g, bois_sain_cm=sain,
            bois_altere_cm=max(0.0, r_loc - sain),
            commentaire=_commentaire(li, profil),
            profil=profil_du_sondage(li),
            profondeur_forage_cm=li.profondeur_analysee_cm,
            profil_source=_source(li)))
        rapport.nb_sondages += 1
        if profil.degradation_externe_cm > 0:
            brin.degradations_externes.append(
                creer_degradation_externe(
                    g, profil.degradation_externe_cm,
                    profil.degradation_comprend_ecorce,
                    f"Import PD-Tools Pro {li.nom}"))
            rapport.nb_degradations += 1
    brin.sondages.sort(key=lambda s: s.grade)
    brin.renumeroter_sondages()
    brin.degradations_externes.sort(key=lambda dg: dg.grade_debut)
    brin.renumeroter_degradations()


def _recalculer_brin(brin: Brin) -> int:
    n = 0
    for s in brin.sondages:
        if not s.profil:
            continue
        r_loc = brin.rayon_a_grade(s.grade)
        if r_loc <= 0:
            continue
        p = convertir_profil(
            [Segment(sg.debut_cm, sg.fin_cm, sg.nature, sg.libelle)
             for sg in s.profil], r_loc, brin.ep_a_grade(s.grade))
        note = next((x for x in p.notes if x.startswith(
            NOTE_BOIS_SAIN_ADDITIONNE.split(" : ")[0])), None)
        # Sans bois sain derrière un défaut, la règle n'a rien changé.
        if note is None or p.bois_sain_cm <= s.bois_sain_cm + 0.01:
            continue
        s.bois_sain_cm = p.bois_sain_cm
        s.bois_altere_cm = max(0.0, r_loc - p.bois_sain_cm)
        if _NOTE_ILOTS_NON_COMPTES in s.commentaire:
            s.commentaire = s.commentaire.replace(
                _NOTE_ILOTS_NON_COMPTES, note)
        else:
            s.commentaire = "\n".join(
                x for x in (s.commentaire, note) if x)
        n += 1
    return n


def recalculer_bois_sain(chantier: Chantier) -> Tuple[int, List[str]]:
    """Applique la règle « tout le bois sain additionné » aux sondages déjà
    importés, depuis leur profil conservé (missions des versions ≤ 4.3).
    Les relevés archivés suivent, sinon l'évolution comparerait deux règles.
    Une PRBS retapée à la main n'a plus de profil : jamais touchée.

    ``(nombre de sondages modifiés, n° des arbres concernés)``."""
    total, arbres = 0, []
    for a in chantier.arbres:
        n = sum(_recalculer_brin(b)
                for x in [a, *(r.arbre for r in a.campagnes)]
                for b in x.brins)
        if n:
            total += n
            arbres.append(a.numero_arbre)
    return total, arbres


def _mediane(valeurs: List[float]) -> float:
    v = sorted(valeurs)
    if not v:
        return 0.0
    m = len(v) // 2
    return v[m] if len(v) % 2 else (v[m - 1] + v[m]) / 2.0


def creer_degradation_externe(grade: int, profondeur_cm: float,
                              comprend_ecorce: bool,
                              commentaire: str) -> DegradationExterne:
    """Dégradation externe d'un sondage dégradé dès l'écorce : limitée à
    cette seule direction et dessinée centrée dessus (décision Edwin,
    2026-12-12 — un arc de 25 gr toucherait aussi le sondage voisin)."""
    assert grade in GRADES
    return DegradationExterne(grade_debut=grade, grade_fin=grade,
                              profondeur_cm=profondeur_cm,
                              comprend_ecorce=comprend_ecorce,
                              commentaire=commentaire,
                              direction_unique=True)


def arbres_importables(lignes: Sequence[LigneImport],
                       params: Dict[str, ParametresArbre],
                       unite: Optional[str], chantier: Chantier
                       ) -> Tuple[List[str], Dict[str, List[str]]]:
    """``(arbres à importer, bloquants par arbre coché)``."""
    a_importer: List[str] = []
    bloques: Dict[str, List[str]] = {}
    for num, ls in grouper(lignes).items():
        p = params.get(num, ParametresArbre())
        if not p.importer:
            continue
        bloq, _av = problemes_arbre(num, ls, p, unite, chantier)
        if bloq:
            bloques[num] = bloq
        else:
            a_importer.append(num)
    return a_importer, bloques


def appliquer_import(chantier: Chantier, lignes: Sequence[LigneImport],
                     params: Dict[str, ParametresArbre],
                     unite: Optional[str]) -> RapportImport:
    """Écrit dans `chantier` les arbres cochés **sans aucun bloquant**.

    Refuse tout (`ValueError`) si un arbre coché est bloqué : le dialogue
    n'active « Importer » que quand tout est prêt, ce garde-fou le double.
    """
    a_importer, bloques = arbres_importables(lignes, params, unite, chantier)
    if bloques:
        raise ValueError("Import bloqué : " + "; ".join(
            f"arbre {n} ({', '.join(b)})" for n, b in bloques.items()))
    rapport = RapportImport()
    groupes = grouper(lignes)
    for num in a_importer:
        existant = arbre_existant(chantier, num)
        if existant is None:
            arbre = Arbre(numero_arbre=num)
            arbre.brins[0].rayon_tronc_cm = 0.0
            chantier.arbres.append(arbre)
            rapport.arbres_crees.append(num)
        else:
            arbre = existant
            rapport.arbres_completes.append(num)
        _ecrire_arbre(arbre, groupes[num], params[num], rapport)
    return rapport
