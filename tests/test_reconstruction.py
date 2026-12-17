"""Étape 5 de l'import .rgp : reconstitution entre les sondages."""

from __future__ import annotations

import unittest

from diagnostic import set_detail_profils
from geometry import hachures
from model import (
    NATURE_CAVITE,
    NATURE_DEGRADE,
    NATURE_ECORCE,
    NATURE_SAIN,
    Arbre,
    DegradationExterne,
    SegmentProfil,
    Sondage,
)
from palette import COLOR_CAVITE, COLOR_NON_MESURE_TRAIT, COLOR_ROT
from reconstruction import (
    NON_MESURE,
    REGLE_PIRE,
    REGLE_PROCHE,
    a_reconstituer,
    degradation_reconstituee,
    intervalles_par_direction,
    zones_dans_ecorce,
    zones_par_categorie,
)


def _deg(a: Arbre, regle: str = "lineaire") -> list:
    return zones_par_categorie(a, regle)[NATURE_DEGRADE]


def _arbre(*sondages: Sondage) -> Arbre:
    a = Arbre(numero_arbre="12")
    b = a.brins[0]
    b.rayon_tronc_cm = 20.0
    b.diametre_sous_ecorce_cm = 40.0
    b.epaisseur_ecorce_cm = 2.0
    b.sondages = list(sondages)
    return a


def _prof(g: int, *spec: tuple) -> Sondage:
    return Sondage(grade=g, bois_sain_cm=5.0, bois_altere_cm=15.0,
                   profil=[SegmentProfil(a, b, n) for a, b, n in spec])


class IntervallesTests(unittest.TestCase):
    def test_profil_et_saisie_manuelle(self) -> None:
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 7, NATURE_SAIN),
                         (7, 12, NATURE_DEGRADE), (12, 17, NATURE_CAVITE),
                         (17, 22, NATURE_SAIN)),
                   Sondage(grade=100, bois_sain_cm=12.0, bois_altere_cm=8.0),
                   Sondage(grade=300, bois_sain_cm=20.0))
        iv = intervalles_par_direction(a)
        # R_ext = 22 : dégradé et cavité restent séparés.
        self.assertEqual(iv[0][NATURE_DEGRADE], [(10.0, 15.0)])
        self.assertEqual(iv[0][NATURE_CAVITE], [(5.0, 10.0)])
        self.assertEqual(iv[0][NON_MESURE], [])      # forage jusqu'à la moelle
        self.assertEqual(iv[100][NATURE_DEGRADE], [(0.0, 8.0)])  # moelle → R − PRBS
        self.assertEqual(iv[300][NATURE_DEGRADE], [])  # sain : une donnée
        self.assertTrue(a_reconstituer(a))
        self.assertFalse(a_reconstituer(_arbre(Sondage(grade=0))))

    def test_traversee_de_la_moelle(self) -> None:
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 20, NATURE_SAIN),
                         (20, 30, NATURE_DEGRADE)))
        iv = intervalles_par_direction(a)
        self.assertEqual(iv[0][NATURE_DEGRADE], [(0.0, 2.0)])
        self.assertEqual(iv[200][NATURE_DEGRADE], [(0.0, 8.0)])  # l'autre côté
        # Un sondage propre au sud qui atteint la moelle prime.
        a.brins[0].sondages.append(Sondage(grade=200, bois_sain_cm=20.0))
        self.assertEqual(intervalles_par_direction(a)[200][NATURE_DEGRADE], [])

    def test_sondage_court_complete_par_la_traversee(self) -> None:
        # Nord : forage de 30 cm (8 cm au-delà de la moelle), dégradé de
        # 20 à 30. Sud : forage de 6 cm seulement (fond à r = 16).
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 20, NATURE_SAIN),
                         (20, 30, NATURE_DEGRADE)),
                   _prof(200, (0, 2, NATURE_ECORCE), (2, 6, NATURE_SAIN)))
        iv = intervalles_par_direction(a)[200]
        self.assertEqual(iv[NATURE_DEGRADE], [(0.0, 8.0)])
        self.assertEqual(iv[NON_MESURE], [(8.0, 16.0)])  # entre les deux

    def test_sondage_court_sans_traversee(self) -> None:
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 10, NATURE_SAIN)))
        iv = intervalles_par_direction(a)[0]
        self.assertEqual(iv[NON_MESURE], [(0.0, 12.0)])   # moelle → fond

    def test_profondeur_forage_explicite(self) -> None:
        s = _prof(0, (0, 2, NATURE_ECORCE), (2, 10, NATURE_SAIN))
        s.profondeur_forage_cm = 14.0
        iv = intervalles_par_direction(_arbre(s))[0]
        self.assertEqual(iv[NON_MESURE], [(0.0, 8.0)])


