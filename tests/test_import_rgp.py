"""Tests du lecteur de mesures IML ``.rgp`` (`import_rgp`).

Les fichiers sont **synthétiques** (même structure que le PD400, firmware
1.83) : aucune donnée de client n'entre dans le dépôt. Un test optionnel
rejoue le lecteur sur un vrai dossier de campagne si la variable
d'environnement ``RGP_DIR`` pointe dessus (ex. la campagne POISSY du
29/01/2026 : 37 fichiers, 34 importables).
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from import_rgp import (
    CAVITE,
    DEGRADE,
    ECORCE,
    NON_RECONNU,
    SAIN,
    UNITE_DEGRE,
    UNITE_GRADE,
    RgpError,
    controler_hauteurs,
    decouper_nom,
    direction_en_grades,
    direction_la_plus_proche,
    interpreter_champs_objet,
    lire_rgp,
    nature_du_libelle,
    regrouper_par_arbre,
    trier_lot,
)

Seg = Tuple[float, float, str]


def _rgp(remarque: str, segments: Sequence[Seg] = (), *, numero: int = 1,
         heure: Tuple[int, int] = (11, 30), profondeur: float = 30.0,
         diametre: float = 0.0, objets: Optional[List[str]] = None
         ) -> Dict[str, Any]:
    starts = [s[0] for s in segments] + [0.0] * (6 - len(segments))
    stops = [s[1] for s in segments] + [0.0] * (6 - len(segments))
    textes = [s[2] for s in segments] + [""] * (6 - len(segments))
    return {
        "device": "0F02", "version": 2,
        "header": {
            "snrMachine": "PD400-0000", "verFirmware": "1.83",
            "number": numero, "idNumber": "ESSAI", "remark": remarque,
            "dateYear": 2026, "dateMonth": 1, "dateDay": 29,
            "timeHour": heure[0], "timeMinute": heure[1], "timeSecond": 0,
            "deviceLength": 40.10, "depthMsmt": profondeur,
            "tiltOn": 1, "tiltAngle": 84.5, "diameter": diametre,
        },
        "profile": {"drill": [1.0, 2.0], "feed": [1.0, 2.0]},
        "app": {"object": objets if objets is not None else [""] * 5,
                "assessment": {"start": starts, "stop": stops,
                               "text": textes, "color": [0] * 6}},
    }


class _Dossier(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.dossier = Path(self._tmp.name)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def ecrire(self, nom: str, data: Dict[str, Any],
               encodage: str = "latin-1") -> Path:
        p = self.dossier / nom
        # Comme PD-Tools Pro : JSON non échappé, texte en Latin-1.
        p.write_bytes(json.dumps(data, ensure_ascii=False).encode(encodage))
        return p


class LectureTests(_Dossier):
    def test_segments_et_entete(self) -> None:
        p = self.ecrire("m1.rgp", _rgp("219P2", [
            (0.0, 2.06, "Ecorce"), (2.06, 24.69, "Bois sain"),
            (24.69, 26.61, "Bois degradé"), (26.61, 33.07, "Bois sain"),
            (33.07, 38.38, "Cavité")], numero=6, profondeur=38.37))
        m = lire_rgp(p)
        self.assertEqual(m.remarque, "219P2")
        self.assertEqual((m.nom.arbre, m.nom.numero), ("219", 2))
        self.assertEqual(m.numero_mesure, 6)
        self.assertEqual(m.id_campagne, "ESSAI")
        self.assertAlmostEqual(m.profondeur_cm, 38.37)
        self.assertAlmostEqual(m.longueur_meche_cm, 40.10)
        self.assertEqual(m.inclinaison_deg, 84.5)
        self.assertIsNone(m.diametre_sur_ecorce_cm)
        self.assertEqual([s.nature for s in m.segments],
                         [ECORCE, SAIN, DEGRADE, SAIN, CAVITE])
        self.assertEqual(m.segments[2].libelle, "Bois degradé")
        self.assertAlmostEqual(m.segments[1].longueur_cm, 22.63)
        self.assertTrue(m.analysee)
        self.assertEqual(m.firmware, "1.83")

    def test_utf8_accepte_aussi(self) -> None:
        p = self.ecrire("m.rgp", _rgp("1P1", [(0, 5, "Cavité")]), "utf-8")
        self.assertEqual(lire_rgp(p).segments[0].nature, CAVITE)

    def test_diametre_renseigne(self) -> None:
        p = self.ecrire("m.rgp", _rgp("1P1", diametre=85.0))
        self.assertEqual(lire_rgp(p).diametre_sur_ecorce_cm, 85.0)

    def test_champs_objet_conserves_bruts(self) -> None:
        p = self.ecrire("m.rgp", _rgp("1P1", objets=["130", "NO", "Linde",
                                                     "Wiesloch", "Meier"]))
        self.assertEqual(lire_rgp(p).champs_objet,
                         ("130", "NO", "Linde", "Wiesloch", "Meier"))

    def test_emplacements_vides_ignores_et_tri(self) -> None:
        p = self.ecrire("m.rgp", _rgp("1P1", [
            (5.0, 10.0, "Bois sain"), (0.0, 0.0, ""), (0.0, 5.0, "Ecorce")]))
        m = lire_rgp(p)
        self.assertEqual([s.nature for s in m.segments], [ECORCE, SAIN])

    def test_sans_analyse(self) -> None:
        m = lire_rgp(self.ecrire("m.rgp", _rgp("732P3REF")))
        self.assertFalse(m.analysee)
        self.assertEqual(m.segments, [])

    def test_fichier_binaire_refuse(self) -> None:
        p = self.dossier / "ancien.rgp"
        p.write_bytes(b"\x00\x01RGP\xff\xfe binaire")
        with self.assertRaises(RgpError):
            lire_rgp(p)

    def test_json_sans_entete_refuse(self) -> None:
        p = self.dossier / "x.rgp"
        p.write_text('{"device": "0F02"}', encoding="utf-8")
        with self.assertRaises(RgpError):
            lire_rgp(p)

    def test_fichier_absent(self) -> None:
        with self.assertRaises(RgpError):
            lire_rgp(self.dossier / "absent.rgp")


class LibellesTests(unittest.TestCase):
    def test_natures(self) -> None:
        cas = {"Ecorce": ECORCE, "écorce": ECORCE, "Rinde": ECORCE,
               "Bois sain": SAIN, "  bois   SAIN ": SAIN, "Intakt": SAIN,
               "Bois degradé": DEGRADE, "Bois dégradé": DEGRADE,
               "Cavité": CAVITE, "Pourriture": NON_RECONNU, "": NON_RECONNU}
        for lib, attendu in cas.items():
            with self.subTest(lib=lib):
                self.assertEqual(nature_du_libelle(lib), attendu)


class NomTests(unittest.TestCase):
    def test_noms(self) -> None:
        n = decouper_nom("732P3REF")
        self.assertEqual((n.arbre, n.numero, n.est_ref, n.anomalie),
                         ("732", 3, True, ""))
        n = decouper_nom("345P1")
        self.assertEqual((n.arbre, n.numero, n.est_ref, n.anomalie),
                         ("345", 1, False, ""))
        self.assertTrue(decouper_nom("672p4ref").est_ref)

    def test_references_sans_numero(self) -> None:
        for nom, suffixe in (("57 PREF", "REF"), ("57 PREF2", "REF2"),
                             ("57 pref", "REF")):
            with self.subTest(nom=nom):
                n = decouper_nom(nom)
                self.assertEqual((n.arbre, n.numero, n.est_ref, n.suffixe,
                                  n.anomalie), ("57", None, True, suffixe, ""))
        # Un vrai sondage « 57 P1 » n'est pas une référence.
        n = decouper_nom("57 P1")
        self.assertEqual((n.arbre, n.numero, n.est_ref), ("57", 1, False))

    def test_reference_sans_numero_ecartee_du_lot(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            ms = []
            for i, nom in enumerate(("57 P1", "57 PREF", "57 PREF2")):
                p = Path(d) / f"m{i}.rgp"
                p.write_text(json.dumps(_rgp(
                    nom, [(0, 1, "Ecorce"), (1, 9, "Bois sain")]
                    if i == 0 else [], numero=i + 1)), encoding="utf-8")
                ms.append(lire_rgp(p))
        t = trier_lot(ms)
        self.assertEqual([x.importee for x in t], [True, False, False])
        self.assertEqual(t[1].motif_exclusion, "Sondage de référence (REF)")
        self.assertEqual(t[1].avertissements, [])

    def test_direction_dans_la_remarque_signalee(self) -> None:
        n = decouper_nom("59P1190")
        self.assertEqual(n.numero, 1190)  # jamais interprété en direction
        self.assertIn("suspect", n.anomalie)

    def test_nom_non_conforme(self) -> None:
        n = decouper_nom("chêne du parc")
        self.assertIsNone(n.numero)
        self.assertTrue(n.anomalie)

    def test_suffixe_inattendu(self) -> None:
        self.assertIn("inattendu", decouper_nom("12P3bis").anomalie)


class TriTests(_Dossier):
    def _lot(self) -> List[Any]:
        sain = [(0.0, 1.5, "Ecorce"), (1.5, 30.0, "Bois sain")]
        return [lire_rgp(self.ecrire(f"{i}.rgp", d)) for i, d in enumerate([
            _rgp("732P3", sain, numero=1),
            _rgp("732P3REF", numero=2),
            _rgp("345P1", numero=3, heure=(15, 32), profondeur=3.31),
            _rgp("345P1", sain, numero=4, heure=(15, 33)),
            _rgp("59P1190", sain, numero=5),
            _rgp("59P2", [(0.5, 1.9, "Ecorce"), (1.9, 30.0, "Truc")],
                 numero=6),
        ])]

    def test_exclusions_et_avertissements(self) -> None:
        triees = trier_lot(self._lot())
        statuts = [(t.mesure.remarque, t.importee, t.motif_exclusion)
                   for t in triees]
        self.assertEqual([s[1] for s in statuts],
                         [True, False, False, True, True, True])
        self.assertIn("référence", statuts[1][2])
        self.assertIn("Aucune analyse", statuts[2][2])
        self.assertIn("suspect", triees[4].avertissements[0])
        av = triees[5].avertissements
        self.assertTrue(any("Truc" in a for a in av))
        self.assertTrue(any("0.50" in a for a in av))

    def test_doublon_garde_le_plus_recent(self) -> None:
        sain = [(0.0, 30.0, "Bois sain")]
        lot = [lire_rgp(self.ecrire("a.rgp", _rgp("1P1", sain, numero=1,
                                                  heure=(10, 0)))),
               lire_rgp(self.ecrire("b.rgp", _rgp("1p1", sain, numero=2,
                                                  heure=(10, 5))))]
        triees = trier_lot(lot)
        self.assertEqual([t.importee for t in triees], [False, True])
        self.assertIn("Doublon", triees[0].motif_exclusion)

    def test_trous_et_chevauchements(self) -> None:
        m = lire_rgp(self.ecrire("m.rgp", _rgp("1P1", [
            (0.0, 2.0, "Ecorce"), (2.5, 10.0, "Bois sain"),
            (9.0, 20.0, "Cavité")])))
        av = trier_lot([m])[0].avertissements
        self.assertTrue(any("Trou" in a for a in av))
        self.assertTrue(any("chevauchent" in a for a in av))

    def test_regroupement(self) -> None:
        groupes = regrouper_par_arbre(trier_lot(self._lot()))
        self.assertEqual(list(groupes), ["732", "345", "59"])
        self.assertEqual(len(groupes["732"]), 2)


class DirectionTests(unittest.TestCase):
    def test_conversion(self) -> None:
        self.assertAlmostEqual(direction_en_grades(270, UNITE_DEGRE), 300.0)
        self.assertAlmostEqual(direction_en_grades(350, UNITE_GRADE), 350.0)
        self.assertAlmostEqual(direction_en_grades(360, UNITE_DEGRE), 0.0)
        self.assertAlmostEqual(direction_en_grades(-90, UNITE_DEGRE), 300.0)
        with self.assertRaises(ValueError):
            direction_en_grades(10, "radian")

    def test_direction_la_plus_proche(self) -> None:
        self.assertEqual(direction_la_plus_proche(300.0), (300, 0.0))
        g, ecart = direction_la_plus_proche(
            direction_en_grades(190, UNITE_DEGRE))   # 211,1 gr
        self.assertEqual(g, 200)
        self.assertAlmostEqual(ecart, 11.111, places=2)
        self.assertEqual(direction_la_plus_proche(395.0), (0, 5.0))
        # Égalité (12,5 gr de part et d'autre) : le plus petit grade.
        self.assertEqual(direction_la_plus_proche(12.5)[0], 0)


class HauteurTests(unittest.TestCase):
    def test_meme_plan_avec_tolerance(self) -> None:
        self.assertEqual(controler_hauteurs([130, 132, 134.9]),
                         (True, 132.0, ""))

    def test_ecart_bloquant(self) -> None:
        ok, h, msg = controler_hauteurs([130, 135])
        self.assertFalse(ok)
        self.assertIsNone(h)
        self.assertIn("même plan", msg)

    def test_hauteur_manquante(self) -> None:
        ok, _, msg = controler_hauteurs([130, None])
        self.assertFalse(ok)
        self.assertIn("renseigner", msg)

    def test_vide(self) -> None:
        self.assertFalse(controler_hauteurs([])[0])


@unittest.skipUnless(os.environ.get("RGP_DIR"),
                     "RGP_DIR non défini (dossier réel de mesures .rgp)")
class DossierReelTests(unittest.TestCase):
    """Rejoue le lecteur sur un vrai dossier (hors dépôt)."""

    def test_tout_le_dossier_se_lit(self) -> None:
        fichiers = sorted(Path(os.environ["RGP_DIR"]).glob("*.rgp"))
        self.assertTrue(fichiers)
        triees = trier_lot(lire_rgp(f) for f in fichiers)
        for t in triees:
            if t.importee:
                self.assertTrue(t.mesure.segments)
                self.assertFalse(t.mesure.libelles_non_reconnus,
                                 t.mesure.remarque)


if __name__ == "__main__":
    unittest.main()


class DiametreTraversantTests(unittest.TestCase):
    def _mesure(self, segs: Sequence[Seg], diametre: float) -> Any:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.rgp"
            p.write_text(json.dumps(_rgp("52 P4", segs, diametre=diametre)),
                         encoding="utf-8")
            return lire_rgp(p)

    def test_forage_traversant_mesure_le_diametre(self) -> None:
        m = self._mesure([(0.05, 0.69, "Ecorce"), (0.69, 25.7, "Bois sain"),
                          (25.7, 26.43, "Ecorce")], 30.0)
        self.assertEqual(m.diametre_mesure_outil_cm, 26.43)
        self.assertEqual(m.diametre_sur_ecorce_cm, 30.0)   # valeur saisie

    def test_forage_non_traversant(self) -> None:
        m = self._mesure([(0.05, 0.69, "Ecorce"),
                          (0.69, 25.7, "Bois sain")], 30.0)
        self.assertIsNone(m.diametre_mesure_outil_cm)
        m = self._mesure([(0.0, 1.0, "Ecorce")], 30.0)
        self.assertIsNone(m.diametre_mesure_outil_cm)


class ChampsObjetTests(unittest.TestCase):
    """`app.object` = [hauteur, direction, essence, lieu, N°] (confirmé)."""

    def test_fichier_rempli(self) -> None:
        o = interpreter_champs_objet(
            ("5 cm", "345 grade", "Populus nigra", "Ville-d'Avray", "N°57"))
        self.assertEqual((o.hauteur_cm, o.direction, o.unite_direction),
                         (5.0, 345.0, UNITE_GRADE))
        self.assertEqual((o.essence, o.lieu, o.numero_arbre),
                         ("Populus nigra", "Ville-d'Avray", "57"))

    def test_hauteur_en_metres_convertie_en_cm(self) -> None:
        self.assertEqual(interpreter_champs_objet(
            ("1 m", "", "", "", "")).hauteur_cm, 100.0)
        self.assertEqual(interpreter_champs_objet(
            ("1,5 m", "", "", "", "")).hauteur_cm, 150.0)

    def test_direction_sans_unite_ou_en_degres(self) -> None:
        o = interpreter_champs_objet(("5 cm", "10", "", "", ""))
        self.assertEqual((o.direction, o.unite_direction), (10.0, None))
        o = interpreter_champs_objet(("5 cm", "270°", "", "", ""))
        self.assertEqual((o.direction, o.unite_direction),
                         (270.0, UNITE_DEGRE))

    def test_valeurs_ambigues_laissees_vides(self) -> None:
        o = interpreter_champs_objet(("12", "nord", "", "", ""))
        self.assertEqual((o.hauteur_cm, o.direction), (None, None))
        self.assertEqual(interpreter_champs_objet(("", "", "", "", "")),
                         interpreter_champs_objet(()))

    def test_depuis_un_fichier(self) -> None:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "m.rgp"
            p.write_text(json.dumps(_rgp(
                "57 P1", diametre=101.0,
                objets=["5 cm", "345 grade", "Populus nigra", "X", "N°57"])),
                encoding="utf-8")
            m = lire_rgp(p)
        self.assertEqual(m.objet.hauteur_cm, 5.0)
        self.assertEqual(m.diametre_sur_ecorce_cm, 101.0)
