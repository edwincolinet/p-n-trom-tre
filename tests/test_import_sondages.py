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
    recalculer_bois_sain,
    resume_segments,
    segments_analyses,
    trous_analyse,
)
from model import (
    Arbre,
    Brin,
    Chantier,
    DegradationExterne,
    Releve,
    SegmentProfil,
    Sondage,
)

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

    def test_alternance_tout_le_bois_sain(self) -> None:
        p = convertir_profil(segs((0, 1.4, "E"), (1.4, 26, "S"),
                                  (26, 28.5, "D"), (28.5, 40, "S")), 40.0)
        self.assertAlmostEqual(p.bois_sain_cm, 24.6 + 11.5)
        self.assertTrue(any("additionné" in n for n in p.notes))

    def test_petit_defaut_pres_de_l_ecorce(self) -> None:
        # Arbre 343, sondage 2 : 1,37 cm de dégradé à 2,7 cm de l'écorce.
        p = convertir_profil(segs((0, 3.91, "E"), (3.91, 6.61, "S"),
                                  (6.61, 7.98, "D"), (7.98, 39.95, "S")),
                             42.59)
        self.assertAlmostEqual(p.bois_sain_cm, 2.7 + 31.97)

    def test_bois_sain_derriere_une_cavite(self) -> None:
        # Décision 2026-12-24 : sans exception d'épaisseur ni de nature.
        p = convertir_profil(segs((0, 1, "E"), (1, 6, "S"), (6, 16, "C"),
                                  (16, 26, "S")), 30.0)
        self.assertAlmostEqual(p.bois_sain_cm, 15.0)

    def test_bois_sain_compte_jusqu_au_centre(self) -> None:
        # Au-delà de la moelle, le forage est dans la paroi opposée.
        p = convertir_profil(segs((0, 1, "E"), (1, 6, "S"), (6, 11, "D"),
                                  (11, 36, "S")), 20.0)
        self.assertAlmostEqual(p.bois_sain_cm, 5 + 10)
        p = convertir_profil(segs((0, 1, "E"), (1, 6, "S"), (6, 26, "D"),
                                  (26, 36, "S")), 20.0)
        self.assertAlmostEqual(p.bois_sain_cm, 5)

    def test_degradation_externe_et_defaut_interne(self) -> None:
        # Arbre 344, sondage 1 : la paroi totale garde la dégradation
        # externe, déduite ensuite par le diagnostic.
        p = convertir_profil(segs((0, 2, "E"), (2, 12, "D"), (12, 24, "S"),
                                  (24, 27, "D"), (27, 37, "S")), 40.0)
        self.assertAlmostEqual(p.degradation_externe_cm, 10.0)
        self.assertAlmostEqual(p.bois_sain_cm, 22.0 + 10.0)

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
        # Pas de tronçon « Écorce » : écorce inconnue → écorce de l'arbre
        # (2 cm) ; l'analyse commence à 0,02 cm = surface de l'arbre.
        p = convertir_profil(segs((0.02, 16.8, "D"), (16.8, 40, "S")), 30.0,
                             2.0)
        self.assertEqual(p.ecorce_cm, 2.0)
        self.assertFalse(p.ecorce_mesuree)
        self.assertTrue(p.degradation_comprend_ecorce)
        # Profondeur depuis la surface (écorce comprise) : 16,78 cm, soit
        # 14,78 cm de bois perdu.
        self.assertAlmostEqual(p.degradation_externe_cm, 16.78)
        self.assertEqual(p.bois_sain_cm, 30.0)   # sain jusqu'au centre

    def test_sain_jusqu_au_bout_sans_centre(self) -> None:
        p = convertir_profil(segs((0, 2, "E"), (2, 40, "S")), 50.0)
        self.assertEqual(p.bois_sain_cm, 50.0)
        self.assertTrue(any("Centre non atteint" in n for n in p.notes))

    def test_debut_non_analyse_hors_de_l_arbre(self) -> None:
        # Décision Edwin 2026-12-17 : ce qui précède la 1re analyse
        # n'appartient pas à l'arbre — jamais compté comme écorce.
        p = convertir_profil(segs((3.02, 4, "E"), (4, 33, "S")), 40.0)
        self.assertAlmostEqual(p.ecorce_cm, 0.98)
        self.assertTrue(p.ecorce_mesuree)
        p = convertir_profil(segs((3.02, 33, "S")), 40.0, 1.5)
        self.assertEqual(p.ecorce_cm, 1.5)
        self.assertFalse(p.ecorce_mesuree)

    def test_segments_ramenes_a_la_surface_et_trous(self) -> None:
        s = segments_analyses(segs((0.2, 10, "D"), (10, 39.3, "S")))
        self.assertEqual([(round(x.debut_cm, 4), round(x.fin_cm, 4))
                          for x in s], [(0.0, 9.8), (9.8, 39.1)])
        self.assertEqual(trous_analyse(segs((0, 1, "E"), (1, 10, "S"),
                                            (12, 30, "D"))), [(10, 12)])
        self.assertEqual(trous_analyse(segs((0.2, 1, "E"), (1, 10, "S"))),
                         [])

    def test_libelle_inconnu_arrete_la_paroi(self) -> None:
        p = convertir_profil(segs((0, 1, "E"), (1, 10, "S"),
                                  (10, 20, "?")), 30.0)
        self.assertEqual(p.bois_sain_cm, 9.0)

    def test_paroi_bornee_au_rayon(self) -> None:
        p = convertir_profil(segs((0, 1, "E"), (1, 35, "S"),
                                  (35, 40, "D")), 20.0)
        self.assertEqual(p.bois_sain_cm, 20.0)


