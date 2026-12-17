"""
Rendu PIL de la comparaison inter-missions (ré-inspection) :

- `render_evolution_section_brin` : la « section d'évolution » (progression,
  recouvrement, écarts de mesure, bois neuf) ;
- `render_evolution_pngs` : export PNG « rapport », un fichier par brin ;
- `metric_rows` / `verdict_couleur` : partagés avec l'onglet et le PDF
  (`fiche_evolution`).

Module sans Tk (PIL pur). Les calculs viennent de `diagnostic_comparaison`
(`ComparaisonDetail`, `verdict_evolution`).
"""

from __future__ import annotations

import dataclasses
import math
from typing import TYPE_CHECKING, Any, List, Optional, Tuple, cast

import angle_units
from campagnes import cal_depuis
from diagnostic import detail_profils
from diagnostic_comparaison import (
    comparaison_par_brin,
    evolution_degradation,
)
from evolution import (
    TOLERANCE_PROFIL_CM,
    degradations_reference_recalees,
    hauteurs_incompatibles,
)
from geometry import (
    GRADES,
    cal_outline,
    cavity_polygon,
    contour_polygon,
    degradation_externe_outline,
    hachures,
)
from i18n import _
from model import NATURE_CAVITE, NATURE_DEGRADE
from palette import (
    COLOR_BARK,
    COLOR_CAVITE,
    COLOR_MUTED,
    COLOR_NON_MESURE,
    COLOR_NON_MESURE_TRAIT,
    COLOR_RENDER_ACCENT,
    COLOR_ROT,
    COLOR_WOOD,
)
from pil_render import (
    BULLET_RADIUS_PX,
    HACHURE_PAS_PX,
    HACHURE_TRAIT_PX,
    _draw_horizontal_legend_pil,
    _margin_top_titre,
    _pil_draw_cardinales,
    _pil_draw_cernes,
    _pil_draw_echelle_radiale,
    _pil_draw_sondages,
    _pil_draw_ticks,
    _pil_load_fonts,
    _titre_y,
    a_des_fleches,
    render_arbre_to_pil_image,
)
from reconstruction import (
    NON_MESURE,
    REGLE_PIRE,
    a_reconstituer,
    polygones_px,
    zones_alterees,
    zones_par_categorie,
)

if TYPE_CHECKING:

    from PIL.Image import Image as PILImage

    from diagnostic_comparaison import ComparaisonDetail
    from model import Arbre, Brin

# Grade → angle écran (radians, 0 à 3 h, sens horaire). 360/400 = 0.9 ; le
# Nord (grade 0) est en haut → −90°.
_GR_TO_DEG = 0.9
_ORANGE = (232, 128, 26)   # bois sain perdu depuis la référence
_ORANGE_HEX = "#{:02X}{:02X}{:02X}".format(*_ORANGE)
_VERT = (45, 122, 62)      # dégradation externe recouverte par du bois neuf
_VERT_HEX = "#{:02X}{:02X}{:02X}".format(*_VERT)
# Cavité en recul : physiquement impossible ⟹ écart de mesure ou
# d'extrapolation, compté comme stable. Gris NEUTRE hachuré : ni couleur
# d'alerte ni couleur de progrès (cf. `_hachures`).
_ECART = (196, 196, 190)          # fond du hachuré
_ECART_TRAIT = (128, 128, 122)    # traits du hachuré
_ECART_HEX = "#{:02X}{:02X}{:02X}".format(*_ECART)


