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
    SegmentProfil,
    Sondage,
)
from palette import COLOR_RECONSTITUE
from reconstruction import (
    REGLE_PIRE,
    REGLE_PROCHE,
    a_reconstituer,
    intervalles_par_direction,
    zones_reconstituees,
)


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
        # R_ext = 22 : dégradé + cavité fusionnés = rayons 5 → 15.
        self.assertEqual(iv[0], [(5.0, 15.0)])
        self.assertEqual(iv[100], [(0.0, 8.0)])      # moelle → R − PRBS
        self.assertEqual(iv[300], [])                # sain : une donnée
        self.assertTrue(a_reconstituer(a))
        self.assertFalse(a_reconstituer(_arbre(Sondage(grade=0))))

    def test_traversee_de_la_moelle(self) -> None:
        a = _arbre(_prof(0, (0, 2, NATURE_ECORCE), (2, 20, NATURE_SAIN),
                         (20, 30, NATURE_DEGRADE)))
        iv = intervalles_par_direction(a)
        self.assertEqual(iv[0], [(0.0, 2.0)])
        self.assertEqual(iv[200], [(0.0, 8.0)])      # l'autre côté
        # Un sondage propre au sud prime sur la traversée.
        a.brins[0].sondages.append(Sondage(grade=200, bois_sain_cm=20.0))
        self.assertEqual(intervalles_par_direction(a)[200], [])


class ZonesTests(unittest.TestCase):
    def test_moins_de_deux_directions(self) -> None:
        a = _arbre(_prof(0, (5, 10, NATURE_DEGRADE)))
        self.assertEqual(zones_reconstituees(a), [])

    def test_lineaire_apparie_et_effile(self) -> None:
        a = _arbre(_prof(0, (7, 12, NATURE_DEGRADE)),
                   _prof(50, (9, 14, NATURE_DEGRADE)),
                   _prof(100, (0, 22, NATURE_SAIN)))    # sain
        polys = zones_reconstituees(a)
        g = [sorted({round(p[0], 6) for p in poly}) for poly in polys]
        # 0→50 : intervalles appariés ; 50→100 : s'éteint à mi-chemin (75).
        self.assertEqual((g[0][0], g[0][-1]), (0.0, 50.0))
        self.assertEqual((g[1][0], g[1][-1]), (50.0, 75.0))
        self.assertEqual(len(polys), 2)              # rien entre 100 et 0

    def test_ecart_trop_grand(self) -> None:
        a = _arbre(_prof(0, (7, 12, NATURE_DEGRADE)),
                   _prof(250, (7, 12, NATURE_DEGRADE)))
        polys = zones_reconstituees(a)
        self.assertEqual(len(polys), 1)              # 250→400 seulement
        gs = sorted({p[0] for p in polys[0]})
        self.assertEqual((gs[0], gs[-1]), (250.0, 400.0))

    def test_regles_pire_et_proche(self) -> None:
        a = _arbre(_prof(0, (7, 12, NATURE_DEGRADE)), _prof(50, (0, 22, NATURE_SAIN)))
        pire = zones_reconstituees(a, REGLE_PIRE)
        self.assertEqual(len(pire), 1)
        self.assertEqual(sorted({p[0] for p in pire[0]})[-1], 50.0)
        proche = zones_reconstituees(a, REGLE_PROCHE)
        self.assertEqual(sorted({p[0] for p in proche[0]})[-1], 25.0)


class HachuresTests(unittest.TestCase):
    def test_carre(self) -> None:
        segs = hachures([(0, 0), (100, 0), (100, 100), (0, 100)], 10, 0)
        self.assertEqual(len(segs), 10)              # v = 0, 10, …, 90
        for (x0, y0), (x1, y1) in segs:
            self.assertAlmostEqual(y0, y1)
            self.assertEqual((round(x0), round(x1)), (0, 100))


class RenduTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_detail_profils(True)

    def test_reconstitution_dessinee_seulement_avec_detail(self) -> None:
        from pil_render import render_arbre_to_pil_image
        a = _arbre(_prof(0, (7, 12, NATURE_DEGRADE)),
                   _prof(50, (9, 14, NATURE_DEGRADE)))
        coul = tuple(int(COLOR_RECONSTITUE[i:i + 2], 16) for i in (1, 3, 5))

        def couleurs() -> set:
            img = render_arbre_to_pil_image(a, 600, 600, show_title=False)
            return {c for _n, c in img.convert("RGB").getcolors(1 << 22)}
        self.assertIn(coul, couleurs())
        set_detail_profils(False)
        self.assertNotIn(coul, couleurs())


if __name__ == "__main__":
    unittest.main()
