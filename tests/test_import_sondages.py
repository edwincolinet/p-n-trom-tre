"""Tests du cœur pur de l'import de sondages .rgp (`import_sondages`)."""

from __future__ import annotations

import unittest
from datetime import datetime
from typing import Dict, List, Optional, Sequence, Tuple

from import_rgp import (
    CAVITE,
    DEGRADE,
    ECORCE,
    NON_RECONNU,
    SAIN,
    UNITE_DEGRE,
    UNITE_GRADE,
    MesureRgp,
    Segment,
    decouper_nom,
    trier_lot,
)
from import_sondages import (
    LigneImport,
    ParametresArbre,
    appliquer_import,
    arbres_importables,
    convertir_profil,
    problemes_arbre,
    problemes_ligne,
    proposer_direction,
    resume_segments,
)
from model import Arbre, Brin, Chantier, DegradationExterne, Sondage

_NATURE = {"E": ECORCE, "S": SAIN, "D": DEGRADE, "C": CAVITE,
           "?": NON_RECONNU}


def segs(*spec: Tuple[float, float, str]) -> List[Segment]:
    return [Segment(a, b, _NATURE[n], n) for a, b, n in spec]


def mesure(nom: str, segments: Sequence[Segment], numero: int = 1
           ) -> MesureRgp:
    return MesureRgp(chemin=f"{nom}.rgp", numero_mesure=numero,
                     id_campagne="ESSAI", remarque=nom,
                     nom=decouper_nom(nom),
                     date=datetime(2026, 1, 29, 11, numero),
                     profondeur_cm=40.0, longueur_meche_cm=40.1,
                     inclinaison_deg=85.0, diametre_sur_ecorce_cm=None,
                     segments=list(segments))


def ligne(nom: str, segments: Sequence[Segment], grade: Optional[int] = 0,
          hauteur: Optional[float] = 130.0, numero: int = 1) -> LigneImport:
    li = LigneImport.depuis(trier_lot([mesure(nom, segments, numero)])[0])
    li.grade = grade
    li.direction_saisie = None if grade is None else float(grade)
    li.hauteur_cm = hauteur
    return li


class ConvertirProfilTests(unittest.TestCase):
    def test_cavite_centree_classique(self) -> None:
        p = convertir_profil(segs((0, 1.5, "E"), (1.5, 13.5, "S"),
                                  (13.5, 28, "D")), 30.0)
        self.assertEqual((p.ecorce_cm, p.bois_sain_cm,
                          p.degradation_externe_cm), (1.5, 12.0, 0.0))

    def test_alternance_paroi_externe_seule(self) -> None:
        p = convertir_profil(segs((0, 1.4, "E"), (1.4, 26, "S"),
                                  (26, 28.5, "D"), (28.5, 40, "S")), 40.0)
        self.assertAlmostEqual(p.bois_sain_cm, 24.6)
        self.assertTrue(any("Îlots" in n for n in p.notes))

    def test_cavite_et_degrade_meme_traitement(self) -> None:
        a = convertir_profil(segs((0, 2, "E"), (2, 16, "S"),
                                  (16, 22, "C")), 30.0)
        b = convertir_profil(segs((0, 2, "E"), (2, 16, "S"),
                                  (16, 22, "D")), 30.0)
        self.assertEqual(a.bois_sain_cm, b.bois_sain_cm)

    def test_degrade_des_l_ecorce_sous_ecorce(self) -> None:
        p = convertir_profil(segs((0, 2.45, "E"), (2.45, 23.2, "D"),
                                  (23.2, 30, "S"), (30, 40, "D")), 40.0)
        self.assertAlmostEqual(p.degradation_externe_cm, 20.75)
        # Paroi totale (dégradation comprise) : sain ajusté = 27.55 − 20.75.
        self.assertAlmostEqual(p.bois_sain_cm, 27.55)
        self.assertFalse(p.degradation_comprend_ecorce)

    def test_degrade_sans_ecorce(self) -> None:
        p = convertir_profil(segs((0.02, 16.8, "D"), (16.8, 40, "S")), 30.0)
        self.assertEqual(p.ecorce_cm, 0.0)
        self.assertAlmostEqual(p.degradation_externe_cm, 16.8)
        self.assertTrue(p.degradation_comprend_ecorce)
        self.assertEqual(p.bois_sain_cm, 30.0)   # sain jusqu'au centre

    def test_sain_jusqu_au_bout_sans_centre(self) -> None:
        p = convertir_profil(segs((0, 2, "E"), (2, 40, "S")), 50.0)
        self.assertEqual(p.bois_sain_cm, 50.0)
        self.assertTrue(any("Centre non atteint" in n for n in p.notes))

    def test_debut_non_analyse_compte_comme_ecorce(self) -> None:
        p = convertir_profil(segs((3.02, 33, "S")), 40.0)
        self.assertEqual(p.ecorce_cm, 3.02)
        self.assertTrue(p.notes)

    def test_libelle_inconnu_arrete_la_paroi(self) -> None:
        p = convertir_profil(segs((0, 1, "E"), (1, 10, "S"),
                                  (10, 20, "?")), 30.0)
        self.assertEqual(p.bois_sain_cm, 9.0)

    def test_paroi_bornee_au_rayon(self) -> None:
        p = convertir_profil(segs((0, 1, "E"), (1, 35, "S"),
                                  (35, 40, "D")), 20.0)
        self.assertEqual(p.bois_sain_cm, 20.0)