def _hachures(size: Tuple[int, int], pas: int = 8) -> "PILImage":
    """Motif gris hachuré (diagonales) de la taille `size`, à coller sous
    un masque : zone d'écart de mesure."""
    from PIL import Image as _Image
    from PIL import ImageDraw
    w, h = size
    motif = _Image.new("RGB", size, _ECART)
    dm = ImageDraw.Draw(motif)
    largeur = max(1, pas // 4)
    for x in range(-h, w, pas):
        dm.line([(x, h), (x + h, 0)], fill=_ECART_TRAIT, width=largeur)
    return motif


def _peindre_evolution(img: "PILImage", ref_polys: List[Any],
                       cur_polys: List[Any], couleur_recul: Any
                       ) -> Tuple[bool, bool, bool]:
    """Peint sur `img` la différence entre deux ensembles de zones
    dégradées (polygones écran) : **orange** = dégradé maintenant mais pas à
    la référence (progression), `couleur_recul` (couleur RGB ou image-motif
    de la taille de `img`) = dégradé à la référence mais plus maintenant,
    `COLOR_ROT` = dégradé aux deux campagnes.
    Par masques (et non par simple superposition) : seule façon de montrer
    à la fois ce qui s'ajoute et ce qui disparaît.

    Renvoie `(recul, ajout, commun)` : chaque zone est-elle réellement
    visible ? (légende dynamique)."""
    from PIL import Image as _Image
    from PIL import ImageChops, ImageDraw
    m_ref = _Image.new("L", img.size, 0)
    m_cur = _Image.new("L", img.size, 0)
    for mask, polys in ((m_ref, ref_polys), (m_cur, cur_polys)):
        dm = ImageDraw.Draw(mask)
        for pts in polys:
            dm.polygon(pts, fill=255)
    recul = ImageChops.subtract(m_ref, m_cur)
    ajout = ImageChops.subtract(m_cur, m_ref)
    commun = ImageChops.multiply(m_ref, m_cur)
    img.paste(couleur_recul, mask=recul)
    img.paste(_ORANGE, mask=ajout)
    img.paste(COLOR_ROT, mask=commun)
    return (recul.getbbox() is not None, ajout.getbbox() is not None,
            commun.getbbox() is not None)


def render_evolution_section(ref_arbre: "Arbre", cur_arbre: "Arbre",
                             size: int = 460) -> "PILImage":
    """« Section d'évolution » au niveau **genet** (brin courant) — délègue
    à `render_evolution_section_brin`. Conservé pour le rendu mono-caule et
    l'export genet."""
    return render_evolution_section_brin(
        ref_arbre.brin_courant, cur_arbre.brin_courant, size,
        non_comparable=hauteurs_incompatibles(ref_arbre, cur_arbre) is not None)


def render_brin_section(src: "Arbre", brin: "Brin", size: int = 460,
                        *, show_sondages: bool = True,
                        show_cernes: bool = True) -> "PILImage":
    """Rend la section d'**un seul brin** (ramet) d'une cépée, centrée,
    comme un mono-caule. Astuce : on emballe le brin dans un genet temporaire
    (identité reprise pour la couleur des sondages = port), puis on réutilise
    `render_arbre_to_pil_image`. Évite un renderer brin-isolé dédié.
    `show_sondages` suit la case « Afficher sondages » sous le canevas."""
    from model import Arbre
    tmp = Arbre(numero_arbre=src.numero_arbre, essence=src.essence,
                port_arbre=src.port_arbre, meche_cm=src.meche_cm)
    # Brin recentré : sa position dans la cépée enverrait le rendu sur le
    # chemin multi-brins, qui cadre la cépée entière (lettres tronquées).
    tmp.brins = [dataclasses.replace(brin, pos_x_cm=0.0, pos_y_cm=0.0)]
    tmp.campagnes = src.campagnes          # pour situer les plaies sous cal
    return render_arbre_to_pil_image(
        tmp, size, size, show_sondages=show_sondages, show_title=False,
        show_legend=False, show_cernes=show_cernes)


def render_evolution_section_brin(ref_b: Optional["Brin"], cur_b: "Brin",
                                  size: int = 460, *,
                                  show_title: bool = False, titre: str = "",
                                  port: str = "", meche: float = 0.0,
                                  show_sondages: bool = False,
                                  show_cernes: bool = False,
                                  non_comparable: bool = False
                                  ) -> "PILImage":
    """« Section d'évolution » d'**un brin** : sur la géométrie du brin
    COURANT, le bois sain **perdu depuis la référence** est surligné en
    orange. Contrairement à une lecture « tout depuis le centre », la perte
    est placée À SA VRAIE POSITION :

    - l'**altération interne** (cavité) creuse depuis le **centre** ;
    - la **dégradation externe** ronge depuis la **surface du bois** (sous
      l'écorce).

    Couches concentriques par direction (du bord vers le centre) : écorce →
    bande externe déjà dégradée au ref (`COLOR_ROT`) → bois perdu en externe
    depuis le ref (orange) → bois sain restant (`COLOR_WOOD`) → cavité interne
    nouvelle depuis le ref (orange) → cavité interne déjà présente au ref
    (`COLOR_ROT`). La section ressemble alors à la section réelle (l'encoche
    externe reste sur le pourtour, plus jamais aspirée vers le cœur).

    `ref_b=None` (brin sans homologue de référence) ⟹ aucune couronne orange
    (réf = courant) et une légende « pas de brin de référence ».

    Rendu avec **les mêmes primitives géométriques que la section réelle**
    (`pil_render`) : ellipse native pour un tronc circulaire, `contour_polygon`
    pour un ovale, `cavity_polygon` pour la cavité interne, et surtout
    `degradation_externe_outline` pour les dégradations externes — donc des
    **arcs exacts** (ne débordent jamais de leur secteur) et la **même
    qualité** de tracé que les autres dessins. La perte depuis la référence
    est obtenue par superposition : on peint l'état COURANT en orange (bois
    perdu), puis l'état de RÉFÉRENCE en `COLOR_ROT` par-dessus → l'orange ne
    subsiste que dans la zone creusée entre les deux campagnes.

    `show_sondages` / `show_cernes` suivent les cases « Afficher sondages »
    et « Afficher les cernes » (comme la section réelle) : TOUS les
    appelants (onglet Évolution, PDF, PNG/JPEG) doivent les transmettre,
    avec `port`/`meche` pour placer et colorer les flèches de sondage —
    sinon le dessin d'évolution les ignore (défauts à `False`).

    `non_comparable=True` (hauteurs de sondage différentes) : aucune zone
    d'évolution n'est peinte, seul l'état courant est montré.

    `show_title=True` ajoute un titre en tête et une **légende complète**
    en bas (même format que l'export PNG classique d'un arbre,
    `pil_render.render_arbre_to_pil_image` + `_draw_horizontal_legend_pil`) :
    Bois sain / Bois dégradé / Écorce / Sondage (ce dernier seulement si
    `show_sondages`) + un item « Aggravation » pour la couronne orange —
    nom court (légende d'un support visuel, pas une phrase explicative) ET
    distinct de « Bois dégradé » (le `COLOR_ROT` sombre = dégradation déjà
    là à la référence ; l'orange = ce qui s'est ajouté DEPUIS, cf. vocabulaire
    déjà en usage dans `diagnostic_comparaison.verdict_evolution` — les
    confondre sous un même mot comme « Bois perdu » les faisait lire comme
    la même chose). Utilisé par l'export PNG « rapport » (`render_evolution_pngs`).
    `port`/`meche` (genet-level) et `show_sondages` ne servent qu'à cette
    légende complète : ils positionnent aussi les pastilles de sondage sur
    le dessin lui-même, comme la section réelle."""
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (size, size), "white")
    d = ImageDraw.Draw(img, "RGBA")          # mode RGBA, comme le rendu réel
    f_base = _pil_load_fonts()
    # Facteur d'échelle des constantes en pixels partagées avec
    # `pil_render` (police des cardinales/de l'échelle radiale, largeurs de
    # trait) — même formule que `render_arbre_to_pil_image` : sans lui, un
    # export haute résolution (2400 px, cf. `render_evolution_pngs`) garde
    # des lettres/tirets calibrés pour un aperçu ~460-532 px, minuscules et
    # se chevauchant avec la légende. La légende elle-même reste
    # dimensionnée directement en fraction de `size`, DÉJÀ proportionnelle :
    # elle utilise `f_base`, pas ce `f` mis à l'échelle.
    ds = max(1.0, size / 1200.0)

    def f(sz: int, variant: str = "sans") -> Any:
        return f_base(max(1, int(sz * ds)), variant)

    cx, cy, scale, caption_h = _evo_cadrage(
        cur_b, size, ds, show_title=show_title,
        sans_ref=ref_b is None or non_comparable)
    if non_comparable:
        ref_b = None

    if show_title:
        d.text((size / 2, _titre_y(size)), titre,
               font=f(54, "serif_bold"), fill=COLOR_RENDER_ACCENT,
               anchor="mm")

    presents = _evo_couches(img, d, f, ref_b, cur_b, cx, cy, scale, ds,
                            port=port, meche=meche,
                            show_sondages=show_sondages,
                            show_cernes=show_cernes)

    if show_title:
        _evo_legende_complete(d, f_base, cur_b, size, caption_h, presents,
                              avec_ref=ref_b is not None,
                              non_comparable=non_comparable)
    else:
        _evo_legende_compacte(d, f_base, size, presents,
                              avec_ref=ref_b is not None,
                              non_comparable=non_comparable)
    return img