class DegradationExterneImporteeTests(unittest.TestCase):
    """Le tronçon dégradé dès l'écorce d'un profil importé est dessiné par
    la reconstitution (étalé vers les voisins) : le secteur de sa
    dégradation externe « 1 direction » n'est pas dessiné en plus."""

    def _arbre(self, **kw: object) -> Arbre:
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 8, NATURE_DEGRADE),
                         (8, 22, NATURE_SAIN)),
                   _prof(100, (0, 2, NATURE_ECORCE), (2, 22, NATURE_SAIN)))
        opts = dict(grade_debut=0, grade_fin=0, profondeur_cm=6.0,
                    comprend_ecorce=False, direction_unique=True)
        opts.update(kw)
        a.brins[0].degradations_externes = [DegradationExterne(**opts)]
        return a

    def test_cas_reconnus(self) -> None:
        a = self._arbre()
        b = a.brins[0]
        self.assertTrue(degradation_reconstituee(b, b.degradations_externes[0]))
        # Arc ordinaire, plaie recouverte (cal à dessiner) ou direction
        # sans profil : secteur toujours dessiné.
        for kw in ({"direction_unique": False, "grade_fin": 25},
                   {"recouverte": True}, {"grade_debut": 200,
                                          "grade_fin": 200}):
            b2 = self._arbre(**kw).brins[0]
            self.assertFalse(degradation_reconstituee(
                b2, b2.degradations_externes[0]), kw)

    def test_secteur_non_dessine_avec_le_detail(self) -> None:
        from PIL import Image, ImageDraw

        from pil_render import _pil_draw_degradations

        def pixels(a: Arbre) -> int:
            img = Image.new("RGB", (400, 400), (0, 255, 0))
            _pil_draw_degradations(ImageDraw.Draw(img), a.brins[0],
                                   200, 200, 2.0, 8.0)
            return sum(n for n, c in img.getcolors(1 << 20)
                       if c == _rgb(COLOR_ROT))
        a = self._arbre()
        self.assertEqual(pixels(a), 0)
        set_detail_profils(False)
        try:
            self.assertGreater(pixels(a), 0)   # flèche classique : secteur
        finally:
            set_detail_profils(True)


class DegradationDansEcorceTests(unittest.TestCase):
    """Profil sans tronçon « Écorce », dégradé dès la surface : l'écorce
    est dégradée, la zone reconstituée la traverse et se peint après elle
    (sinon l'écorce paraît saine par-dessus)."""

    def test_seule_la_direction_sans_ecorce_traverse(self) -> None:
        a = _arbre(_prof(0, (0, 10, NATURE_DEGRADE), (10, 22, NATURE_SAIN)),
                   _prof(100, (0, 2, NATURE_ECORCE), (2, 5, NATURE_DEGRADE),
                         (5, 22, NATURE_SAIN)))
        zones = zones_dans_ecorce(a)[NATURE_DEGRADE]
        self.assertTrue(zones)
        r_max = max(r for poly in zones for _g, r in poly)
        self.assertAlmostEqual(r_max, 22.0)        # jusqu'à la surface
        for poly in zones:                         # bornées à l'écorce
            self.assertTrue(all(r <= 22.0 + 1e-9 for _g, r in poly))
        # Le dégradé sous l'écorce mesurée (100 gr) ne la traverse pas.
        a.brins[0].sondages = a.brins[0].sondages[1:] + [
            _prof(0, (0, 2, NATURE_ECORCE), (2, 10, NATURE_DEGRADE),
                  (10, 22, NATURE_SAIN))]
        self.assertEqual(zones_dans_ecorce(a)[NATURE_DEGRADE], [])