class DirectionTests(unittest.TestCase):
    def test_exacte_ou_a_mapper(self) -> None:
        self.assertEqual(proposer_direction(270, UNITE_DEGRE),
                         (300, 300, 0.0))
        exact, sugg, ecart = proposer_direction(190, UNITE_DEGRE)
        self.assertIsNone(exact)
        self.assertEqual(sugg, 200)
        self.assertGreater(ecart, 0)
        self.assertEqual(proposer_direction(300, None), (None, None, 0.0))


class ProblemesLigneTests(unittest.TestCase):
    SEG = segs((0, 1, "E"), (1, 20, "S"))

    def test_ligne_prete(self) -> None:
        self.assertEqual(problemes_ligne(ligne("12P1", self.SEG),
                                         UNITE_GRADE), [])

    def test_unite_toujours_demandee(self) -> None:
        p = problemes_ligne(ligne("12P1", self.SEG), None)
        self.assertTrue(any("Unité" in x for x in p))

    def test_nom_suspect_bloque_puis_corrige(self) -> None:
        li = ligne("59P1190", self.SEG)
        self.assertTrue(problemes_ligne(li, UNITE_GRADE))
        li.nom = "59P1"
        self.assertEqual(problemes_ligne(li, UNITE_GRADE), [])

    def test_direction_hors_grille_a_mapper(self) -> None:
        li = ligne("12P1", self.SEG, grade=None)
        li.direction_saisie = 190.0
        p = problemes_ligne(li, UNITE_DEGRE)
        self.assertTrue(any("200 gr" in x for x in p))

    def test_hauteur_et_libelle(self) -> None:
        li = ligne("12P1", segs((0, 1, "E"), (1, 9, "?")), hauteur=None)
        p = problemes_ligne(li, UNITE_GRADE)
        self.assertTrue(any("Hauteur" in x for x in p))
        self.assertTrue(any("non reconnu" in x for x in p))

    def test_ligne_decochee_ignoree(self) -> None:
        li = ligne("12P1", self.SEG, grade=None, hauteur=None)
        li.incluse = False
        self.assertEqual(problemes_ligne(li, None), [])


class ProblemesArbreTests(unittest.TestCase):
    SEG = segs((0, 1, "E"), (1, 20, "S"), (20, 30, "D"))

    def _bloq(self, lignes: List[LigneImport], diam: Optional[float] = 80,
              chantier: Optional[Chantier] = None) -> List[str]:
        return problemes_arbre("12", lignes,
                               ParametresArbre(diametre_sur_ecorce_cm=diam),
                               UNITE_GRADE, chantier or Chantier())[0]

    def test_pret(self) -> None:
        self.assertEqual(self._bloq([ligne("12P1", self.SEG, 0),
                                     ligne("12P2", self.SEG, 100)]), [])

    def test_diametre_manquant(self) -> None:
        self.assertTrue(self._bloq([ligne("12P1", self.SEG)], diam=None))

    def test_hauteurs_tolerance_5_cm(self) -> None:
        ok = [ligne("12P1", self.SEG, 0, 130),
              ligne("12P2", self.SEG, 100, 134.5)]
        self.assertEqual(self._bloq(ok), [])
        ko = [ligne("12P1", self.SEG, 0, 130),
              ligne("12P2", self.SEG, 100, 135)]
        self.assertTrue(any("même plan" in b for b in self._bloq(ko)))

    def test_hauteur_de_l_arbre_existant(self) -> None:
        ch = Chantier()
        a = Arbre(numero_arbre="12", hauteur_sondage_cm=100)
        a.brins[0].sondages.append(Sondage(grade=200, bois_sain_cm=10))
        ch.arbres = [a]
        b = self._bloq([ligne("12P1", self.SEG, 0, 130)], chantier=ch)
        self.assertTrue(any("existant" in x for x in b))

    def test_meme_direction(self) -> None:
        b = self._bloq([ligne("12P1", self.SEG, 0),
                        ligne("12P2", self.SEG, 0)])
        self.assertTrue(any("même direction" in x for x in b))

    def test_meme_numero(self) -> None:
        b = self._bloq([ligne("12P1", self.SEG, 0),
                        ligne("12P1", self.SEG, 100, numero=2)])
        self.assertTrue(any("même n°" in x for x in b))

    def test_chevauchement_degradation_existante(self) -> None:
        ch = Chantier()
        a = Arbre(numero_arbre="12")
        a.brins[0].degradations_externes.append(
            DegradationExterne(grade_debut=0, grade_fin=50))
        ch.arbres = [a]
        li = ligne("12P1", segs((0, 1, "E"), (1, 5, "D"), (5, 30, "S")), 0)
        b = self._bloq([li], chantier=ch)
        self.assertTrue(any("chevaucherait" in x for x in b))


