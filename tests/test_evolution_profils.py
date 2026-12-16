"""Comparaison de deux campagnes quand les sondages portent des profils
importés (.rgp) : dessin d'évolution sur la reconstitution, et forages
arrêtés dans le bois sain traités comme une borne basse (non concluants)."""

from __future__ import annotations

import unittest

from comparaison_render import _evo_couches, metric_rows
from diagnostic_comparaison import (
    bois_sain_aff,
    comparaison_detaillee,
    verdict_lignes,
)
from evolution import Conclusion, comparer_directions, conclure
from model import (
    NATURE_CAVITE,
    NATURE_DEGRADE,
    NATURE_ECORCE,
    NATURE_SAIN,
    Arbre,
    SegmentProfil,
    Sondage,
)

R = 40.0
EP = 2.0


def _profile(numero: int, grade: int, sain_fin: float, fond: float,
             nature: str = NATURE_DEGRADE) -> Sondage:
    """Forage importé : écorce, bois sain jusqu'à `sain_fin`, puis `nature`
    jusqu'au fond (`fond`, cm depuis l'écorce). `sain_fin == fond` = forage
    arrêté dans le bois sain."""
    segs = [SegmentProfil(0, EP, NATURE_ECORCE),
            SegmentProfil(EP, sain_fin, NATURE_SAIN)]
    if fond > sain_fin:
        segs.append(SegmentProfil(sain_fin, fond, nature))
    prbs = R if fond <= sain_fin else sain_fin - EP
    return Sondage(numero=numero, grade=grade, bois_sain_cm=prbs,
                   bois_altere_cm=R - prbs, profil=segs,
                   profondeur_forage_cm=fond)


def _arbre(*sondages: Sondage) -> Arbre:
    a = Arbre(numero_arbre="219", port_arbre="libre",
              hauteur_sondage_cm=100.0)
    b = a.brins[0]
    b.rayon_tronc_cm = R
    b.epaisseur_ecorce_cm = EP
    b.sondages = list(sondages)
    return a


def _cas_219(sain_nord: float = 24.0) -> Arbre:
    return _arbre(
        _profile(1, 0, sain_nord, 36.0, NATURE_CAVITE),
        _profile(2, 100, 16.0, 30.0),
        _profile(3, 300, 26.0, 32.0))


def _couches(ref: Arbre, cur: Arbre) -> "set[str]":
    from PIL import Image, ImageDraw

    from pil_render import _pil_load_fonts
    img = Image.new("RGB", (460, 460), "white")
    f_base = _pil_load_fonts()
    return _evo_couches(img, ImageDraw.Draw(img, "RGBA"),
                        lambda sz, v="sans": f_base(sz, v),
                        ref.brins[0], cur.brins[0], 230.0, 230.0,
                        180.0 / (R + EP), 1.0, port="libre", meche=0.0,
                        show_sondages=False)


class DessinEvolutionProfilsTests(unittest.TestCase):
    def test_donnees_identiques_aucune_progression(self) -> None:
        presents = _couches(_cas_219(), _cas_219())
        # Même reconstitution que les colonnes Référence / Actuel…
        self.assertIn("degrade", presents)
        self.assertIn("cavite", presents)
        self.assertIn("non_mesure", presents)
        # … et rien qui ressemble à une évolution.
        self.assertNotIn("progression", presents)
        self.assertNotIn("ecart", presents)

    def test_front_qui_avance_est_en_orange(self) -> None:
        presents = _couches(_cas_219(), _cas_219(sain_nord=18.0))
        self.assertIn("progression", presents)

    def test_non_mesure_jamais_en_progression(self) -> None:
        # Référence arrêtée dans le sain au Nord ; le courant y trouve du
        # dégradé, mais AU-DELÀ du fond du forage de référence : rien n'est
        # prouvé, aucune progression dessinée.
        ref = _arbre(_profile(1, 0, 14.0, 14.0),
                     _profile(2, 100, 16.0, 30.0),
                     _profile(3, 300, 26.0, 32.0))
        cur = _arbre(_profile(1, 0, 20.0, 30.0),
                     _profile(2, 100, 16.0, 30.0),
                     _profile(3, 300, 26.0, 32.0))
        self.assertNotIn("progression", _couches(ref, cur))


class NonConcluantTests(unittest.TestCase):
    def _nord(self, ref: Arbre, cur: Arbre):
        return next(d for d in comparer_directions(ref.brins[0], cur.brins[0])
                    if d.grade == 0)

    def test_arrete_dans_le_sain_aux_deux_dates(self) -> None:
        ref = _arbre(_profile(1, 0, 22.0, 22.0))
        cur = _arbre(_profile(1, 0, 22.0, 22.0))
        d = self._nord(ref, cur)
        self.assertTrue(d.non_concluante)
        self.assertFalse(d.evaluee)
        self.assertAlmostEqual(d.borne_ref, 20.0)
        self.assertEqual(bois_sain_aff(d.prbs_ref, d.borne_ref), "≥ 20.0")
        # Plus de « pas de progression constatée » affirmé à tort.
        directions = comparer_directions(ref.brins[0], cur.brins[0])
        self.assertEqual(conclure(directions), Conclusion.NON_EVALUABLE)
        titre, detail = verdict_lignes(comparaison_detaillee(ref, cur, 2.0))
        self.assertIn("forages arrêtés dans le bois sain", titre)
        self.assertIn("N", detail)

    def test_reference_courte_progression_prouvee(self) -> None:
        # Réf. : sain sur 20 cm foré (front à ≤ 20 cm du centre).
        # Courant : altéré à partir de 12 cm sous le bois (front à 28 cm).
        ref = _arbre(_profile(1, 0, 22.0, 22.0))
        cur = _arbre(_profile(1, 0, 14.0, 30.0))
        d = self._nord(ref, cur)
        self.assertFalse(d.non_concluante)
        self.assertAlmostEqual(d.progression, 8.0)

    def test_reference_courte_alteration_au_dela(self) -> None:
        # Courant altéré à partir de 25 cm sous le bois : zone jamais forée
        # à la référence → non concluant.
        ref = _arbre(_profile(1, 0, 22.0, 22.0))
        cur = _arbre(_profile(1, 0, 27.0, 34.0))
        d = self._nord(ref, cur)
        self.assertTrue(d.non_concluante)
        self.assertEqual(d.progression, 0.0)

    def test_sain_jusquau_centre_aujourdhui_reste_stable(self) -> None:
        ref = _arbre(_profile(1, 0, 22.0, 22.0))
        cur = _arbre(Sondage(numero=1, grade=0, bois_sain_cm=R))
        d = self._nord(ref, cur)
        self.assertFalse(d.non_concluante)
        self.assertEqual(conclure([d]), Conclusion.STABLE)

    def test_ligne_du_tableau_chiffre(self) -> None:
        ref = _arbre(_profile(1, 0, 22.0, 22.0))
        detail = comparaison_detaillee(ref, ref, 2.0)
        libelles = [r[0] for r in metric_rows(detail)]
        self.assertTrue(any(lib.startswith("dont non concluantes")
                            for lib in libelles))


if __name__ == "__main__":
    unittest.main()