class RecalculTests(unittest.TestCase):
    """Missions importées avant la règle « tout le bois sain »."""

    def _arbre(self) -> Arbre:
        a = Arbre(numero_arbre="343")
        b = a.brins[0]
        b.rayon_tronc_cm, b.diametre_sous_ecorce_cm = 40.0, 80.0
        profil = [SegmentProfil(0, 5, "sain", "S"),
                  SegmentProfil(5, 6, "degrade", "D"),
                  SegmentProfil(6, 36, "sain", "S")]
        b.sondages = [
            Sondage(grade=0, bois_sain_cm=5, bois_altere_cm=35,
                    compartimentation="active", profil=profil,
                    commentaire="Import\nÎlots de bois sain après la zone "
                    "dégradée : dessinés plus tard, non comptés dans la PRBS"),
            Sondage(grade=100, bois_sain_cm=5, bois_altere_cm=35),
            Sondage(grade=200, bois_sain_cm=40, profil=[
                SegmentProfil(0, 30, "sain", "S")])]
        return a

    def test_recalcul_et_releves_archives(self) -> None:
        a = self._arbre()
        a.campagnes = [Releve(date="01/01/2025", arbre=self._arbre())]
        ch = Chantier()
        ch.arbres = [a]
        self.assertEqual(recalculer_bois_sain(ch), (2, ["343"]))
        for x in (a, a.campagnes[0].arbre):
            s = x.brins[0].sondages
            self.assertEqual([t.bois_sain_cm for t in s], [35, 5, 40])
            self.assertEqual(s[0].bois_altere_cm, 5)
            self.assertEqual(s[0].compartimentation, "active")
            self.assertIn("additionné", s[0].commentaire)
            self.assertNotIn("non comptés", s[0].commentaire)
        # Deuxième passage : plus rien à faire.
        self.assertEqual(recalculer_bois_sain(ch), (0, []))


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

    def test_trou_dans_l_analyse_bloque(self) -> None:
        li = ligne("12P1", segs((0, 1, "E"), (1, 10, "S"), (12, 20, "D")))
        p = problemes_ligne(li, UNITE_GRADE)
        self.assertTrue(any("Trou dans l'analyse" in x for x in p))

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

    def test_debut_et_fin_non_analyses(self) -> None:
        # P2 : analyse de 0,2 à 30 cm sur une mesure de 40 cm, sans tronçon
        # « Écorce » : surface à 0,2 cm, écorce de l'arbre, forage compté
        # jusqu'à la fin de l'analyse seulement.
        ch = Chantier()
        lignes = [
            ligne("12P1", segs((0, 2, "E"), (2, 14, "S"), (14, 30, "D")), 0,
                  130, numero=1),
            ligne("12P2", segs((0.2, 10.2, "D"), (10.2, 30.2, "S")), 100,
                  130, numero=2),
            ligne("12P3", segs((0, 1, "E"), (1, 40, "S")), 200, 130,
                  numero=3),
        ]
        r = appliquer_import(ch, lignes, self._params(), UNITE_GRADE)
        self.assertEqual(r.nb_sondages, 3)
        b = ch.arbres[0].brins[0]
        self.assertEqual(b.epaisseur_ecorce_cm, 1.5)       # médiane 2 et 1
        self.assertNotIn(100, b.epaisseurs_ecorce_locales)  # pas mesurée
        s2 = next(s for s in b.sondages if s.grade == 100)
        self.assertEqual(s2.profil[0].debut_cm, 0.0)
        self.assertAlmostEqual(s2.profondeur_forage_cm, 30.0)
        deg = b.degradations_externes[0]
        self.assertTrue(deg.comprend_ecorce)
        self.assertAlmostEqual(deg.profondeur_cm, 10.0)
        self.assertAlmostEqual(deg.profondeur_bois_cm(b.ep_a_grade(100)),
                               10.0 - b.ep_a_grade(100))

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


