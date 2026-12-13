"""
Lecture des mesures du pénétromètre IML (fichiers ``.rgp``) analysées dans
PD-Tools Pro — étape 1 de l'import de sondages (lecture seule, aucun effet
sur une mission).

Module **pur** (stdlib + `geometry.GRADES`) : aucun Tk, aucune dépendance
au modèle. Il lit un fichier, en extrait l'analyse de l'opérateur, découpe
le nom de la mesure et décide de ce qui est importable. Le dialogue
d'import et l'écriture dans la mission (étape 2) s'appuieront dessus.

**Format lu** : le ``.rgp`` JSON des firmwares récents (PD400, firmware
1.83 sur la campagne de référence). Les très anciens firmwares écrivent un
``.rgp`` *binaire* : refusé proprement (`RgpError`), jamais deviné. Le
texte est en Latin-1/CP1252 (« Bois degradé » y est écrit en 0xE9) : on
tente UTF-8, puis CP1252, puis Latin-1.

**Analyse de l'opérateur** : ``app.assessment`` = 6 emplacements
``start``/``stop`` (cm le long du forage, depuis la surface) / ``text``
(libellé LIBRE tapé dans PD-Tools Pro) / ``color``. Le libellé est
rapproché d'une nature connue (`nature_du_libelle`) ; un libellé inconnu
devient `NON_RECONNU` et est signalé — jamais classé au hasard.

**Unités** : profondeurs toujours lues en **cm** (le fichier ne porte
aucune unité ; l'affichage en pouces de PD-Tools Pro est une préférence
d'écran). Le diamètre (``header.diameter``) est le diamètre **sur
écorce** mesuré sur le terrain ; 0 = non renseigné → `None`.

**Direction et hauteur NE SONT JAMAIS lues dans la remarque** (décision
Edwin, 2026-12-12) : elles viennent des champs dédiés de PD-Tools Pro
(« Meßhöhe », « Meßrichtung »), sinon de la saisie du technicien dans le
dialogue. Ces champs sont ``app.object`` (5 textes) ; leur ordre est
**confirmé** sur un fichier rempli (2026-12-13) : hauteur (« 5 cm »,
« 1 m »), direction (« 345 grade », ou un nombre sans unité), essence,
lieu, « N°57 ». `interpreter_champs_objet` les lit en `ChampsObjet` ;
toute valeur illisible ou ambiguë reste vide (le technicien la saisit).
Une remarque dont le n° de sondage semble porter autre chose (« 59P1190 »)
est **signalée** pour correction.
"""

from __future__ import annotations

import json
import re
import statistics
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

from geometry import GRADES

# ----------------------------------------------------------------------
# Natures de segment
# ----------------------------------------------------------------------

ECORCE = "ecorce"
SAIN = "sain"
DEGRADE = "degrade"
CAVITE = "cavite"
NON_RECONNU = "non_reconnu"

NATURES = (ECORCE, SAIN, DEGRADE, CAVITE, NON_RECONNU)

# Libellés reconnus, après normalisation (minuscules, sans accents, espaces
# simples). Français (usage Silvavenir) + allemand (libellés d'origine de
# PD-Tools Pro : « Rinde », « Intakt »). Volontairement court : un libellé
# absent est signalé, l'opérateur corrige — pas de devinette.
_LIBELLES: Dict[str, str] = {
    "ecorce": ECORCE,
    "rinde": ECORCE,
    "bois sain": SAIN,
    "sain": SAIN,
    "intakt": SAIN,
    "bois degrade": DEGRADE,
    "degrade": DEGRADE,
    "bois altere": DEGRADE,
    "altere": DEGRADE,
    "cavite": CAVITE,
}

# Une mesure de N° de sondage à plus de 2 chiffres (« 59P1190 ») est
# suspecte : en pratique un arbre porte rarement plus de 16 sondages.
_NUMERO_SONDAGE_MAX_CHIFFRES = 2

# Écart (cm) en dessous duquel deux segments consécutifs sont jugés
# jointifs : PD-Tools Pro arrondit au 1/100 de cm.
_TOLERANCE_JOINT_CM = 0.05

# Tolérance de plan de coupe (décision Edwin 2026-12-12) : une section
# n'est dessinable que si tous ses sondages sont à la même hauteur ; un
# écart max − min strictement inférieur à 5 cm est accepté.
TOLERANCE_HAUTEUR_CM = 5.0

# 400 gr = 360°.
_GRADES_PAR_DEGRE = 400.0 / 360.0