class AppliquerTests(unittest.TestCase):
    def _params(self, d: float = 80.0) -> Dict[str, ParametresArbre]:
        return {"12": ParametresArbre(diametre_sur_ecorce_cm=d)}

    def test_nouvel_arbre(self) -> None:
        ch = Chantier()
        ch.arbres = []
        lignes = [
            ligne("12P1", segs((0, 2, "E"), (2, 14, "S"), (14, 30, "D")), 0,
                  130, numero=1),
            ligne("12P2", segs((0, 1, "E"), (1, 21, "D"), (21, 40, "S")), 100,
                  132, numero=2),
            ligne("12P3", segs((0, 1.5, "E"), (1.5, 40, "S")), 200, 131,
                  numero=3),
        ]
        r = appliquer_import(ch, lignes, self._params(), UNITE_GRADE)
        self.assertEqual((r.arbres_crees, r.nb_sondages, r.nb_degradations),
                         (["12"], 3, 1))
        a = ch.arbres[0]
        b: Brin = a.brins[0]
        self.assertEqual(a.hauteur_sondage_cm, 131.0)
        self.assertEqual(b.epaisseur_ecorce_cm, 1.5)          # médiane
        self.assertAlmostEqual(b.diametre_sous_ecorce_cm, 77.0)
        self.assertAlmostEqual(b.rayon_tronc_cm, 38.5)
        self.assertEqual(b.epaisseurs_ecorce_locales,
                         {0: 2.0, 100: 1.0, 200: 1.5})
        sain = {s.grade: s.bois_sain_cm for s in b.sondages}
        self.assertEqual(sain[0], 12.0)
        self.assertEqual(sain[100], 38.5)      # sain jusqu'au centre
        self.assertEqual(sain[200], 38.5)
        for s in b.sondages:
            self.assertAlmostEqual(s.bois_sain_cm + s.bois_altere_cm, 38.5)
            self.assertIn("Import PD-Tools Pro", s.commentaire)
        deg = b.degradations_externes[0]
        self.assertEqual((deg.grade_debut, deg.grade_fin, deg.profondeur_cm,
                          deg.comprend_ecorce, deg.direction_unique),
                         (100, 100, 20.0, False, True))

    def test_complete_un_arbre_existant(self) -> None:
        ch = Chantier()
        a = Arbre(numero_arbre="12", essence="Tilleul")
        a.brins[0].sondages = [Sondage(grade=0, bois_sain_cm=5),
                               Sondage(grade=300, bois_sain_cm=7)]
        ch.arbres = [a]
        li = ligne("12P1", segs((0, 2, "E"), (2, 14, "S"), (14, 30, "D")), 0)
        r = appliquer_import(ch, [li], self._params(), UNITE_GRADE)
        self.assertEqual(r.arbres_completes, ["12"])
        self.assertEqual(len(ch.arbres), 1)
        self.assertEqual(ch.arbres[0].essence, "Tilleul")
        sain = {s.grade: s.bois_sain_cm for s in a.brins[0].sondages}
        self.assertEqual(sain, {0: 12.0, 300: 7.0})
        self.assertEqual([s.numero for s in a.brins[0].sondages], [1, 2])

    def test_refuse_si_bloque(self) -> None:
        ch = Chantier()
        li = ligne("12P1", segs((0, 2, "E"), (2, 30, "S")), 0, hauteur=None)
        with self.assertRaises(ValueError):
            appliquer_import(ch, [li], self._params(), UNITE_GRADE)

    def test_arbre_decoche_ignore(self) -> None:
        ch = Chantier()
        ch.arbres = []
        li = ligne("12P1", segs((0, 2, "E"), (2, 30, "S")), 0, hauteur=None)
        params = {"12": ParametresArbre(None, importer=False)}
        self.assertEqual(arbres_importables([li], params, UNITE_GRADE, ch),
                         ([], {}))
        r = appliquer_import(ch, [li], params, UNITE_GRADE)
        self.assertEqual(r.nb_sondages, 0)
        self.assertEqual(ch.arbres, [])


class ResumeTests(unittest.TestCase):
    def test_resume(self) -> None:
        self.assertEqual(resume_segments(segs((0, 1.35, "E"),
                                              (1.35, 13.41, "S"))),
                         "écorce 0,0–1,4 · sain 1,4–13,4")


if __name__ == "__main__":
    unittest.main()