def _ligne_objet(nom: str, objets: List[str], diam: Optional[float],
                 segments: Sequence[Segment]) -> LigneImport:
    m = mesure(nom, segments)
    m.champs_objet = tuple(objets)
    m.diametre_sur_ecorce_cm = diam
    return LigneImport.depuis(trier_lot([m])[0])


class PreRemplissageTests(unittest.TestCase):
    SEG = segs((0, 1, "E"), (1, 20, "S"), (20, 30, "D"))
    OBJ = ["5 cm", "345 grade", "Populus nigra", "Ville", "N°57"]

    def test_ligne_prerempie_depuis_le_fichier(self) -> None:
        li = _ligne_objet("57 P1", self.OBJ, 101.0, self.SEG)
        self.assertEqual((li.hauteur_cm, li.direction_saisie,
                          li.unite_propre, li.diametre_sur_ecorce_cm),
                         (5.0, 345.0, UNITE_GRADE, 101.0))
        self.assertEqual(proposer_direction(345.0, UNITE_GRADE)[1], 350)

    def test_direction_hors_des_16_preselectionnee(self) -> None:
        li = _ligne_objet("57 P1", self.OBJ, 101.0, self.SEG)
        # 345 gr n'est pas l'une des 16 : la plus proche (350) est retenue
        # d'office, l'arrondi est signalé et la mesure n'est pas bloquée.
        self.assertEqual(li.grade, 350)
        self.assertEqual(li.ecart_arrondi(None), 5.0)
        self.assertEqual(problemes_ligne(li, None), [])

    def test_pile_sur_une_direction_pas_d_arrondi(self) -> None:
        li = _ligne_objet("57 P1", ["5 cm", "350 grade", "", "", ""], 80.0,
                          self.SEG)
        self.assertEqual((li.grade, li.ecart_arrondi(None)), (350, 0.0))

    def test_preselection_suit_l_unite_du_lot(self) -> None:
        li = _ligne_objet("57 P1", ["5 cm", "10", "", "", ""], 80.0, self.SEG)
        self.assertIsNone(li.grade)
        li.preselectionner_direction(UNITE_GRADE)
        self.assertEqual((li.grade, li.ecart_arrondi(UNITE_GRADE)), (0, 10.0))
        li.preselectionner_direction(UNITE_DEGRE)   # 10° = 11,1 gr → 0 ou 25
        self.assertEqual(li.grade, 0)

    def test_unite_propre_dispense_du_choix_global(self) -> None:
        obj = ["5 cm", "350 grade", "", "", ""]
        li = _ligne_objet("57 P1", obj, 80.0, self.SEG)
        self.assertEqual(li.grade, 350)
        self.assertEqual(problemes_ligne(li, None), [])

    def test_direction_sans_unite_demande_l_unite(self) -> None:
        obj = ["5 cm", "250", "", "", ""]
        li = _ligne_objet("57 P1", obj, 80.0, self.SEG)
        self.assertIsNone(li.grade)
        self.assertTrue(any("Unité" in p for p in problemes_ligne(li, None)))
        # Unité choisie : la direction (pile sur une des 16) est retenue.
        li.preselectionner_direction(UNITE_GRADE)
        self.assertEqual(problemes_ligne(li, UNITE_GRADE), [])
        self.assertEqual(li.unite_effective(UNITE_DEGRE), UNITE_DEGRE)

    def test_parametres_arbre_mediane_et_essence(self) -> None:
        ls = [_ligne_objet(f"57 P{i}", self.OBJ, d, self.SEG)
              for i, d in enumerate((101.0, 82.0, 80.0), 1)]
        p = ParametresArbre.depuis_lignes(ls)
        self.assertEqual((p.diametre_sur_ecorce_cm, p.essence),
                         (82.0, "Populus nigra"))
        sans = [_ligne_objet("42 P1", ["", "", "", "", ""], None, self.SEG)]
        p = ParametresArbre.depuis_lignes(sans)
        self.assertEqual((p.diametre_sur_ecorce_cm, p.essence), (None, ""))


