"""Étape 6 de l'import .rgp : forage arrêté dans le bois sain avant le
centre (décision Edwin 2026-12-12 : « non concluant » sous le seuil vert)."""

from __future__ import annotations

import unittest

from diagnostic import (
    CLASSE_NON_CONCLUANT,
    genet_diagnostic,
    n_sondages_concluants,
    paroi_saine_foree_cm,
    repartition_classes,
    sondage_non_concluant,
)
from model import (
    NATURE_DEGRADE,
    NATURE_ECORCE,
    NATURE_SAIN,
    Arbre,
    SegmentProfil,
    Sondage,
)


def _court(g: int, fin_cm: float, numero: int = 1) -> Sondage:
    """Forage importé arrêté à `fin_cm` dans le bois sain (PRBS = R)."""
    return Sondage(numero=numero, grade=g, bois_sain_cm=20.0,
                   profil=[SegmentProfil(0, 2, NATURE_ECORCE),
                           SegmentProfil(2, fin_cm, NATURE_SAIN)],
                   profondeur_forage_cm=fin_cm)


def _arbre(*sondages: Sondage) -> Arbre:
    a = Arbre(numero_arbre="1", port_arbre="libre")
    b = a.brins[0]
    b.rayon_tronc_cm = 20.0
    b.epaisseur_ecorce_cm = 2.0
    b.sondages = list(sondages)
    return a


def _complet(g: int, numero: int) -> Sondage:
    return Sondage(numero=numero, grade=g, bois_sain_cm=20.0)


class ParoiForeeTests(unittest.TestCase):
    def test_court_dans_le_sain(self) -> None:
        a = _arbre(_court(0, 6.0))
        s = a.sondages[0]
        self.assertAlmostEqual(paroi_saine_foree_cm(a.brins[0], s), 4.0)
        # 4 / 20 = 0,20 < 0,30 (seuil vert, port libre) → non concluant.
        self.assertTrue(sondage_non_concluant(a.brins[0], s, "libre"))
        # Architecturé : seuil vert 0,20 → 5 / 20 = 0,25 suffit → Vert.
        a2 = _arbre(_court(0, 7.0))
        self.assertFalse(sondage_non_concluant(a2.brins[0], a2.sondages[0],
                                               "architecturé"))

    def test_paroi_suffisante_reste_classee(self) -> None:
        a = _arbre(_court(0, 10.0))           # 8 / 20 = 0,40 ≥ 0,30
        self.assertFalse(sondage_non_concluant(a.brins[0], a.sondages[0],
                                               "libre"))

    def test_centre_atteint_ou_alteration(self) -> None:
        self.assertIsNone(paroi_saine_foree_cm(
            _arbre().brins[0], _court(0, 22.0)))
        s = Sondage(grade=0, bois_sain_cm=4.0, bois_altere_cm=16.0,
                    profil=[SegmentProfil(0, 2, NATURE_ECORCE),
                            SegmentProfil(2, 6, NATURE_SAIN),
                            SegmentProfil(6, 9, NATURE_DEGRADE)])
        self.assertIsNone(paroi_saine_foree_cm(_arbre(s).brins[0], s))
        # Saisie manuelle : jamais concernée.
        m = Sondage(grade=0, bois_sain_cm=20.0)
        self.assertIsNone(paroi_saine_foree_cm(_arbre(m).brins[0], m))


class DiagnosticTests(unittest.TestCase):
    def test_non_compte_dans_les_4_sondages(self) -> None:
        a = _arbre(_court(0, 6.0, 1), _complet(100, 2), _complet(200, 3),
                   _complet(300, 4))
        snap = repartition_classes(a)
        self.assertEqual(snap.n_sondees, 3)
        self.assertFalse(snap.diagnostic_fiable)
        self.assertEqual(snap.non_concluants, (1,))
        self.assertEqual(n_sondages_concluants(a.brins[0], "libre"), 3)
        self.assertFalse(genet_diagnostic(a).fiable)
        a.brins[0].sondages.append(_complet(50, 5))
        snap = repartition_classes(a)
        self.assertTrue(snap.diagnostic_fiable)
        self.assertEqual(snap.classe_globale, "Vert")

    def test_table_export(self) -> None:
        from bareme import classer_prbs
        from export import prbs_table_rows_par_sondage
        a = _arbre(_court(0, 6.0, 1), _complet(100, 2))
        rows = prbs_table_rows_par_sondage(a, classer_prbs)
        self.assertEqual([r["classe"] for r in rows],
                         [CLASSE_NON_CONCLUANT, "Vert"])
        self.assertIsNone(rows[0]["ratio_tR"])

    def test_exports_tableur_et_html(self) -> None:
        import os
        import tempfile

        from bareme import classer_prbs
        from export import export_prbs_html
        from model import Chantier
        from palette import COULEUR_CLASSE
        a = _arbre(_court(0, 6.0, 1), _complet(100, 2))
        c = Chantier(nom="t", arbres=[a])
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.html")
            export_prbs_html(a, c, p, couleur_classe=COULEUR_CLASSE,
                             classer_prbs=classer_prbs)
            with open(p, encoding="utf-8") as f:
                html = f.read()
        self.assertIn(CLASSE_NON_CONCLUANT, html)
        self.assertIn("non concluant", html)

    def test_resume_signale(self) -> None:
        from diagnostic import diagnostic_summary_lines
        a = _arbre(_court(0, 6.0, 1), _complet(100, 2))
        txt = "\n".join(diagnostic_summary_lines(a))
        self.assertIn("Sondage 1 non concluant", txt)


if __name__ == "__main__":
    unittest.main()