def _evo_cadrage(cur_b: "Brin", size: int, ds: float, *, show_title: bool,
                 sans_ref: bool) -> Tuple[float, float, float, int]:
    """Cadrage `(cx, cy, scale, caption_h)` de la section d'évolution.

    Identique à `render_arbre_to_pil_image(show_title=False,
    show_legend=False)` pour que la section d'évolution ait exactement le
    même grossissement que les sections réf/courant — SAUF avec
    `show_title=True` (export PNG « rapport » autonome, pas de colonne
    voisine à aligner) : une bande basse dédiée (`caption_h`) est alors
    réservée pour la légende, comme `render_arbre_to_pil_image(
    show_legend=True)` — sans elle, la légende empiète sur la lettre
    cardinale « S » (constaté à haute résolution, où sa police — mise à
    l'échelle par `ds` — grandit sans que son décalage au bord du tronc, un
    pixel-constant, ne suive)."""
    ep = cur_b.ep_max_cm
    R_of = cur_b.rayon_a_grade
    r_ext_max = max(R_of(g) for g in GRADES) + ep
    margin_top = _margin_top_titre(size, ds) if show_title else 70
    base_bottom = max(80, int(size * 0.06))
    caption_h = max(70, int(size * 0.09)) if show_title else 0
    if show_title and sans_ref:
        caption_h += int(size * 0.045)   # 2e ligne : note « sans référence »
    margin_bottom = base_bottom + caption_h
    margin_side = max(60, int(size * 0.055))
    radius_px_max = min((size - 2 * margin_side) / 2,
                        (size - margin_top - margin_bottom) / 2)
    cx = size / 2.0
    cy = margin_top + radius_px_max
    scale = radius_px_max / (r_ext_max if r_ext_max > 0 else 1.0)
    return cx, cy, scale, caption_h