class DiametreMesureOutilTests(unittest.TestCase):
    TRAV = segs((0.05, 0.69, "E"), (0.69, 25.7, "S"), (25.7, 26.43, "E"))

    def test_la_mesure_de_l_outil_l_emporte_sur_le_diametre_saisi(
            self) -> None:
        li = _ligne_objet("52 P4", ["1 m", "250 grade", "", "", ""], 30.0,
                          self.TRAV)
        self.assertEqual(li.diametre_sur_ecorce_cm, 26.43)
        self.assertEqual(li.diametre_saisi_cm, 30.0)
        self.assertIn("26,4", li.note_diametre())
        self.assertIn("30", li.note_diametre())

    def test_petit_ecart_non_signale(self) -> None:
        li = _ligne_objet("52 P1", ["1 m", "250 grade", "", "", ""], 27.0,
                          self.TRAV)
        self.assertEqual(li.diametre_sur_ecorce_cm, 26.43)
        self.assertEqual(li.note_diametre(), "")

    def test_ecrit_comme_diametre_local(self) -> None:
        ch = Chantier()
        ch.arbres = []
        li = _ligne_objet("52 P4", ["1 m", "250 grade", "", "", ""], 30.0,
                          self.TRAV)
        appliquer_import(ch, [li], {"52": ParametresArbre(26.43)}, None)
        b = ch.arbres[0].brins[0]
        self.assertAlmostEqual(b.diametre_local_sur_ecorce(250), 26.43)

    def test_sans_traversee_diametre_saisi_conserve(self) -> None:
        li = _ligne_objet("52 P4", ["1 m", "250 grade", "", "", ""], 30.0,
                          segs((0, 1, "E"), (1, 20, "S")))
        self.assertEqual(li.diametre_sur_ecorce_cm, 30.0)
        self.assertEqual(li.note_diametre(), "")


