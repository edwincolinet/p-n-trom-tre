"""Reconstitution de la zone dégradée ENTRE les sondages (étape 5 de
l'import .rgp) — dessin seulement, jamais lu par le diagnostic.

Chaque direction sondée donne des intervalles radiaux de bois dégradé
(cm depuis la moelle) :

- sondage à profil importé : tronçons « dégradé » et « cavité » (fusionnés :
  la cavité ne se distingue qu'au dessin de la bande), rayon = R_ext −
  profondeur ; la partie du forage passée au-delà de la moelle renseigne la
  direction opposée, utilisée seulement si celle-ci n'a pas son propre
  sondage ;
- sondage saisi à la main : hypothèse historique de l'app, bois dégradé de
  la moelle jusqu'à R_local − PRBS ;
- direction sondée sans bois dégradé = intervalle vide (c'est une donnée).

Entre deux directions voisines renseignées, les intervalles sont
reconstitués selon la règle choisie (`REGLES`). Aucun secteur de plus de
200 gr (180°) sans sondage n'est reconstitué : on n'invente rien là où la
couverture est déjà jugée insuffisante (`diagnostic.couverture_insuffisante`).

Pur : géométrie en (grade, rayon cm) ; les renderers convertissent en
pixels (`polygones_px`).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Tuple, Union

from geometry import GRADES, polar_to_xy

if TYPE_CHECKING:
    from model import Arbre, Brin

Intervalle = Tuple[float, float]          # (rayon intérieur, rayon extérieur)
PointPolaire = Tuple[float, float]        # (grade, rayon cm)

REGLE_LINEAIRE = "lineaire"   # limites interpolées d'un sondage à l'autre
REGLE_PIRE = "pire"           # chaque secteur prend les deux voisins (union)
REGLE_PROCHE = "proche"       # chaque sondage jusqu'à mi-chemin du voisin
REGLES = (REGLE_LINEAIRE, REGLE_PIRE, REGLE_PROCHE)
REGLE_DEFAUT = REGLE_LINEAIRE

ECART_MAX_GRADES = 200.0      # au-delà : secteur non reconstitué
_PAS_GRADES = 2.0             # finesse des contours interpolés
_NATURES_DEGRADEES = ("degrade", "cavite")


# Un `Brin`, ou un `Arbre` mono-brin via ses propriétés-relais.
SectionLike = Union["Arbre", "Brin"]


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


def a_reconstituer(section: SectionLike) -> bool:
    """La reconstitution ne remplace le dessin classique de la cavité que
    pour une section qui porte au moins un profil importé."""
    return any(getattr(s, "profil", None) for s in section.sondages)


def intervalles_par_direction(section: SectionLike
                              ) -> Dict[int, List[Intervalle]]:
    """Grade → intervalles dégradés (rayons depuis la moelle, cm)."""
    r_ext_of: Callable[[float], float] = (
        getattr(section, "rayon_ext_a_grade", None) or section.rayon_a_grade)
    propres: Dict[int, List[Intervalle]] = {}
    traversees: Dict[int, List[Intervalle]] = {}
    for s in section.sondages:
        g = s.grade
        if g not in GRADES:
            continue
        profil = getattr(s, "profil", None)
        if not profil:
            r_loc = section.rayon_a_grade(g)
            alt = max(0.0, min(r_loc, r_loc - s.bois_sain_cm))
            propres[g] = [(0.0, alt)] if alt > 0 else []
            continue
        r_ext = r_ext_of(g)
        opp = int((g + 200) % 400)
        r_opp = r_ext_of(opp)
        ici: List[Intervalle] = []
        la_bas: List[Intervalle] = []
        for seg in profil:
            if seg.nature not in _NATURES_DEGRADEES:
                continue
            r0 = r_ext - seg.debut_cm      # côté surface
            r1 = r_ext - seg.fin_cm        # côté fond du forage
            if r0 > 0:
                ici.append((max(0.0, r1), r0))
            if r1 < 0:
                la_bas.append((max(0.0, -r0), min(r_opp, -r1)))
        propres[g] = _fusion(ici)
        if la_bas:
            traversees.setdefault(opp, []).extend(la_bas)
    for g, iv in traversees.items():
        if g not in propres:
            propres[g] = _fusion(iv)
    return propres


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


def _secteur(g0: float, g1: float, i0: Intervalle, i1: Intervalle
             ) -> List[PointPolaire]:
    """Polygone polaire entre g0 et g1, limites interpolées linéairement
    de i0 (en g0) à i1 (en g1)."""
    n = max(1, math.ceil((g1 - g0) / _PAS_GRADES))
    ext: List[PointPolaire] = []
    inte: List[PointPolaire] = []
    for k in range(n + 1):
        t = k / n
        g = g0 + (g1 - g0) * t
        ext.append((g, i0[1] + (i1[1] - i0[1]) * t))
        inte.append((g, i0[0] + (i1[0] - i0[0]) * t))
    return ext + inte[::-1]


def zones_reconstituees(section: SectionLike,
                        regle: str = REGLE_DEFAUT
                        ) -> List[List[PointPolaire]]:
    """Polygones (grade, rayon) de bois dégradé reconstitué entre les
    directions renseignées voisines. Vide si moins de deux directions."""
    data = intervalles_par_direction(section)
    grades = sorted(data)
    if len(grades) < 2:
        return []
    polys: List[List[PointPolaire]] = []
    for k, ga in enumerate(grades):
        gb = grades[(k + 1) % len(grades)]
        g1 = gb if gb > ga else gb + 400.0
        if g1 - ga > ECART_MAX_GRADES or g1 == ga:
            continue
        a, b = data[ga], data[gb]
        if regle == REGLE_PIRE:
            for iv in a + b:
                polys.append(_secteur(ga, g1, iv, iv))
        elif regle == REGLE_PROCHE:
            mi = (ga + g1) / 2.0
            for iv in a:
                polys.append(_secteur(ga, mi, iv, iv))
            for iv in b:
                polys.append(_secteur(mi, g1, iv, iv))
        else:
            mi = (ga + g1) / 2.0
            for ia, ib in _apparier(a, b):
                if ib[0] == ib[1]:           # vu en a seulement
                    polys.append(_secteur(ga, mi, ia, ib))
                elif ia[0] == ia[1]:         # vu en b seulement
                    polys.append(_secteur(mi, g1, ia, ib))
                else:
                    polys.append(_secteur(ga, g1, ia, ib))
    return [p for p in polys
            if any(r > 1e-9 for _g, r in p)]


def polygones_px(polys: List[List[PointPolaire]], cx: float, cy: float,
                 scale: float, rotation_grades: float = 0.0
                 ) -> List[List[Tuple[float, float]]]:
    return [[polar_to_xy(cx, cy, scale, r, g + rotation_grades)
             for g, r in poly] for poly in polys]