UNITE_DEGRE = "degre"
UNITE_GRADE = "grade"


class RgpError(ValueError):
    """Fichier illisible ou d'un format non pris en charge."""


# ----------------------------------------------------------------------
# Structures
# ----------------------------------------------------------------------

@dataclass(frozen=True)
class Segment:
    """Un tronçon de l'analyse, le long du forage (cm depuis la surface)."""
    debut_cm: float
    fin_cm: float
    nature: str          # une des `NATURES`
    libelle: str         # texte tapé par l'opérateur, tel quel

    @property
    def longueur_cm(self) -> float:
        return max(0.0, self.fin_cm - self.debut_cm)


@dataclass(frozen=True)
class NomMesure:
    """Découpage de la remarque « <arbre>P<n°>[suffixe] »."""
    arbre: str
    numero: Optional[int]
    suffixe: str
    est_ref: bool
    anomalie: str = ""   # vide si le nom est conforme


@dataclass(frozen=True)
class ChampsObjet:
    """Champs « objet » de PD-Tools Pro, interprétés (tous facultatifs)."""
    hauteur_cm: Optional[float] = None
    direction: Optional[float] = None       # nombre tel que saisi
    unite_direction: Optional[str] = None   # `UNITE_*` ; None = non précisée
    essence: str = ""
    lieu: str = ""
    numero_arbre: str = ""                  # « 57 » (sans « N° »)


def diametre_traverse_cm(segments: List["Segment"]) -> Optional[float]:
    """Diamètre **sur écorce** réellement mesuré par un forage traversant.

    Un forage qui ressort de l'autre côté se termine par un segment
    « Écorce » (après du bois) : sa fin est alors la mesure de l'outil, le
    long de l'axe du sondage. `None` si le forage ne traverse pas."""
    if len(segments) < 2 or segments[-1].nature != ECORCE:
        return None
    if all(s.nature == ECORCE for s in segments):
        return None
    return segments[-1].fin_cm if segments[-1].fin_cm > 0 else None


@dataclass
class MesureRgp:
    """Une mesure lue dans un ``.rgp`` (aucune interprétation métier)."""
    chemin: str
    numero_mesure: int           # n° séquentiel de l'appareil
    id_campagne: str             # « ID-Nummer » (ex. POISSY)
    remarque: str                # nom saisi (ex. 732P3REF)
    nom: NomMesure
    date: Optional[datetime]
    profondeur_cm: float         # profondeur forée
    longueur_meche_cm: float     # longueur utile de l'appareil
    inclinaison_deg: Optional[float]
    diametre_sur_ecorce_cm: Optional[float]
    segments: List[Segment] = field(default_factory=list)
    champs_objet: Tuple[str, ...] = ()
    firmware: str = ""

    @property
    def objet(self) -> ChampsObjet:
        """Champs objet interprétés (vides si le fichier n'en porte pas)."""
        return interpreter_champs_objet(self.champs_objet)

    @property
    def diametre_mesure_outil_cm(self) -> Optional[float]:
        """Ø sur écorce mesuré par l'outil (forage traversant), sinon None."""
        return diametre_traverse_cm(self.segments)

    @property
    def analysee(self) -> bool:
        """Vrai si l'opérateur a saisi au moins un segment."""
        return bool(self.segments)

    @property
    def libelles_non_reconnus(self) -> List[str]:
        return [s.libelle for s in self.segments if s.nature == NON_RECONNU]


# ----------------------------------------------------------------------
# Libellés et noms
# ----------------------------------------------------------------------

def _normaliser(texte: str) -> str:
    sans_accents = "".join(
        c for c in unicodedata.normalize("NFKD", texte)
        if not unicodedata.combining(c))
    return " ".join(sans_accents.lower().split())


def nature_du_libelle(libelle: str) -> str:
    """Nature (`ECORCE`, `SAIN`…) d'un libellé libre ; `NON_RECONNU` sinon."""
    return _LIBELLES.get(_normaliser(libelle), NON_RECONNU)


_RE_NOM = re.compile(r"^(?P<arbre>.*?\d.*?)[Pp](?P<num>\d+)(?P<suffixe>.*)$")
# Sondage de référence sans n° : « 57 PREF », « 57 PREF2 » (arbre + P + REF[n]).
_RE_NOM_REF = re.compile(
    r"^(?P<arbre>.*?\d)\s*[Pp](?P<ref>REF\d*)\s*$", re.IGNORECASE)
_RE_SUFFIXE_REF = re.compile(r"REF\d*", re.IGNORECASE)