class ZonesTests(unittest.TestCase):
    def test_moins_de_deux_directions(self) -> None:
        a = _arbre(_prof(0, (5, 10, NATURE_DEGRADE), (10, 22, NATURE_SAIN)))
        self.assertEqual(_deg(a), [])

    def test_lineaire_apparie_et_effile(self) -> None:
        a = _arbre(_prof(0, (7, 12, NATURE_DEGRADE), (12, 22, NATURE_SAIN)),
                   _prof(50, (9, 14, NATURE_DEGRADE), (14, 22, NATURE_SAIN)),
                   _prof(100, (0, 22, NATURE_SAIN)))    # sain
        polys = _deg(a)
        g = [sorted({round(p[0], 6) for p in poly}) for poly in polys]
        # 0→50 : intervalles appariés ; 50→100 : s'éteint à mi-chemin (75).
        self.assertEqual((g[0][0], g[0][-1]), (0.0, 50.0))
        self.assertEqual((g[1][0], g[1][-1]), (50.0, 75.0))
        self.assertEqual(len(polys), 2)              # rien entre 100 et 0

    def test_categories_interpolees_separement(self) -> None:
        a = _arbre(_prof(0, (7, 12, NATURE_CAVITE), (12, 22, NATURE_SAIN)),
                   _prof(50, (7, 12, NATURE_DEGRADE), (12, 22, NATURE_SAIN)))
        z = zones_par_categorie(a)
        # Chaque catégorie vue d'un seul côté s'éteint à mi-chemin.
        self.assertEqual(len(z[NATURE_CAVITE]), 1)
        self.assertEqual(max(p[0] for p in z[NATURE_CAVITE][0]), 25.0)
        self.assertEqual(min(p[0] for p in z[NATURE_DEGRADE][0]), 25.0)
        self.assertEqual(z[NON_MESURE], [])

    def test_zones_bornees_par_le_contour(self) -> None:
        """Rayons locaux différents : l'interpolation linéaire de la zone
        dépasserait le contour lissé par cosinus (arbre 57)."""
        a = _arbre(_prof(0, (2, 25, NATURE_DEGRADE)),
                   _prof(100, (2, 15, NATURE_DEGRADE)))
        b = a.brins[0]
        b.diametres_locaux = {0: 50.0, 100: 30.0}      # R 25 puis 15
        for poly in _deg(a):
            for g, r in poly:
                self.assertLessEqual(r, b.rayon_a_grade(g) + 1e-9,
                                     (g, r))

    def test_ecart_trop_grand(self) -> None:
        a = _arbre(_prof(0, (7, 12, NATURE_DEGRADE), (12, 22, NATURE_SAIN)),
                   _prof(250, (7, 12, NATURE_DEGRADE), (12, 22, NATURE_SAIN)))
        polys = _deg(a)
        self.assertEqual(len(polys), 1)              # 250→400 seulement
        gs = sorted({p[0] for p in polys[0]})
        self.assertEqual((gs[0], gs[-1]), (250.0, 400.0))

    def test_regles_pire_et_proche(self) -> None:
        a = _arbre(_prof(0, (7, 12, NATURE_DEGRADE), (12, 22, NATURE_SAIN)),
                   _prof(50, (0, 22, NATURE_SAIN)))
        pire = _deg(a, REGLE_PIRE)
        self.assertEqual(len(pire), 1)
        self.assertEqual(sorted({p[0] for p in pire[0]})[-1], 50.0)
        proche = _deg(a, REGLE_PROCHE)
        self.assertEqual(sorted({p[0] for p in proche[0]})[-1], 25.0)


class HachuresTests(unittest.TestCase):
    def test_carre(self) -> None:
        segs = hachures([(0, 0), (100, 0), (100, 100), (0, 100)], 10, 0)
        self.assertEqual(len(segs), 10)              # v = 0, 10, …, 90
        for (x0, y0), (x1, y1) in segs:
            self.assertAlmostEqual(y0, y1)
            self.assertEqual((round(x0), round(x1)), (0, 100))


def _rgb(h: str) -> tuple:
    return tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))


class RenduTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_detail_profils(True)

    def _couleurs(self, a: Arbre) -> set:
        from pil_render import render_arbre_to_pil_image
        img = render_arbre_to_pil_image(a, 600, 600, show_title=False)
        return {c for _n, c in img.convert("RGB").getcolors(1 << 22)}

    def test_cavite_et_non_mesure_dessines_seulement_avec_detail(self) -> None:
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 7, NATURE_SAIN),
                         (7, 12, NATURE_CAVITE)),     # forage arrêté à r = 10
                   _prof(50, (0, 2, NATURE_ECORCE), (2, 7, NATURE_SAIN),
                         (7, 12, NATURE_CAVITE)))
        c = self._couleurs(a)
        self.assertIn(_rgb(COLOR_CAVITE), c)
        self.assertIn(_rgb(COLOR_NON_MESURE_TRAIT), c)
        set_detail_profils(False)
        self.assertNotIn(_rgb(COLOR_CAVITE), self._couleurs(a))

    def test_ordre_de_dessin_non_mesure_par_dessus(self) -> None:
        from PIL import Image, ImageDraw

        from pil_render import _pil_draw_reconstitution
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 7, NATURE_SAIN),
                         (7, 12, NATURE_DEGRADE)),
                   _prof(50, (0, 2, NATURE_ECORCE), (2, 7, NATURE_SAIN),
                         (7, 12, NATURE_DEGRADE)))
        img = Image.new("RGB", (400, 400), (0, 255, 0))
        _pil_draw_reconstitution(ImageDraw.Draw(img), a.brins[0],
                                 200, 200, 8.0)
        c = {col for _n, col in img.getcolors(1 << 20)}
        self.assertIn(_rgb(COLOR_ROT), c)
        self.assertIn(_rgb(COLOR_NON_MESURE_TRAIT), c)


if __name__ == "__main__":
    unittest.main()