def _evo_couches(img: "PILImage", d: Any, f: Any, ref_b: Optional["Brin"],
                 cur_b: "Brin", cx: float, cy: float, scale: float,
                 ds: float, *, port: str, meche: float,
                 show_sondages: bool, show_cernes: bool = False
                 ) -> "set[str]":
    """Peint les couches de la section d'évolution, du fond vers le premier
    plan : écorce + bois sain, bois neuf, cernes (si `show_cernes`),
    dégradations externes (diff réf → courant), cavité interne (diff),
    repères (ticks, cardinales), sondages (si `show_sondages`), échelle
    radiale. Les cernes passent SOUS les zones dégradées, comme dans la
    section réelle (`pil_render._pil_draw_brin`).

    Renvoie les éléments **réellement peints** (clés de `_LEGENDE_EVO`),
    pour que la légende n'affiche que ceux-là."""
    presents: "set[str]" = {"sain"}
    from diagnostic import compute_alteration_par_grade

    rot = cur_b.rotation_grades
    ep = cur_b.ep_max_cm                      # plus forte épaisseur d'écorce
    ep_spec = cur_b.ep_a_grade if cur_b.a_ecorce_variable else ep
    R_of = cur_b.rayon_a_grade               # callable grade→rayon (cm)
    cur_alt = compute_alteration_par_grade(cur_b)
    if ref_b is not None:
        # Une direction non sondée aux deux dates ne constate rien : on y
        # reprend la valeur courante pour ne rien colorer.
        communs = ({s.grade for s in ref_b.sondages if not s.a_confirmer}
                   & {s.grade for s in cur_b.sondages if not s.a_confirmer})
        alt = compute_alteration_par_grade(ref_b)
        ref_alt = [alt[i] if g in communs else cur_alt[i]
                   for i, g in enumerate(GRADES)]
        ref_degs = degradations_reference_recalees(ref_b, cur_b)
    else:
        # Pas d'homologue : réf = courant → l'état courant repeint en ROT
        # par-dessus l'orange ⟹ aucune bande orange (état courant seul).
        ref_alt = list(cur_alt)
        ref_degs = cur_b.degradations_externes

    R = cur_b.rayon_tronc_cm   # grand axe (= rayon si circulaire)

    def r_ext_of(g: float) -> float:
        return cur_b.rayon_ext_a_grade(g)

    # Écorce + bois sain : cercle = ellipse native (nette), ovale = contour
    # lissé — exactement comme `_pil_draw_bois_sain` / `_pil_draw_ecorce`.
    if cur_b.a_rayon_variable or cur_b.a_ecorce_variable:
        if ep > 0:
            d.polygon(contour_polygon(cur_b.rayon_ext_a_grade, cx, cy, scale,
                                      rotation_grades=rot), fill=COLOR_BARK)
        d.polygon(contour_polygon(R_of, cx, cy, scale, rotation_grades=rot),
                  fill=COLOR_WOOD)
    else:
        if ep > 0:
            rext = (R + ep) * scale
            d.ellipse([cx - rext, cy - rext, cx + rext, cy + rext],
                      fill=COLOR_BARK)
        rw = R * scale
        d.ellipse([cx - rw, cy - rw, cx + rw, cy + rw], fill=COLOR_WOOD)

    if ep > 0:
        presents.add("ecorce")
    # Cernes de graduation : pilotés par la case « Afficher les cernes »
    # (la refonte les avait retirés en dur, la case restait sans effet ici).
    if show_cernes:
        _pil_draw_cernes(d, cur_b, cx, cy, R, scale)

    # Profils importés (.rgp) : même reconstitution que les colonnes
    # Référence / Actuel (`pil_render._pil_draw_reconstitution`), au lieu de
    # l'hypothèse « dégradé depuis la moelle » — et, comme dans la section
    # réelle, SOUS les dégradations externes.
    reconstitution = detail_profils() and (
        a_reconstituer(cur_b)
        or (ref_b is not None and a_reconstituer(ref_b)))
    if reconstitution:
        presents |= _evo_reconstitution(img, d, ref_b, cur_b, cx, cy,
                                        scale, ds)

    # Dégradation externe : arcs EXACTS (`degradation_externe_outline`),
    # orange = approfondie depuis la réf., vert = résorbée depuis la réf.
    def _ext_polys(degs: List[Any], profondeurs_cal: List[float]
                   ) -> List[Any]:
        polys = []
        for deg, cal in zip(degs, profondeurs_cal):
            pts = degradation_externe_outline(
                deg, R_of, ep_spec, cx, cy, scale,
                rotation_grades=rot, cal_cm=cal)
            if pts:
                polys.append(pts)
        return polys

    # Plaie recouverte : placée sous le bois formé depuis la référence.
    cal_cur = [(cal_depuis(ref_b, cur_b, d) or 0.0) if ref_b is not None
               else 0.0 for d in cur_b.degradations_externes]
    croissance = (max(0.0, cur_b.rayon_tronc_cm - ref_b.rayon_tronc_cm)
                  if ref_b is not None else 0.0)
    cal_ref = [croissance if d.recouverte else 0.0 for d in ref_degs]
    recul, ajout, commun = _peindre_evolution(
        img, _ext_polys(ref_degs, cal_ref),
        _ext_polys(cur_b.degradations_externes, cal_cur), _VERT)
    presents |= {k for k, v in (("recouvrement", recul),
                                ("progression", ajout),
                                ("degrade", commun)) if v}

    for deg, cal in zip(cur_b.degradations_externes, cal_cur):
        if deg.recouverte:
            bourrelet = cal_outline(
                deg, R_of, ep_spec, cx, cy, scale,
                rotation_grades=rot, cal_cm=cal)
            if bourrelet:
                d.polygon(bourrelet, fill=_VERT, outline=COLOR_BARK)
                presents.add("recouvrement")

    if not reconstitution:
        # Cavité interne (`cavity_polygon` = primitive du rendu réel, Catmull-Rom
        # centrée) : orange = anneau creusé depuis la réf., gris hachuré = cavité
        # en recul — impossible, donc écart de mesure ou d'extrapolation (compté
        # comme stable dans les chiffres et le verdict).
        recul, ajout, commun = _peindre_evolution(
            img,
            [cavity_polygon(ref_alt, cx, cy, scale, rotation_grades=rot)]
            if any(a > 0 for a in ref_alt) else [],
            [cavity_polygon(cur_alt, cx, cy, scale, rotation_grades=rot)]
            if any(a > 0 for a in cur_alt) else [],
            _hachures(img.size, max(8, int(8 * ds))))
        presents |= {k for k, v in (("ecart", recul), ("progression", ajout),
                                    ("degrade", commun)) if v}

    d.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(230, 230, 226))

    # Ticks 16 directions + cardinales N/E/S/O avec halos (même rendu que
    # la section réelle — remplace l'ancien texte nu sans halo).
    _pil_draw_ticks(d, cx, cy, r_ext_of, scale)
    _pil_draw_cardinales(d, f, cx, cy, r_ext_of, scale)

    if show_sondages and cur_b.sondages:
        bullet_r = max(BULLET_RADIUS_PX, int(BULLET_RADIUS_PX * ds))
        _pil_draw_sondages(d, f, cur_b, port, meche, cx, cy, R, scale, bullet_r)
        if a_des_fleches(cur_b):
            presents.add("sondage")
        if detail_profils() and any(sg.nature == "cavite"
                                    for s in cur_b.sondages
                                    for sg in getattr(s, "profil", ())):
            presents.add("cavite")

    # Échelle radiale (premier plan, comme la section réelle) : esquive une
    # flèche de sondage seulement si `show_sondages` (sinon plein Est).
    _pil_draw_echelle_radiale(d, f, cur_b, cx, cy, scale, ds,
                              show_sondages=show_sondages)
    return presents


class _VueSondages:
    """Le brin vu avec une partie seulement de ses sondages (mêmes
    attributs par ailleurs) : la reconstitution des directions sondées aux
    DEUX campagnes."""

    def __init__(self, brin: "Brin", sondages: List[Any]) -> None:
        self._brin = brin
        self.sondages = sondages

    def __getattr__(self, nom: str) -> Any:
        return getattr(self._brin, nom)


