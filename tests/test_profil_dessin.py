"""Étape 4 de l'import .rgp : dessin du profil le long du sondage."""

from __future__ import annotations

import unittest

from diagnostic import profil_render_data, sondage_render_data
from model import (
    NATURE_CAVITE,
    NATURE_DEGRADE,
    NATURE_ECORCE,
    NATURE_SAIN,
    NATURES_PROFIL,
    Arbre,
    SegmentProfil,
    Sondage,
)
from palette import COLOR_CAVITE, COULEUR_CLASSE, COULEUR_NATURE_PROFIL


def _arbre(profil: bool = True) -> Arbre:
    a = Arbre(numero_arbre="12")
    b = a.brins[0]
    b.rayon_tronc_cm = 20.0
    b.diametre_sous_ecorce_cm = 40.0
    b.epaisseur_ecorce_cm = 2.0
    segs = [SegmentProfil(0, 2, NATURE_ECORCE),
            SegmentProfil(2, 10, NATURE_SAIN),
            SegmentProfil(10, 30, NATURE_CAVITE),
            SegmentProfil(30, 50, NATURE_DEGRADE)] if profil else []
    b.sondages = [Sondage(numero=1, grade=0, bois_sain_cm=8.0,
                          bois_altere_cm=12.0, profil=segs),
                  Sondage(numero=2, grade=100, bois_sain_cm=20.0)]
    return a


class ProfilRenderDataTests(unittest.TestCase):
    def test_couleurs_pour_chaque_nature(self) -> None:
        self.assertEqual(set(COULEUR_NATURE_PROFIL), set(NATURES_PROFIL))

    def test_sans_profil_rien(self) -> None:
        self.assertEqual(profil_render_data(_arbre(False).brins[0],
                                            0, 0, 1.0), [])

    def test_positions_et_traversee_de_la_moelle(self) -> None:
        segs = profil_render_data(_arbre().brins[0], 0, 0, 1.0)
        ys = [(round(sg.p0[1], 6), round(sg.p1[1], 6), sg.nature)
              for sg in segs]
        # Nord = y négatif ; R_ext = 22. Passé la moelle (r < 0), le
        # tronçon continue au sud et s'arrête à l'écorce opposée (−22).
        self.assertEqual(ys, [(-22.0, -20.0, NATURE_ECORCE),
                              (-20.0, -12.0, NATURE_SAIN),
                              (-12.0, 8.0, NATURE_CAVITE),
                              (8.0, 22.0, NATURE_DEGRADE)])

    def test_rotation_de_brin(self) -> None:
        b = _arbre().brins[0]
        sg = profil_render_data(b, 0, 0, 1.0, rotation_grades=100)[0]
        self.assertAlmostEqual(sg.p0[0], 22.0)   # tourné vers l'est
        self.assertAlmostEqual(sg.p0[1], 0.0)

    def test_drapeau_a_profil(self) -> None:
        items = sondage_render_data(_arbre().brins[0], "libre", 40.0,
                                    0, 0, 20.0, 1.0, 0.0, COULEUR_CLASSE)
        self.assertEqual([it.a_profil for it in items], [True, False])


def _couleurs(img: object) -> set:
    return {c for _n, c in img.convert("RGB").getcolors(1 << 22)}  # type: ignore[attr-defined]


class RenduPilTests(unittest.TestCase):
    def test_bande_cavite_dessinee(self) -> None:
        from pil_render import render_arbre_to_pil_image
        sans = render_arbre_to_pil_image(_arbre(False), 600, 600,
                                         show_title=False)
        avec = render_arbre_to_pil_image(_arbre(), 600, 600,
                                         show_title=False)
        cav = tuple(int(COLOR_CAVITE[i:i + 2], 16) for i in (1, 3, 5))
        self.assertNotIn(cav, _couleurs(sans))
        self.assertIn(cav, _couleurs(avec))
        cache = render_arbre_to_pil_image(_arbre(), 600, 600,
                                          show_title=False,
                                          show_sondages=False)
        self.assertNotIn(cav, _couleurs(cache))


if __name__ == "__main__":
    unittest.main()
