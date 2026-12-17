"""Étape 3 de l'import .rgp : profil complet conservé dans le sondage."""

from __future__ import annotations

import copy
import json
import unittest

import import_rgp
from campagnes import nouvelle_campagne
from import_rgp import UNITE_GRADE
from import_sondages import ParametresArbre, appliquer_import
from model import (
    NATURE_CAVITE,
    NATURE_DEGRADE,
    NATURE_ECORCE,
    NATURE_NON_RECONNU,
    NATURE_SAIN,
    NATURES_PROFIL,
    Arbre,
    Chantier,
    SegmentProfil,
    Sondage,
)
from persistence import chantier_from_dict, chantier_to_dict
from tests.test_import_sondages import ligne, segs


def _profil() -> list:
    return [SegmentProfil(1.4, 13.4, NATURE_SAIN, "Bois sain"),
            SegmentProfil(0.0, 1.4, NATURE_ECORCE, "Ecorce"),
            SegmentProfil(13.4, 28.0, NATURE_DEGRADE, "Bois degradé")]


def _chantier(sondage: Sondage) -> Chantier:
    ch = Chantier()
    a = Arbre(numero_arbre="12")
    a.brins[0].rayon_tronc_cm = 30.0
    a.brins[0].sondages = [sondage]
    ch.arbres = [a]
    return ch


class SegmentProfilTests(unittest.TestCase):
    def test_natures_alignees_sur_le_lecteur(self) -> None:
        self.assertEqual(set(NATURES_PROFIL), set(import_rgp.NATURES))

    def test_normalisation(self) -> None:
        seg = SegmentProfil(-1, -5, "inconnue", None)  # type: ignore[arg-type]
        self.assertEqual((seg.debut_cm, seg.fin_cm, seg.nature, seg.libelle),
                         (0.0, 0.0, NATURE_NON_RECONNU, ""))
        self.assertEqual(SegmentProfil(2, 5, NATURE_CAVITE).longueur_cm, 3.0)

    def test_sondage_trie_et_tolere_les_dicts(self) -> None:
        s = Sondage(grade=0, profil=[  # type: ignore[list-item]
            {"debut_cm": 5, "fin_cm": 9, "nature": "sain"},
            SegmentProfil(0, 5, NATURE_ECORCE),
            {"debut_cm": "abc"},                 # illisible : ignoré
            "n'importe quoi"])
        self.assertEqual([sg.nature for sg in s.profil],
                         [NATURE_ECORCE, NATURE_SAIN])
        self.assertTrue(s.a_profil)
        self.assertFalse(Sondage(grade=0).a_profil)

    def test_oublier_profil(self) -> None:
        s = Sondage(grade=0, profil=_profil(), profondeur_forage_cm=28.0,
                    profil_source="PD-Tools Pro 12P1")
        s.oublier_profil()
        self.assertEqual((s.profil, s.profondeur_forage_cm, s.profil_source),
                         ([], None, ""))


class PersistanceTests(unittest.TestCase):
    def test_aller_retour(self) -> None:
        s = Sondage(grade=100, bois_sain_cm=12.0, bois_altere_cm=18.0,
                    profil=_profil(), profondeur_forage_cm=28.0,
                    profil_source="PD-Tools Pro 12P1 (mesure 3)")
        d = json.loads(json.dumps(chantier_to_dict(_chantier(s))))
        relu = chantier_from_dict(d).arbres[0].brins[0].sondages[0]
        self.assertEqual(relu.profil, s.profil)
        self.assertEqual(relu.profondeur_forage_cm, 28.0)
        self.assertEqual(relu.profil_source, s.profil_source)

    def test_sans_profil_le_fichier_ne_change_pas(self) -> None:
        d = chantier_to_dict(_chantier(Sondage(grade=0, bois_sain_cm=5.0)))
        sd = d["arbres"][0]["brins"][0]["sondages"][0]
        for cle in ("profil", "profondeur_forage_cm", "profil_source"):
            self.assertNotIn(cle, sd)

    def test_ancien_fichier_se_charge(self) -> None:
        d = chantier_to_dict(_chantier(Sondage(grade=0, bois_sain_cm=5.0)))
        s = chantier_from_dict(copy.deepcopy(d)).arbres[0].brins[0].sondages[0]
        self.assertEqual((s.profil, s.profondeur_forage_cm, s.profil_source),
                         ([], None, ""))

    def test_releve_archive_garde_le_profil(self) -> None:
        ch = _chantier(Sondage(grade=0, bois_sain_cm=12.0,
                               bois_altere_cm=18.0, profil=_profil(),
                               profondeur_forage_cm=28.0))
        nouvelle_campagne(ch, ch.arbres[0], "01/02/2027")
        d = json.loads(json.dumps(chantier_to_dict(ch)))
        a = chantier_from_dict(d).arbres[0]
        attendu = sorted(_profil(), key=lambda sg: sg.debut_cm)
        self.assertEqual(a.campagnes[0].arbre.brins[0].sondages[0].profil,
                         attendu)
        self.assertEqual(a.brins[0].sondages[0].profil, attendu)


class ImportTests(unittest.TestCase):
    def test_import_remplit_le_profil(self) -> None:
        ch = Chantier()
        ch.arbres = []
        lignes = [ligne("12P1", segs((0, 2, "E"), (2, 14, "S"),
                                     (14, 30, "D")), 0, numero=1),
                  ligne("12P2", segs((0, 1, "E"), (1, 40, "S")), 100,
                        numero=2),
                  ligne("12P3", segs((0, 1, "E"), (1, 40, "S")), 200,
                        numero=3)]
        appliquer_import(ch, lignes,
                         {"12": ParametresArbre(diametre_sur_ecorce_cm=80.0)},
                         UNITE_GRADE)
        s0 = ch.arbres[0].brins[0].sondages[0]
        self.assertEqual([(sg.debut_cm, sg.fin_cm, sg.nature, sg.libelle)
                          for sg in s0.profil],
                         [(0, 2, NATURE_ECORCE, "E"), (2, 14, NATURE_SAIN, "S"),
                          (14, 30, NATURE_DEGRADE, "D")])
        # Mesure de 40 cm, analyse arrêtée à 30 cm : la suite n'est pas
        # mesurée (décision Edwin 2026-12-17).
        self.assertEqual(s0.profondeur_forage_cm, 30.0)
        self.assertIn("12P1", s0.profil_source)


if __name__ == "__main__":
    unittest.main()


class DirectionUniqueJsonTests(unittest.TestCase):
    """`direction_unique` n'est écrit que s'il est vrai : une mission sans
    import s'enregistre comme avant."""

    def test_omis_si_faux_conserve_si_vrai(self) -> None:
        from model import Chantier, DegradationExterne
        a = Arbre(numero_arbre="1", rayon_tronc_cm=20.0)
        a.degradations_externes.append(DegradationExterne(numero=1))
        a.degradations_externes.append(DegradationExterne(
            numero=2, grade_debut=200, grade_fin=200, direction_unique=True))
        d = chantier_to_dict(Chantier(nom="t", arbres=[a]))
        degs = d["arbres"][0]["brins"][0]["degradations_externes"]
        self.assertNotIn("direction_unique", degs[0])
        self.assertTrue(degs[1]["direction_unique"])
        relu = chantier_from_dict(json.loads(json.dumps(d)))
        self.assertEqual([g.direction_unique
                          for g in relu.arbres[0].degradations_externes],
                         [False, True])
