"""Étape 4 de l'import .rgp : dessin du profil le long du sondage."""

from __future__ import annotations

import unittest

from diagnostic import (
    detail_profils,
    profil_render_data,
    set_detail_profils,
    sondage_render_data,
)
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
    def tearDown(self) -> None:
        set_detail_profils(True)

    def test_choix_fleche_ou_detail(self) -> None:
        self.assertTrue(detail_profils())
        set_detail_profils(False)
        self.assertEqual(profil_render_data(_arbre().brins[0], 0, 0, 1.0), [])
        items = sondage_render_data(_arbre().brins[0], "libre", 40.0,
                                    0, 0, 20.0, 1.0, 0.0, COULEUR_CLASSE,
                                    decalage_pastille_px=5.0)
        self.assertEqual([it.a_profil for it in items], [False, False])
        self.assertEqual(items[0].bullet_center, items[0].arrow_start)

    def test_pastille_rangee_a_cote_de_la_bande(self) -> None:
        items = sondage_render_data(_arbre().brins[0], "libre", 40.0,
                                    0, 0, 20.0, 1.0, 0.0, COULEUR_CLASSE,
                                    decalage_pastille_px=5.0)
        x0, y0 = items[0].arrow_start           # nord : (0, -20)
        bx, by = items[0].bullet_center
        self.assertAlmostEqual(bx - x0, 5.0)     # décalée vers l'est
        self.assertAlmostEqual(by, y0)
        self.assertEqual(items[1].bullet_center, items[1].arrow_start)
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
        # La partie passée au-delà de la moelle vient EN PREMIER (dessinée
        # dessous) : elle ne masque pas la mesure d'un sondage opposé.
        self.assertEqual(ys, [(0.0, 8.0, NATURE_CAVITE),
                              (8.0, 22.0, NATURE_DEGRADE),
                              (-22.0, -20.0, NATURE_ECORCE),
                              (-20.0, -12.0, NATURE_SAIN),
                              (-12.0, 0.0, NATURE_CAVITE)])

    def test_traversee_sous_la_mesure_du_sondage_oppose(self) -> None:
        # Nord : forage traversant, dégradé à 34–40 cm = près de l'écorce
        # sud. Sud : son propre forage y trouve du bois sain → c'est lui
        # qui reste visible (dessiné après), comme dans la section.
        a = Arbre(numero_arbre="52")
        b = a.brins[0]
        b.rayon_tronc_cm = 20.0
        b.sondages = [
            Sondage(grade=0, bois_sain_cm=5.0, profil=[
                SegmentProfil(0, 5, NATURE_SAIN),
                SegmentProfil(5, 34, NATURE_DEGRADE),
                SegmentProfil(34, 40, NATURE_DEGRADE)]),
            Sondage(grade=200, bois_sain_cm=20.0, profil=[
                SegmentProfil(0, 20, NATURE_SAIN)])]
        segs = profil_render_data(b, 0, 0, 1.0)
        dernier_au_sud = [sg.nature for sg in segs
                          if sg.p0[1] > 0 or sg.p1[1] > 0][-1]
        self.assertEqual(dernier_au_sud, NATURE_SAIN)

    def test_rotation_de_brin(self) -> None:
        b = _arbre().brins[0]
        sg = next(x for x in profil_render_data(b, 0, 0, 1.0,
                                                rotation_grades=100)
                  if x.nature == NATURE_ECORCE)
        self.assertAlmostEqual(sg.p0[0], 22.0)   # tourné vers l'est
        self.assertAlmostEqual(sg.p0[1], 0.0)

    def test_drapeau_a_profil(self) -> None:
        items = sondage_render_data(_arbre().brins[0], "libre", 40.0,
                                    0, 0, 20.0, 1.0, 0.0, COULEUR_CLASSE)
        self.assertEqual([it.a_profil for it in items], [True, False])


def _couleurs(img: object) -> set:
    return {c for _n, c in img.convert("RGB").getcolors(1 << 22)}  # type: ignore[attr-defined]


class RenduPilTests(unittest.TestCase):
    def tearDown(self) -> None:
        set_detail_profils(True)

    def test_fleche_legendee_seulement_si_dessinee(self) -> None:
        from pil_render import a_des_fleches
        a = _arbre()
        self.assertTrue(a_des_fleches(a))           # n° 2 sans profil
        a.brins[0].sondages = a.brins[0].sondages[:1]
        self.assertFalse(a_des_fleches(a))          # que des bandes
        set_detail_profils(False)
        self.assertTrue(a_des_fleches(a))           # retour aux flèches

    def test_fleche_seule_si_detail_desactive(self) -> None:
        from pil_render import render_arbre_to_pil_image
        set_detail_profils(False)
        img = render_arbre_to_pil_image(_arbre(), 600, 600, show_title=False,
                                        show_legend=True)
        cav = tuple(int(COLOR_CAVITE[i:i + 2], 16) for i in (1, 3, 5))
        self.assertNotIn(cav, _couleurs(img))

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
        # Sondages masqués : la bande disparaît ; la cavité reconstituée
        # (étape 5) reste dessinée dans la section, comme la cavité classique.
        self.assertIn(cav, _couleurs(cache))
        self.assertNotEqual(cache.tobytes(), avec.tobytes())


if __name__ == "__main__":
    unittest.main()