def _sondages_communs(ref_b: "Brin", cur_b: "Brin"
                      ) -> Tuple[List[Any], List[Any]]:
    """Sondages (réf., courant) des directions sondées aux deux dates. Une
    valeur reprise et non confirmée n'est pas une mesure."""
    def mesures(b: "Brin") -> List[Any]:
        return [s for s in b.sondages if not s.a_confirmer]
    communs = ({s.grade for s in mesures(ref_b)}
               & {s.grade for s in mesures(cur_b)})
    return ([s for s in mesures(ref_b) if s.grade in communs],
            [s for s in mesures(cur_b) if s.grade in communs])


def _sans_bandes_fines(masque: Any, largeur_px: float) -> Any:
    """Retire d'un masque les bandes plus fines que `largeur_px`
    (ouverture morphologique : érosion puis dilatation). Faite sur une
    copie réduite (filtre de 5 px au plus) pour rester rapide sur un export
    haute résolution, puis recoupée par le masque d'origine."""
    from PIL import Image as _Image
    from PIL import ImageChops, ImageFilter
    if largeur_px < 1.0 or masque.getbbox() is None:
        return masque
    f = max(1, math.ceil((largeur_px + 1) / 5))
    w, h = masque.size
    petit = masque.resize((max(1, w // f), max(1, h // f)), _Image.Resampling.NEAREST)
    k = int(largeur_px / f) + 1
    k += 1 - k % 2                       # taille impaire
    petit = petit.filter(ImageFilter.MinFilter(k)).filter(
        ImageFilter.MaxFilter(k))
    return ImageChops.multiply(masque, petit.resize((w, h), _Image.Resampling.NEAREST))


def _evo_reconstitution(img: "PILImage", d: Any, ref_b: Optional["Brin"],
                        cur_b: "Brin", cx: float, cy: float, scale: float,
                        ds: float) -> "set[str]":
    """Zones reconstituées (profils importés) de la section d'évolution.

    - L'**état courant** est peint comme dans la colonne « Actuel » : bois
      dégradé (`COLOR_ROT`), cavité (`COLOR_CAVITE`).
    - La **progression** (orange) et l'**écart de mesure** (gris hachuré)
      viennent de la différence des zones altérées (dégradé ∪ cavité) des
      deux campagnes, reconstituées **sur les seules directions sondées aux
      deux dates** (comme le dessin classique) — et jamais dans une partie
      **non mesurée** à l'une ou l'autre date : un forage plus court ou
      arrêté dans le bois sain ne prouve rien au-delà de son fond.
    - La partie non mesurée de l'état courant est hachurée par-dessus,
      comme dans la section réelle.

    Les rayons sont comptés depuis la moelle (repère fixe) : la croissance
    du tronc n'entre pas dans la différence. Renvoie les éléments peints."""
    from PIL import Image as _Image
    from PIL import ImageChops, ImageDraw

    rot = cur_b.rotation_grades
    presents: "set[str]" = set()

    def masque(polys: List[Any]) -> Any:
        m = _Image.new("L", img.size, 0)
        dm = ImageDraw.Draw(m)
        for pts in polygones_px(polys, cx, cy, scale, rotation_grades=rot):
            dm.polygon(pts, fill=255)
        return m

    def altere(zones: Any) -> Any:
        return ImageChops.lighter(masque(zones[NATURE_DEGRADE]),
                                  masque(zones[NATURE_CAVITE]))

    cur = zones_par_categorie(cur_b)
    for cat, couleur, cle in ((NATURE_DEGRADE, COLOR_ROT, "degrade"),
                              (NATURE_CAVITE, COLOR_CAVITE, "cavite")):
        m = masque(cur[cat])
        if m.getbbox() is not None:
            img.paste(couleur, mask=m)
            presents.add(cle)

    if ref_b is not None:
        s_ref, s_cur = _sondages_communs(ref_b, cur_b)
        vue_ref = cast("Brin", _VueSondages(ref_b, s_ref))
        vue_cur = cast("Brin", _VueSondages(cur_b, s_cur))
        alt_ref = masque(zones_alterees(vue_ref))
        alt_cur = masque(zones_alterees(vue_cur))
        alt_actuel = altere(cur)
        # Partie non mesurée à l'une ou l'autre date, étendue à TOUT le
        # secteur voisin (règle « pire ») : l'interpolation linéaire
        # l'effile à mi-chemin, ce qui laisserait conclure à une
        # progression sur de l'extrapolé à côté d'un forage trop court.
        non_mesure = masque(cur[NON_MESURE])
        for vue in (vue_ref, vue_cur):
            non_mesure = ImageChops.lighter(non_mesure, masque(
                zones_par_categorie(vue, REGLE_PIRE)[NON_MESURE]))
        # Progression : altéré maintenant (et dans l'état courant affiché),
        # pas à la référence, et mesuré aux deux dates.
        ajout = ImageChops.multiply(
            ImageChops.subtract(ImageChops.subtract(alt_cur, alt_ref),
                                non_mesure), alt_actuel)
        # Recul : impossible ⟹ écart de mesure ou d'extrapolation.
        recul = ImageChops.subtract(
            ImageChops.subtract(ImageChops.subtract(alt_ref, alt_cur),
                                non_mesure), alt_actuel)
        # Tolérance des profils importés (`evolution.TOLERANCE_PROFIL_CM`) :
        # une bande plus fine qu'elle n'est ni une progression ni un écart
        # (ouverture morphologique : érosion puis dilatation), comme dans
        # les chiffres et le verdict.
        largeur_px = TOLERANCE_PROFIL_CM * scale
        # Cavité étendue dans le bois déjà dégradé : aussi une progression
        # (`DirectionDelta.extension_cavite`), en orange par-dessus le
        # violet de la cavité actuelle.
        cav = NATURE_CAVITE
        ext_cav = ImageChops.multiply(ImageChops.subtract(ImageChops.subtract(
            masque(zones_par_categorie(vue_cur)[cav]),
            masque(zones_par_categorie(vue_ref)[cav])), non_mesure),
            masque(cur[cav]))
        ajout = ImageChops.lighter(ajout, ext_cav)
        ajout = _sans_bandes_fines(ajout, largeur_px)
        recul = _sans_bandes_fines(recul, largeur_px)
        if ajout.getbbox() is not None:
            img.paste(_ORANGE, mask=ajout)
            presents.add("progression")
        if recul.getbbox() is not None:
            img.paste(_hachures(img.size, max(8, int(8 * ds))), mask=recul)
            presents.add("ecart")

    polys = polygones_px(cur[NON_MESURE], cx, cy, scale, rotation_grades=rot)
    pas = max(HACHURE_PAS_PX, int(HACHURE_PAS_PX * ds))
    trait = max(HACHURE_TRAIT_PX, int(HACHURE_TRAIT_PX * ds))
    for pts in polys:
        d.polygon(pts, fill=COLOR_NON_MESURE, outline=None)
    for pts in polys:
        for p, q in hachures(pts, pas):
            d.line([p, q], fill=COLOR_NON_MESURE_TRAIT, width=trait)
    if polys:
        presents.add("non_mesure")
    return presents


# Éléments propres à la section d'évolution, dans l'ordre de la légende :
# clé de présence (`_evo_couches`) → (kind de pastille, libellé).
_LEGENDE_EVO = (
    ("sain", "wood", "Bois sain"),
    ("degrade", "rot", "Bois dégradé"),
    ("ecorce", "bark", "Écorce"),
    ("sondage", "arrow", "Sondage"),
    ("cavite", f"solid:{COLOR_CAVITE}", "Cavité"),
    ("non_mesure", f"hatch:{COLOR_NON_MESURE}:{COLOR_NON_MESURE_TRAIT}",
     "Non mesuré"),
    ("progression", f"solid:{_ORANGE_HEX}", "Progression"),
    ("recouvrement", f"solid:{_VERT_HEX}", "Recouvrement"),
    ("ecart", "hatch:{}:#{:02X}{:02X}{:02X}".format(_ECART_HEX, *_ECART_TRAIT),
     "Écart de mesure"),
)
# Légende compacte (onglet, PDF) : seulement ce qui est propre à l'évolution.
_COMPACTE = ("progression", "recouvrement", "ecart")


def _evo_legende_complete(d: Any, f_base: Any, cur_b: "Brin", size: int,
                          caption_h: int, presents: "set[str]", *,
                          avec_ref: bool, non_comparable: bool) -> None:
    """Légende complète de l'export PNG/JPEG « rapport » (`show_title=True`)
    : **dynamique**, seuls les éléments réellement peints (`presents`) ;
    note si pas de référence exploitable."""
    legend_y = size - caption_h + int(size * 0.012)
    items = [(kind, label) for cle, kind, label in _LEGENDE_EVO
             if cle in presents]
    # `height` pilote la taille de police/pastille de la légende, PAS le
    # cadrage (qui reste `width=size`, le vrai canevas) : à `size` réel
    # (2400), la police suivant `size` déborderait du canevas.
    legend_font_h = int(size * (0.6 if len(items) <= 6 else 0.5))
    _draw_horizontal_legend_pil(d, cur_b, y_top=legend_y, width=size,
                                height=legend_font_h, font_fn=f_base,
                                show_classes=False, items=items)
    if not avec_ref:
        note_font = f_base(int(size * 0.022), "sans")
        d.text((size * 0.5, legend_y + int(size * 0.06)),
               _("hauteurs de sondage différentes — état courant seul")
               if non_comparable
               else _("pas de brin de référence — état courant seul"),
               font=note_font, fill=COLOR_MUTED, anchor="mm")


def _evo_legende_compacte(d: Any, f_base: Any, size: int,
                          presents: "set[str]", *,
                          avec_ref: bool, non_comparable: bool) -> None:
    """Légende compacte (dessin de l'onglet Évolution, page 1 du PDF) : en
    bas À GAUCHE, seuls les éléments propres à l'évolution **réellement
    présents** (progression, recouvrement, écart de mesure)."""
    sf = f_base(int(size * 0.030), "sans")
    line_h = int(size * 0.04)
    x0 = int(size * 0.02)
    sw_w, sw_h = max(20, int(size * 0.035)), max(16, int(size * 0.028))
    couleurs = {"progression": _ORANGE,
                "recouvrement": _VERT, "ecart": _ECART}
    libelles = {"progression": "progression",
                "recouvrement": "recouvrement",
                "ecart": "écart de mesure/extrapolation"}
    lines: List[str] = []
    entries = [(cle, couleurs[cle], libelles[cle]) for cle in _COMPACTE
               if avec_ref and cle in presents]
    if non_comparable:
        lines = [_("hauteurs différentes"), _("— état courant seul")]
    elif not avec_ref:
        lines = [_("pas de brin de référence"), _("— état courant seul")]
    n_lines = len(entries) + len(lines)
    if not n_lines:
        return
    cap_y = size - n_lines * line_h - 8
    for k, (cle, col, libelle) in enumerate(entries):
        y0 = cap_y + k * line_h
        d.rectangle([x0, y0, x0 + sw_w, y0 + sw_h], fill=col,
                    outline=(150, 150, 146))
        if cle == "ecart":
            pas = max(6, sw_w // 3)
            for xh in range(x0 - sw_h, x0 + sw_w, pas):
                xa, xb = max(xh, x0), min(xh + sw_h, x0 + sw_w)
                if xb > xa:
                    d.line([(xa, y0 + sw_h - (xa - xh)),
                            (xb, y0 + sw_h - (xb - xh))],
                           fill=_ECART_TRAIT, width=2)
        d.text((x0 + sw_w + 6, y0 + sw_h / 2), libelle, font=sf,
               fill=COLOR_MUTED, anchor="lm")
    for i, ln in enumerate(lines):
        d.text((x0, cap_y + (len(entries) + i) * line_h + 8), ln, font=sf,
               fill=COLOR_MUTED, anchor="lm")


# Légende du « pts » de la ligne t/R minimal — partagée par la fenêtre Tk, la
# page PDF et (en version courte) la carte PNG. Le « pts » = points de
# pourcentage est correct mais jargonneux : un écart de 15 pts entre 45 % et
# 30 % n'est PAS une baisse de 15 % (c'est −33 % en relatif). On l'explicite.
PTS_LEGENDE = ("« pts » = points de pourcentage de t/R : l'écart direct entre "
               "les deux % (et non une variation relative).")


def _classe_aff(classe: Optional[str]) -> str:
    return classe if classe else "non publié"


def _pct_aff(v: Optional[float]) -> str:
    return f"{v:.1f} %" if v is not None else "—"


def metric_rows(detail: "ComparaisonDetail") -> List[Tuple[str, str, str, str]]:
    """Lignes du tableau chiffré : (libellé, référence, courant, évolution).
    Partagé par la fenêtre Tk et la page d'export."""
    rows: List[Tuple[str, str, str, str]] = []
    # Classe (t/R minimal)
    rows.append(("Classe (t/R minimal)", _classe_aff(detail.classe_ref),
                 _classe_aff(detail.classe_cur), ""))
    # Diamètre du tronc — un arbre croît en diamètre entre deux campagnes.
    # Le rendre explicite : chaque PRBS/t/R est déjà rapporté à SON rayon,
    # mais l'opérateur doit voir la croissance (et penser à la saisir).
    if detail.rayon_cur is not None or detail.rayon_ref is not None:
        diam_ref = (f"{2 * detail.rayon_ref:.1f} cm"
                    if detail.rayon_ref is not None else "—")
        diam_cur = (f"{2 * detail.rayon_cur:.1f} cm"
                    if detail.rayon_cur is not None else "—")
        evo_diam = ""
        if detail.rayon_ref is not None and detail.rayon_cur is not None:
            evo_diam = f"{2 * (detail.rayon_cur - detail.rayon_ref):+.1f} cm"
        rows.append(("Diamètre du tronc", diam_ref, diam_cur, evo_diam))
    # t/R minimal (point le plus faible — seul indicateur biomécanique)
    evo_tr = ""
    refus = detail.hauteurs_incompatibles
    if (refus is None and detail.tR_min_ref is not None
            and detail.tR_min_cur is not None):
        # Même arrondi que le verdict : écart des valeurs AFFICHÉES.
        dpts = round(detail.tR_min_cur, 1) - round(detail.tR_min_ref, 1)
        evo_tr = f"{dpts:+.1f} pts"
    rows.append(("t/R minimal", _pct_aff(detail.tR_min_ref),
                 _pct_aff(detail.tR_min_cur), evo_tr))
    if refus is not None:
        rows.append(("Hauteur de sondage", f"{refus[0]:g} cm",
                     f"{refus[1]:g} cm", "différente : non comparable"))
        return rows
    # Avancée moyenne de la dégradation (directions évaluées, hors croissance).
    if detail.progression_moy is not None:
        rows.append(("Progression moyenne de la dégradation", "—", "—",
                     f"{detail.progression_moy:.2f} cm / direction"))
    # Taux annualisé (uniquement si l'intervalle est suffisant).
    if detail.taux_cm_an is not None:
        rows.append(("Taux annualisé", "—", "—",
                     f"{detail.taux_cm_an:.2f} cm/an"))
    elif detail.annees is None:
        rows.append(("Taux annualisé", "—", "—", "missions non datées"))
    elif detail.progression_moy is not None:
        rows.append(("Taux annualisé", "—", "—",
                     "intervalle trop court (< 6 mois)"))
    # Part réellement mesurée de la comparaison (le reste est extrapolé).
    if detail.n_mesurees_2_dates is not None:
        rows.append(("Directions sondées aux 2 dates", "—", "—",
                     f"{detail.n_mesurees_2_dates}/16"))
        n_nc = sum(1 for d in detail.directions if d.non_concluante)
        if n_nc:
            rows.append(("dont non concluantes (forage arrêté dans le "
                         "bois sain)", "—", "—", f"{n_nc}/16"))
    # Compartimentation
    rows.append(("Compartimentation perdue (active→absente)", "—", "—",
                 f"{detail.compart_aggravees} direction(s)"))
    # Cavité étendue dans le bois déjà dégradé (profils importés).
    cavites = [d for d in detail.directions if d.extension_cavite > 0]
    if cavites:
        pire_cav = max(cavites, key=lambda d: d.extension_cavite)
        rows.append(("Cavité étendue (profils importés)", "—", "—",
                     f"{len(cavites)} direction(s), jusqu'à "
                     f"{pire_cav.extension_cavite:+.1f} cm"))
    # Pire direction
    if detail.pire is not None:
        rows.append(("Direction la plus aggravée", "—", "—",
                     f"{detail.pire.direction} ({angle_units.fmt(detail.pire.grade)}) : "
                     f"{detail.pire.progression:+.2f} cm"))
    return rows


def verdict_couleur(detail: "ComparaisonDetail") -> Optional[str]:
    """Couleur du verdict (source unique fenêtre ↔ export) : rouge =
    progression, vert = recouvrement, `None` = pas de progression / pas de
    conclusion (à la charge de l'appelant). Un écart de mesure ne colore
    pas le verdict : il compte comme stable."""
    evo = evolution_degradation(detail)
    if evo == 1:
        return "#C0392B"
    if evo == -1:
        return "#2D7A3E"
    return None


# --- Export PNG « rapport » (section d'évolution seule) ------------------
# Le PNG n'est plus la carte 3-colonnes (référence / courant / évolution +
# verdict) : trop dense pour être insérée telle quelle dans un rapport
# d'expertise (texte + trois dessins). Il reprend désormais EXACTEMENT le
# format de l'export PNG classique d'un arbre (titre + un seul dessin +
# légende, cf. `pil_render.render_arbre_to_pil_image`), mais le dessin est
# la « section d'évolution » (zones orange = dégradation en progression depuis la
# référence). Le livrable formel complet est le PDF
# (`fiche_evolution`).
_EVOLUTION_PNG_SIZE = 2400   # même résolution que l'export PNG classique


def render_evolution_pngs(mission_nom: str, ref_arbre: "Arbre",
                          cur_arbre: "Arbre", annees: Optional[float],
                          *, ref_label: str, cur_label: str,
                          show_sondages: bool = True,
                          show_cernes: bool = True
                          ) -> List[Tuple[str, "PILImage"]]:
    """Export PNG « rapport » : **une image par brin** pour une cépée, une
    image **genet** pour un mono-caule — chacune au format de l'export PNG
    classique (titre + section d'évolution + légende complète). `mission_nom`
    ne pèse pas sur ce rendu (pas de mission affichée) ; `ref_label`/
    `cur_label` non plus (la légende ne date plus l'image, cf.
    `render_evolution_section_brin`) — les deux sont conservés pour que ce
    constructeur garde la même signature que celui du PDF. `show_sondages` reprend la case « Afficher
    sondages » : pastilles sur le dessin + item « Sondage » de la légende.

    Renvoie `[(label, image)]` — `label=""` pour le mono-caule (fichier
    unique) ; `label="a"/"b"/…` pour chaque brin d'une cépée, pour que
    `save_evolution_pngs` écrive **un fichier PNG par brin** (une cépée
    stockée dans une seule image empilée verticalement n'est pas
    directement insérable dans un rapport)."""
    if max(len(ref_arbre.brins), len(cur_arbre.brins)) <= 1:
        img = render_evolution_section_brin(
            ref_arbre.brin_courant, cur_arbre.brin_courant,
            _EVOLUTION_PNG_SIZE, show_title=True,
            titre=cur_arbre.display_name,
            port=cur_arbre.port_arbre, meche=cur_arbre.meche_cm,
            show_sondages=show_sondages, show_cernes=show_cernes,
            non_comparable=hauteurs_incompatibles(
                ref_arbre, cur_arbre) is not None)
        return [("", img)]
    imgs: List[Tuple[str, "PILImage"]] = []
    for label, cur_b, ref_b, detail in comparaison_par_brin(
            ref_arbre, cur_arbre, annees):
        imgs.append((label, render_evolution_section_brin(
            ref_b, cur_b, _EVOLUTION_PNG_SIZE, show_title=True,
            titre=f"{cur_arbre.display_name} — Brin {label}",
            port=cur_arbre.port_arbre, meche=cur_arbre.meche_cm,
            show_sondages=show_sondages, show_cernes=show_cernes,
            non_comparable=detail.hauteurs_incompatibles is not None)))
    return imgs


_JPEG_QUALITE = 95   # même qualité que le dessin de section (app_exports)


def labels_evolution(ref_arbre: "Arbre", cur_arbre: "Arbre") -> List[str]:
    """Libellés des images que produira `render_evolution_pngs` : `[""]`
    pour un mono-caule, `["a", "b", …]` pour une cépée — de quoi connaître
    les fichiers à écrire (`chemins_evolution`) AVANT de rendre quoi que ce
    soit (avertissement d'écrasement d'un export de mission)."""
    if max(len(ref_arbre.brins), len(cur_arbre.brins)) <= 1:
        return [""]
    return [label for label, _c, _r, _d in comparaison_par_brin(
        ref_arbre, cur_arbre, None)]


def chemins_evolution(path: str, labels: List[str]) -> List[str]:
    """Chemins écrits par `save_evolution_pngs` pour ces `labels` : le
    chemin tel quel pour un mono-caule, suffixe `_brin_<label>` avant
    l'extension pour chaque brin d'une cépée."""
    if labels == [""]:
        return [path]
    import os
    stem, ext = os.path.splitext(path)
    ext = ext or ".png"
    return [f"{stem}_brin_{label}{ext}" for label in labels]


def save_evolution_pngs(pages: List[Tuple[str, "PILImage"]],
                        path: str, fmt: str = "png") -> List[str]:
    """Enregistre l'export « rapport » (`render_evolution_pngs`) en PNG
    (`fmt="png"`) ou JPEG (`fmt="jpeg"`) : **un fichier par brin** pour une
    cépée (suffixe `_brin_<label>` avant l'extension du chemin choisi, dans
    le même dossier), le chemin choisi tel quel pour un mono-caule
    (`label=""`, page unique) — jamais empilé en une seule image.
    Renvoie les chemins effectivement écrits (le premier sert de repère
    pour `App.notify_export`)."""
    chemins = chemins_evolution(path, [label for label, _img in pages])
    for p, (_label, img) in zip(chemins, pages):
        if fmt == "jpeg":
            img.convert("RGB").save(p, "JPEG", quality=_JPEG_QUALITE,
                                    optimize=True)
        else:
            img.save(p, "PNG")
    return chemins
