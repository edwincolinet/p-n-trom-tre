"""Reconstitution de la zone dégradée ENTRE les sondages (étape 5 de
l'import .rgp) — dessin seulement, jamais lu par le diagnostic.

Chaque direction sondée donne, par catégorie, des intervalles radiaux
(cm depuis la moelle) :

- `NATURE_DEGRADE` (bois dégradé) et `NATURE_CAVITE` (cavité), gardés
  séparés jusqu'au dessin ;
- `NON_MESURE` : partie entre le fond d'un forage qui n'atteint pas la
  moelle et ce que renseigne le sondage opposé (rien → jusqu'à la moelle).

Sources :

- sondage à profil importé : rayon = R_ext − profondeur le long du forage ;
  la partie passée au-delà de la moelle renseigne la direction opposée
  quand celle-ci n'a pas de sondage, ou quand le sien n'atteint pas la
  moelle (décision Edwin 2026-12) : elle compte alors de la moelle jusqu'au
  fond du forage opposé, le forage propre restant seul juge au-dessus ;
- sondage saisi à la main : hypothèse historique de l'app, bois dégradé de
  la moelle jusqu'à R_local − PRBS ;
- direction sondée sans bois dégradé = intervalle vide (c'est une donnée).

Entre deux directions voisines renseignées, chaque catégorie est
reconstituée selon la règle choisie (`REGLES`, linéaire par défaut —
décision Edwin 2026-12). Aucun secteur de plus de 200 gr (180°) sans
sondage n'est reconstitué : on n'invente rien là où la couverture est déjà
jugée insuffisante (`diagnostic.couverture_insuffisante`).

Pur : géométrie en (grade, rayon cm) ; les renderers convertissent en
pixels (`polygones_px`).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Tuple, Union

from geometry import GRADES, polar_to_xy
from model import NATURE_CAVITE, NATURE_DEGRADE

if TYPE_CHECKING:
    from model import Arbre, Brin

Intervalle = Tuple[float, float]          # (rayon intérieur, rayon extérieur)
PointPolaire = Tuple[float, float]        # (grade, rayon cm)
Polygone = List[PointPolaire]

REGLE_LINEAIRE = "lineaire"   # limites interpolées d'un sondage à l'autre
REGLE_PIRE = "pire"           # chaque secteur prend les deux voisins (union)
REGLE_PROCHE = "proche"       # chaque sondage jusqu'à mi-chemin du voisin
REGLES = (REGLE_LINEAIRE, REGLE_PIRE, REGLE_PROCHE)
REGLE_DEFAUT = REGLE_LINEAIRE

NON_MESURE = "non_mesure"
#: Catégories reconstituées, dans l'ordre de dessin (la dernière par-dessus :
#: une partie non mesurée n'est jamais recouverte par une extrapolation).
CATEGORIES = (NATURE_DEGRADE, NATURE_CAVITE, NON_MESURE)

ECART_MAX_GRADES = 200.0      # au-delà : secteur non reconstitué
_PAS_GRADES = 2.0             # finesse des contours interpolés


# Un `Brin`, ou un `Arbre` mono-brin via ses propriétés-relais.
SectionLike = Union["Arbre", "Brin"]
Donnees = Dict[str, List[Intervalle]]


def _fusion(intervalles: List[Intervalle]) -> List[Intervalle]:
    """Trie (extérieur → intérieur) et fusionne les intervalles qui se
    touchent."""
    iv = sorted((a, b) for a, b in intervalles if b - a > 1e-9)
    out: List[Intervalle] = []
    for a, b in iv:
        if out and a <= out[-1][1] + 1e-9:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return sorted(out, key=lambda x: -x[1])


def _vide() -> Donnees:
    return {c: [] for c in CATEGORIES}


def a_reconstituer(section: SectionLike) -> bool:
    """La reconstitution ne remplace le dessin classique de la cavité que
    pour une section qui porte au moins un profil importé."""
    return any(getattr(s, "profil", None) for s in section.sondages)


def _profondeur_forage(s: object) -> float:
    prof = getattr(s, "profondeur_forage_cm", None)
    if prof is not None and prof > 0:
        return float(prof)
    return max((seg.fin_cm for seg in getattr(s, "profil", [])),
               default=0.0)


def intervalles_par_direction(section: SectionLike
                              ) -> Dict[int, Donnees]:
    """Grade → catégorie → intervalles (rayons depuis la moelle, cm)."""
    r_ext_of: Callable[[float], float] = (
        getattr(section, "rayon_ext_a_grade", None) or section.rayon_a_grade)
    propres: Dict[int, Donnees] = {}
    fond: Dict[int, float] = {}          # rayon du fond du forage propre
    traversees: Dict[int, Donnees] = {}
    couverture: Dict[int, float] = {}    # jusqu'où la traversée renseigne
    for s in section.sondages:
        g = s.grade
        if g not in GRADES:
            continue
        profil = getattr(s, "profil", None)
        if not profil:
            r_loc = section.rayon_a_grade(g)
            alt = max(0.0, min(r_loc, r_loc - s.bois_sain_cm))
            d = _vide()
            if alt > 0:
                d[NATURE_DEGRADE] = [(0.0, alt)]
            propres[g] = d
            fond[g] = 0.0
            continue
        r_ext = r_ext_of(g)
        opp = int((g + 200) % 400)
        r_opp = r_ext_of(opp)
        ici, la_bas = _vide(), _vide()
        for seg in profil:
            if seg.nature not in (NATURE_DEGRADE, NATURE_CAVITE):
                continue
            r0 = r_ext - seg.debut_cm      # côté surface
            r1 = r_ext - seg.fin_cm        # côté fond du forage
            if r0 > 0:
                ici[seg.nature].append((max(0.0, r1), r0))
            if r1 < 0:
                la_bas[seg.nature].append((max(0.0, -r0), min(r_opp, -r1)))
        propres[g] = {c: _fusion(v) for c, v in ici.items()}
        r_fond = r_ext - _profondeur_forage(s)
        fond[g] = max(0.0, r_fond)
        if r_fond < 0:
            couverture[opp] = max(couverture.get(opp, 0.0),
                                  min(r_opp, -r_fond))
            t = traversees.setdefault(opp, _vide())
            for c, v in la_bas.items():
                t[c].extend(v)
    out: Dict[int, Donnees] = {}
    for g in set(propres) | set(traversees):
        if g not in propres:                  # direction sans sondage
            out[g] = {c: _fusion(v) for c, v in traversees[g].items()}
            continue
        d = {c: list(v) for c, v in propres[g].items()}
        r_f = fond[g]
        if r_f > 0:                           # forage arrêté avant la moelle
            c_tr = min(couverture.get(g, 0.0), r_f)
            for c, v in traversees.get(g, _vide()).items():
                d[c].extend((a, min(b, r_f)) for a, b in v if a < r_f)
            if r_f > c_tr:
                d[NON_MESURE].append((c_tr, r_f))
        out[g] = {c: _fusion(v) for c, v in d.items()}
    return out


def degradation_reconstituee(section: SectionLike, deg: object) -> bool:
    """Vrai si une dégradation externe « 1 direction » posée par l'import
    d'un profil est déjà dessinée par la reconstitution : le tronçon
    dégradé dès l'écorce y figure, étalé vers les voisins. Les renderers ne
    dessinent alors pas en plus son secteur (± 12,5 gr), qui se mêlait à
    l'étalement en escalier (choix Edwin 2026-12-17). Dessin seulement : la
    dégradation reste comptée dans le diagnostic."""
    if (not getattr(deg, "direction_unique", False)
            or getattr(deg, "recouverte", False)):
        return False
    g = getattr(deg, "grade_debut", None)
    return any(s.grade == g and getattr(s, "profil", None)
               for s in section.sondages)


def _apparier(a: List[Intervalle], b: List[Intervalle]
              ) -> List[Tuple[Intervalle, Intervalle]]:
    """Associe les intervalles de deux directions voisines par recouvrement
    (le plus grand d'abord). Un intervalle sans partenaire est apparié à un
    intervalle nul (son milieu) : il s'effile et s'éteint à mi-chemin du
    voisin (`zones_reconstituees`), sans traverser tout le secteur."""
    paires: List[Tuple[Intervalle, Intervalle]] = []
    libres_b = list(b)
    for ia in a:
        meilleur: Optional[Intervalle] = None
        meilleur_rec = 0.0
        for ib in libres_b:
            rec = min(ia[1], ib[1]) - max(ia[0], ib[0])
            if rec > meilleur_rec:
                meilleur, meilleur_rec = ib, rec
        if meilleur is not None:
            libres_b.remove(meilleur)
            paires.append((ia, meilleur))
        else:
            m = (ia[0] + ia[1]) / 2.0
            paires.append((ia, (m, m)))
    for ib in libres_b:
        m = (ib[0] + ib[1]) / 2.0
        paires.append(((m, m), ib))
    return paires


def _secteur_borne(g0: float, g1: float, i0: Intervalle, i1: Intervalle,
             limite: Optional[Callable[[float], float]] = None
             ) -> List[PointPolaire]:
    """Polygone polaire entre g0 et g1, limites interpolées linéairement
    de i0 (en g0) à i1 (en g1), **bornées par `limite(grade)`** (rayon du
    bois) : le contour de l'arbre est lissé par cosinus, une interpolation
    linéaire entre deux rayons différents le dépasserait par endroits."""
    n = max(1, math.ceil((g1 - g0) / _PAS_GRADES))
    ext: List[PointPolaire] = []
    inte: List[PointPolaire] = []
    for k in range(n + 1):
        t = k / n
        g = g0 + (g1 - g0) * t
        r_ext = i0[1] + (i1[1] - i0[1]) * t
        r_int = i0[0] + (i1[0] - i0[0]) * t
        if limite is not None:
            plafond = limite(g)
            r_ext, r_int = min(r_ext, plafond), min(r_int, plafond)
        ext.append((g, r_ext))
        inte.append((g, r_int))
    return ext + inte[::-1]


def _zones(data: Dict[int, List[Intervalle]], regle: str,
           limite: Optional[Callable[[float], float]] = None,
           limite_ecorce: Optional[Callable[[float], float]] = None
           ) -> List[Polygone]:
    """Polygones reconstitués. Avec `limite_ecorce` (rayon extérieur),
    seuls les secteurs dont un bout dépasse le bois (`limite`) sont rendus,
    bornés à l'écorce : la partie de la dégradation qui traverse l'écorce
    (profil sans tronçon « Écorce », dégradé dès la surface)."""
    grades = sorted(data)
    if len(grades) < 2:
        return []
    def _secteur(g0: float, g1: float, i0: Intervalle, i1: Intervalle,
                 lim: Optional[Callable[[float], float]]
                 ) -> List[PointPolaire]:
        if limite_ecorce is None or lim is None:
            return _secteur_borne(g0, g1, i0, i1, lim)
        if not (i0[1] > lim(g0 % 400.0) + 1e-6
                or i1[1] > lim(g1 % 400.0) + 1e-6):
            return []                  # reste dans le bois
        return _secteur_borne(g0, g1, i0, i1, limite_ecorce)

    polys: List[Polygone] = []
    for k, ga in enumerate(grades):
        gb = grades[(k + 1) % len(grades)]
        g1 = gb if gb > ga else gb + 400.0
        if g1 - ga > ECART_MAX_GRADES or g1 == ga:
            continue
        a, b = data[ga], data[gb]
        if regle == REGLE_PIRE:
            for iv in a + b:
                polys.append(_secteur(ga, g1, iv, iv, limite))
        elif regle == REGLE_PROCHE:
            mi = (ga + g1) / 2.0
            for iv in a:
                polys.append(_secteur(ga, mi, iv, iv, limite))
            for iv in b:
                polys.append(_secteur(mi, g1, iv, iv, limite))
        else:
            mi = (ga + g1) / 2.0
            for ia, ib in _apparier(a, b):
                if ib[0] == ib[1]:           # vu en a seulement
                    polys.append(_secteur(ga, mi, ia, ib, limite))
                elif ia[0] == ia[1]:         # vu en b seulement
                    polys.append(_secteur(mi, g1, ia, ib, limite))
                else:
                    polys.append(_secteur(ga, g1, ia, ib, limite))
    return [p for p in polys
            if p and any(r > 1e-9 for _g, r in p)]


def zones_par_categorie(section: SectionLike,
                        regle: str = REGLE_DEFAUT
                        ) -> Dict[str, List[Polygone]]:
    """Catégorie (`CATEGORIES`) → polygones (grade, rayon) reconstitués
    entre les directions renseignées voisines. Chaque catégorie est
    interpolée à part ; listes vides si moins de deux directions."""
    data = intervalles_par_direction(section)
    return {c: _zones({g: d[c] for g, d in data.items()}, regle,
                      section.rayon_a_grade)
            for c in CATEGORIES}


def zones_alterees(section: SectionLike,
                   regle: str = REGLE_DEFAUT) -> List[Polygone]:
    """Zone altérée (bois dégradé ∪ cavité) reconstituée d'UN SEUL tenant :
    les deux catégories sont réunies direction par direction AVANT
    l'interpolation. Pour comparer deux campagnes (dessin d'évolution) : une
    cavité qui gagne sur le bois dégradé ne change pas la zone altérée,
    alors que la réunion des deux catégories interpolées séparément
    bougerait entre les sondages."""
    data = intervalles_par_direction(section)
    return _zones({g: _fusion(d[NATURE_DEGRADE] + d[NATURE_CAVITE])
                   for g, d in data.items()}, regle, section.rayon_a_grade)


def zones_dans_ecorce(section: SectionLike,
                      regle: str = REGLE_DEFAUT
                      ) -> Dict[str, List[Polygone]]:
    """Bois dégradé / cavité qui traversent l'écorce : profil sans tronçon
    « Écorce » dégradé dès la surface (écorce dégradée, décision Edwin
    2026-12-17). Mêmes secteurs que `zones_par_categorie`, bornés au rayon
    extérieur ; à dessiner APRÈS l'écorce, sinon elle paraît saine
    par-dessus la dégradation."""
    data = intervalles_par_direction(section)
    ext = getattr(section, "rayon_ext_a_grade", None)
    if ext is None:
        return {c: [] for c in (NATURE_DEGRADE, NATURE_CAVITE)}
    return {c: _zones({g: d[c] for g, d in data.items()}, regle,
                      section.rayon_a_grade, ext)
            for c in (NATURE_DEGRADE, NATURE_CAVITE)}


def polygones_px(polys: List[List[PointPolaire]], cx: float, cy: float,
                 scale: float, rotation_grades: float = 0.0
                 ) -> List[List[Tuple[float, float]]]:
    return [[polar_to_xy(cx, cy, scale, r, g + rotation_grades)
             for g, r in poly] for poly in polys]