class DiametreLocalTests(unittest.TestCase):
    SEG = segs((0, 1, "E"), (1, 20, "S"), (20, 30, "D"))

    def _lignes(self) -> List[LigneImport]:
        out = []
        for i, (g, d) in enumerate(((0, 101.0), (100, 82.0), (200, 80.0)), 1):
            li = _ligne_objet(f"57 P{i}", ["5 cm", f"{g} grade",
                                          "Populus nigra", "", "N°57"],
                              d, self.SEG)
            out.append(li)
        return out

    def test_chaque_sondage_fixe_le_diametre_local_de_sa_direction(
            self) -> None:
        ch = Chantier()
        ch.arbres = []
        ls = self._lignes()
        p = {"57": ParametresArbre.depuis_lignes(ls)}
        appliquer_import(ch, ls, p, None)
        a = ch.arbres[0]
        b = a.brins[0]
        self.assertEqual(a.essence, "Populus nigra")
        self.assertEqual(a.hauteur_sondage_cm, 5.0)
        # Ø sur écorce stocké en sous-écorce : sur − 2 × écorce locale (1 cm).
        self.assertEqual(b.diametres_locaux, {0: 99.0, 100: 80.0, 200: 78.0})
        self.assertEqual(b.diametre_local_sur_ecorce(0), 101.0)
        self.assertAlmostEqual(b.diametre_local_sur_ecorce(200), 80.0)
        # Ø général = médiane (82) ; la PRBS n'est jamais retouchée.
        self.assertAlmostEqual(b.diametre_sous_ecorce_cm, 80.0)
        self.assertTrue(b.a_rayon_variable)
        s = {x.grade: x for x in b.sondages}
        self.assertAlmostEqual(s[0].bois_sain_cm + s[0].bois_altere_cm, 49.5)
        self.assertAlmostEqual(s[200].bois_sain_cm + s[200].bois_altere_cm,
                               39.0)

    def test_diametres_opposes_ordre_sans_effet_sur_la_prbs(self) -> None:
        """Deux forages sur le même axe : chacun garde son Ø, et la PRBS
        convertie ne dépend pas de l'ordre des lignes."""
        res = []
        for ordre in (0, 1):
            ls = [_ligne_objet("57 P1", ["5 cm", "0 grade", "", "", ""],
                               90.0, self.SEG),
                  _ligne_objet("57 P2", ["5 cm", "200 grade", "", "", ""],
                               80.0, self.SEG)]
            if ordre:
                ls.reverse()
            ch = Chantier()
            ch.arbres = []
            appliquer_import(ch, ls, {"57": ParametresArbre(85.0)}, None)
            b = ch.arbres[0].brins[0]
            res.append(sorted((s.grade, round(s.bois_sain_cm, 4),
                               round(s.bois_altere_cm, 4))
                              for s in b.sondages))
            self.assertAlmostEqual(b.rayon_a_grade(0) * 2
                                   + 2 * b.ep_a_grade(0), 90.0)
            self.assertAlmostEqual(b.rayon_a_grade(200) * 2
                                   + 2 * b.ep_a_grade(200), 80.0)
        self.assertEqual(res[0], res[1])

    def test_sans_diametre_de_sondage_pas_de_diametre_local(self) -> None:
        ch = Chantier()
        ch.arbres = []
        li = _ligne_objet("42 P1", ["", "", "", "", ""], None, self.SEG)
        li.grade, li.hauteur_cm = 0, 130.0
        appliquer_import(ch, [li], {"42": ParametresArbre(80.0)}, UNITE_GRADE)
        self.assertEqual(ch.arbres[0].brins[0].diametres_locaux, {})

    def test_diametre_local_trop_petit_pour_l_ecorce_bloque(self) -> None:
        ls = self._lignes()
        ls[0].diametre_sur_ecorce_cm = 1.5     # écorce 1 cm de chaque côté
        bloq, _a = problemes_arbre("57", ls, ParametresArbre(82.0), None,
                                   Chantier())
        self.assertTrue(any("trop petit" in x for x in bloq))

    def test_essence_de_la_mission_conservee(self) -> None:
        ch = Chantier()
        a = Arbre(numero_arbre="57", essence="Tilleul")
        ch.arbres = [a]
        ls = self._lignes()
        p = {"57": ParametresArbre.depuis_lignes(ls)}
        _b, avert = problemes_arbre("57", ls, p["57"], None, ch)
        self.assertTrue(any("Tilleul" in x for x in avert))
        appliquer_import(ch, ls, p, None)
        self.assertEqual(a.essence, "Tilleul")