def decouper_nom(remarque: str) -> NomMesure:
    """Découpe « 732P3REF » en arbre « 732 », sondage 3, suffixe « REF ».

    Une référence peut aussi n'avoir pas de n° (« 57 PREF », « 57 PREF2 ») :
    arbre « 57 », sans n° de sondage, `est_ref` vrai.

    Ne lit **jamais** de direction dans le nom : « 59P1190 » donne le
    sondage 1190, marqué en anomalie pour que le technicien corrige.
    """
    brut = remarque.strip()
    r = _RE_NOM_REF.match(brut)
    if r is not None:
        return NomMesure(arbre=r.group("arbre").strip(), numero=None,
                         suffixe=r.group("ref").upper(), est_ref=True)
    m = _RE_NOM.match(brut)
    if m is None:
        return NomMesure(arbre=brut, numero=None, suffixe="", est_ref=False,
                         anomalie="Nom non conforme (attendu : arbre + P + "
                                  "n° de sondage, ex. 732P1)")
    arbre = m.group("arbre").strip()
    num_txt = m.group("num")
    suffixe = m.group("suffixe").strip()
    est_ref = _RE_SUFFIXE_REF.fullmatch(suffixe) is not None
    anomalie = ""
    if len(num_txt) > _NUMERO_SONDAGE_MAX_CHIFFRES:
        anomalie = (f"N° de sondage « {num_txt} » suspect : la remarque "
                    "semble contenir autre chose (direction ?) — à corriger")
    elif suffixe and not est_ref:
        anomalie = f"Suffixe « {suffixe} » inattendu après le n° de sondage"
    return NomMesure(arbre=arbre, numero=int(num_txt), suffixe=suffixe,
                     est_ref=est_ref, anomalie=anomalie)


_RE_QUANTITE = re.compile(r"^([-+]?\d+(?:[.,]\d+)?)\s*(\S*)$")
_UNITES_LONGUEUR_CM = {"cm": 1.0, "m": 100.0, "mm": 0.1}
_UNITES_GRADE = {"grade", "grades", "gr", "gon", "g"}
_UNITES_DEGRE = {"degre", "degres", "deg", "\u00b0"}


def _quantite(texte: str) -> Optional[Tuple[float, str]]:
    """« 5 cm » → (5.0, « cm ») ; « 10 » → (10.0, «  ») ; sinon None."""
    m = _RE_QUANTITE.match(_normaliser(texte))
    if m is None:
        return None
    return float(m.group(1).replace(",", ".")), m.group(2)


def interpreter_champs_objet(champs: Tuple[str, ...]) -> ChampsObjet:
    """Interprète ``app.object`` : [hauteur, direction, essence, lieu, N°].

    Hauteur convertie en **cm** (« 1 m » → 100) ; sans unité elle reste
    vide (ambiguë). Direction : nombre + unité si elle est écrite
    (« 345 grade », « 270° »), sinon unité `None` — c'est au technicien
    de la préciser. Un fichier qui n'a pas exactement 5 champs n'est pas
    interprété.
    """
    if len(champs) != 5:
        return ChampsObjet()
    hauteur = None
    q = _quantite(champs[0])
    if q is not None and q[1] in _UNITES_LONGUEUR_CM and q[0] >= 0:
        hauteur = round(q[0] * _UNITES_LONGUEUR_CM[q[1]], 4)
    direction: Optional[float] = None
    unite: Optional[str] = None
    q = _quantite(champs[1])
    if q is not None and q[1] in ({""} | _UNITES_GRADE | _UNITES_DEGRE):
        direction = q[0]
        if q[1] in _UNITES_GRADE:
            unite = UNITE_GRADE
        elif q[1] in _UNITES_DEGRE:
            unite = UNITE_DEGRE
    num = champs[4].strip()
    num = re.sub(r"^(n\s*[\u00b0\u00ba]?|no\.?)\s*", "", num,
                 flags=re.IGNORECASE).strip()
    return ChampsObjet(hauteur_cm=hauteur, direction=direction,
                       unite_direction=unite, essence=champs[2].strip(),
                       lieu=champs[3].strip(), numero_arbre=num)


# ----------------------------------------------------------------------
# Lecture
# ----------------------------------------------------------------------

def _decoder(octets: bytes) -> str:
    for enc in ("utf-8", "cp1252"):
        try:
            return octets.decode(enc)
        except UnicodeDecodeError:
            continue
    return octets.decode("latin-1")   # ne peut pas échouer


