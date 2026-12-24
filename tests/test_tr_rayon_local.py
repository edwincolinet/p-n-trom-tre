"""Le t/R par sondage se rapporte au rayon LOCAL dans toutes les sorties.

Régression (2026-12-24, mission 431_13) : la fiche PDF, le CSV des sondages
et l'onglet Diagnostic divisaient la PRBS par le rayon GÉNÉRAL du brin. Une
direction saine jusqu'au centre et de rayon local supérieur au rayon général
affichait donc un t/R > 100 %, et les autres directions étaient décalées.
"""

from __future__ import annotations

import csv
import os
import tempfile
import unittest
from unittest import mock

import bareme
from bareme import classer_prbs
from export import prbs_table_rows_par_sondage
from model import Arbre, Brin, Chantier, DegradationExterne, Sondage
from tests.test_app import _SKIP_REASON, _SKIP_TK

# (grade, rayon local, PRBS) ; rayon général = 41,58 cm (arbre 343). La
# dernière direction change de classe selon le rayon retenu : 12,4 / 40,96
# = 30,3 % (Vert), 12,4 / 41,58 = 29,8 % (Orange).
_RAYON_GENERAL = 41.58
_MESURES = ((0, 41.99, 41.99), (100, 42.59, 2.7), (150, 41.85, 41.85),
            (275, 40.96, 12.4))
_ATTENDU = ["100.0", "6.3", "100.0", "30.3"]
_CLASSES = ["Vert", "Rouge", "Vert", "Vert"]


def _brin(label: str = "") -> Brin:
    b = Brin(label=label, rayon_tronc_cm=_RAYON_GENERAL)
    for n, (g, r_loc, prbs) in enumerate(_MESURES, start=1):
        b.diametres_locaux[g] = 2 * r_loc
        b.sondages.append(Sondage(numero=n, grade=g, bois_sain_cm=prbs,
                                  bois_altere_cm=r_loc - prbs))
    return b


def _chantier(n_brins: int = 1) -> Chantier:
    a = Arbre(numero_arbre="343", port_arbre="semi-libre")
    a.brins = ([_brin()] if n_brins == 1
               else [_brin("ab"[i]) for i in range(n_brins)])
    return Chantier(nom="431_13", arbres=[a])


class _SeuilsParDefaut(unittest.TestCase):
    def setUp(self) -> None:
        avant = bareme.get_groupes()
        bareme.set_groupes(bareme.GROUPES_DEFAUT)
        self.addCleanup(bareme.set_groupes, avant)


class TrRayonLocalTests(_SeuilsParDefaut):
    def _csv(self, chantier: Chantier) -> "list[tuple[str, str]]":
        import app_exports
        with tempfile.TemporaryDirectory() as d:
            out = os.path.join(d, "s.csv")
            with mock.patch("app_exports.filedialog.asksaveasfilename",
                            return_value=out):
                app_exports.export_csv_mission(mock.MagicMock(), chantier)
            with open(out, encoding="utf-8-sig", newline="") as f:
                lignes = list(csv.reader(f, delimiter=";"))
        i = next(k for k, r in enumerate(lignes) if "t/R (%)" in r)
        c_tr = lignes[i].index("t/R (%)")
        c_cl = lignes[i].index("Classe")
        return [(r[c_tr], r[c_cl]) for r in lignes[i + 1:] if r]

    def _pdf(self, chantier: Chantier) -> "list[tuple[str, str]]":
        """Couples (t/R, classe) écrits dans le tableau de la fiche."""
        import fiche_pdf
        from pil_render import HAS_PIL
        if not HAS_PIL:
            self.skipTest("Pillow absent")
        textes: "list[str]" = []
        ecrire = fiche_pdf._Page.text

        def espion(page, x, y, txt, *args, **kwargs):
            textes.append(str(txt))
            return ecrire(page, x, y, txt, *args, **kwargs)

        with mock.patch.object(fiche_pdf._Page, "text", espion):
            fiche_pdf.render_fiche_arbre(fiche_pdf._new_pdf(),
                                         chantier.arbres[0], chantier)
        # Dans une ligne du tableau, la classe suit immédiatement le t/R.
        return [(t, c) for t, c in zip(textes, textes[1:])
                if c in ("Vert", "Orange", "Rouge")
                and t.replace(".", "", 1).isdigit()]

    def test_csv(self):
        self.assertEqual(self._csv(_chantier()),
                         list(zip(_ATTENDU, _CLASSES)))

    def test_fiche_pdf(self):
        self.assertEqual(self._pdf(_chantier()),
                         list(zip(_ATTENDU, _CLASSES)))

    def test_cepee(self):
        attendu = list(zip(_ATTENDU, _CLASSES)) * 2
        self.assertEqual(self._csv(_chantier(2)), attendu)
        self.assertEqual(self._pdf(_chantier(2)), attendu)

    def test_accord_avec_les_exports_tableur(self):
        """Dégradation externe comprise : même t/R partout."""
        c = _chantier()
        c.arbres[0].degradations_externes.append(DegradationExterne(
            grade_debut=275, grade_fin=300, profondeur_cm=3.0,
            comprend_ecorce=False))
        tableur = [(f"{100 * r['ratio_tR']:.1f}", r["classe"])
                   for r in prbs_table_rows_par_sondage(
                       c.arbres[0], classer_prbs)]
        self.assertEqual(self._csv(c), tableur)
        self.assertEqual(self._pdf(c), tableur)


@unittest.skipIf(_SKIP_TK, _SKIP_REASON)
class TrRayonLocalOngletTests(_SeuilsParDefaut):
    def test_tableau_de_l_onglet_diagnostic(self):
        import tkinter as tk

        from pane_diagnostic import DiagnosticPane
        root = tk.Tk()
        self.addCleanup(root.destroy)
        host = mock.MagicMock()
        host._current_arbre.return_value = _chantier().arbres[0]
        pane = DiagnosticPane(root, host)
        pane.refresh()
        t = pane.tbl_prbs
        self.assertEqual(
            [(t.set(i, "tR"), t.item(i, "tags")[0])
             for i in t.get_children()],
            list(zip(_ATTENDU, [c.lower() for c in _CLASSES])))


if __name__ == "__main__":
    unittest.main()