def _float(v: Any, defaut: float = 0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return defaut


def _date(h: Dict[str, Any]) -> Optional[datetime]:
    try:
        return datetime(int(h["dateYear"]), int(h["dateMonth"]),
                        int(h["dateDay"]), int(h.get("timeHour", 0)),
                        int(h.get("timeMinute", 0)),
                        int(h.get("timeSecond", 0)))
    except (KeyError, TypeError, ValueError):
        return None


def _segments(assessment: Any) -> List[Segment]:
    if not isinstance(assessment, dict):
        return []
    starts = assessment.get("start") or []
    stops = assessment.get("stop") or []
    textes = assessment.get("text") or []
    out: List[Segment] = []
    for debut, fin, texte in zip(starts, stops, textes):
        libelle = str(texte or "").strip()
        d, f = _float(debut), _float(fin)
        if not libelle and f <= d:
            continue   # emplacement vide
        if f < d:
            d, f = f, d
        out.append(Segment(debut_cm=d, fin_cm=f,
                           nature=nature_du_libelle(libelle),
                           libelle=libelle))
    out.sort(key=lambda s: (s.debut_cm, s.fin_cm))
    return out


def lire_rgp(chemin: "str | Path") -> MesureRgp:
    """Lit un ``.rgp`` JSON. Lève `RgpError` si le fichier n'est pas lisible."""
    p = Path(chemin)
    try:
        octets = p.read_bytes()
    except OSError as e:
        raise RgpError(f"Lecture impossible : {e}") from e
    try:
        data = json.loads(_decoder(octets))
    except json.JSONDecodeError as e:
        raise RgpError(
            "Format non reconnu (fichier .rgp binaire d'un ancien firmware, "
            "ou fichier endommagé)") from e
    if not isinstance(data, dict) or not isinstance(data.get("header"), dict):
        raise RgpError("Format non reconnu : en-tête de mesure absent")
    h: Dict[str, Any] = data["header"]
    app = data.get("app") if isinstance(data.get("app"), dict) else {}
    assert isinstance(app, dict)
    remarque = str(h.get("remark") or "").strip()
    diametre = _float(h.get("diameter"))
    inclinaison = h.get("tiltAngle") if h.get("tiltOn") else None
    objets = app.get("object")
    return MesureRgp(
        chemin=str(p),
        numero_mesure=int(_float(h.get("number"))),
        id_campagne=str(h.get("idNumber") or "").strip(),
        remarque=remarque,
        nom=decouper_nom(remarque),
        date=_date(h),
        profondeur_cm=_float(h.get("depthMsmt")),
        longueur_meche_cm=_float(h.get("deviceLength")),
        inclinaison_deg=None if inclinaison is None else _float(inclinaison),
        diametre_sur_ecorce_cm=diametre if diametre > 0 else None,
        segments=_segments(app.get("assessment")),
        champs_objet=tuple(str(o or "") for o in objets)
        if isinstance(objets, list) else (),
        firmware=str(h.get("verFirmware") or ""),
    )


# ----------------------------------------------------------------------
# Contrôles d'une mesure et tri d'un lot
# ----------------------------------------------------------------------

def anomalies_segments(m: MesureRgp) -> List[str]:
    """Avertissements NON bloquants sur l'analyse d'une mesure."""
    out: List[str] = []
    for lib in m.libelles_non_reconnus:
        out.append(f"Libellé « {lib or '(vide)'} » non reconnu")
    segs = m.segments
    if segs and segs[0].debut_cm > _TOLERANCE_JOINT_CM:
        out.append(f"Analyse commençant à {segs[0].debut_cm:.2f} cm "
                   "(début du forage non analysé)")
    for a, b in zip(segs, segs[1:]):
        if b.debut_cm > a.fin_cm + _TOLERANCE_JOINT_CM:
            out.append(f"Trou non analysé entre {a.fin_cm:.2f} et "
                       f"{b.debut_cm:.2f} cm")
        elif b.debut_cm < a.fin_cm - _TOLERANCE_JOINT_CM:
            out.append(f"Segments qui se chevauchent entre {b.debut_cm:.2f} "
                       f"et {a.fin_cm:.2f} cm")
    return out


@dataclass
class MesureTriee:
    """Une mesure et la décision d'import proposée au technicien."""
    mesure: MesureRgp
    importee: bool
    motif_exclusion: str = ""
    avertissements: List[str] = field(default_factory=list)


def trier_lot(mesures: Iterable[MesureRgp]) -> List[MesureTriee]:
    """Propose une décision d'import pour chaque mesure du lot.

    Exclusions automatiques (réversibles dans le dialogue) :
    - sondage de **référence** (suffixe REF) ;
    - **aucune analyse** saisie (cas de l'aiguille éjectée) ;
    - **doublon** de nom : on garde la mesure analysée la plus récente.

    L'ordre d'entrée est conservé.
    """
    liste = list(mesures)
    # Gagnant par nom (insensible à la casse) parmi les mesures analysées
    # non-REF : la plus récente (date, puis n° de mesure de l'appareil).
    gagnants: Dict[str, int] = {}
    for i, m in enumerate(liste):
        if m.nom.est_ref or not m.analysee:
            continue
        cle = m.remarque.upper()
        j = gagnants.get(cle)
        if j is None or _plus_recente(m, liste[j]):
            gagnants[cle] = i
    out: List[MesureTriee] = []
    for i, m in enumerate(liste):
        avert = []
        if m.nom.anomalie:
            avert.append(m.nom.anomalie)
        avert.extend(anomalies_segments(m))
        if m.nom.est_ref:
            motif = "Sondage de référence (REF)"
        elif not m.analysee:
            motif = "Aucune analyse saisie dans PD-Tools Pro"
        elif gagnants.get(m.remarque.upper()) != i:
            motif = "Doublon : une mesure plus récente porte le même nom"
        else:
            motif = ""
        out.append(MesureTriee(mesure=m, importee=not motif,
                               motif_exclusion=motif,
                               avertissements=avert))
    return out


def _plus_recente(a: MesureRgp, b: MesureRgp) -> bool:
    cle_a = (a.date or datetime.min, a.numero_mesure)
    cle_b = (b.date or datetime.min, b.numero_mesure)
    return cle_a > cle_b


def regrouper_par_arbre(
        triees: Iterable[MesureTriee]) -> Dict[str, List[MesureTriee]]:
    """Regroupe par n° d'arbre (ordre de première apparition)."""
    out: Dict[str, List[MesureTriee]] = {}
    for t in triees:
        out.setdefault(t.mesure.nom.arbre, []).append(t)
    return out


# ----------------------------------------------------------------------
# Direction et hauteur (saisies du technicien)
# ----------------------------------------------------------------------

def direction_en_grades(valeur: float, unite: str) -> float:
    """Convertit une direction saisie en grades, ramenée dans [0, 400[."""
    if unite == UNITE_DEGRE:
        g = valeur * _GRADES_PAR_DEGRE
    elif unite == UNITE_GRADE:
        g = valeur
    else:
        raise ValueError(f"Unité d'angle inconnue : {unite!r}")
    return g % 400.0


def direction_la_plus_proche(grades: float) -> Tuple[int, float]:
    """Direction du logiciel (16 grades, pas de 25) la plus proche, et
    l'écart en grades (0 si la saisie tombe pile sur une direction).

    À égale distance, la direction de plus petit grade l'emporte : le
    technicien confirme de toute façon le « mappage » dans le dialogue.
    """
    g = grades % 400.0
    meilleur = min(GRADES, key=lambda d: (_ecart_circulaire(g, d), d))
    return meilleur, _ecart_circulaire(g, meilleur)


def _ecart_circulaire(a: float, b: float) -> float:
    d = abs(a - b) % 400.0
    return min(d, 400.0 - d)


def controler_hauteurs(
        hauteurs_cm: Iterable[Optional[float]],
        tolerance_cm: float = TOLERANCE_HAUTEUR_CM,
) -> Tuple[bool, Optional[float], str]:
    """Contrôle que les sondages d'un arbre sont dans un même plan.

    Renvoie ``(ok, hauteur_retenue, message)`` :
    - une hauteur manquante → ``ok=False`` (à saisir) ;
    - écart max − min ≥ `tolerance_cm` → ``ok=False`` (import bloqué) ;
    - sinon ``ok=True`` et la hauteur retenue = la **médiane**.
    """
    liste = list(hauteurs_cm)
    if not liste:
        return False, None, "Aucun sondage"
    if any(h is None for h in liste):
        return False, None, "Hauteur de mesure à renseigner"
    valeurs = [float(h) for h in liste if h is not None]
    ecart = max(valeurs) - min(valeurs)
    if ecart >= tolerance_cm:
        return (False, None,
                f"Sondages hors d'un même plan : hauteurs de {min(valeurs):g} "
                f"à {max(valeurs):g} cm (écart {ecart:g} cm, tolérance < "
                f"{tolerance_cm:g} cm)")
    return True, float(statistics.median(valeurs)), ""
