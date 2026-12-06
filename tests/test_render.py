"""Golden-image tests pour le rendu PIL (`render_arbre_to_pil_image`).

Quatre scénarios canoniques couvrent le pipeline de rendu :

1. `nu`             — arbre brut sans écorce ni contrefort ni dégradation.
2. `avec_ecorce`    — épaisseur d'écorce + 2 sondages opposés.
3. `contreforts`    — 2 contreforts adjacents qui doivent fusionner en
                       une seule cloche (verrou anti-encoche en V).
4. `degradation_sur_contrefort` — dégradation externe qui traverse un
                       contrefort et doit y mordre.

Les fixtures sont commitées dans `tests/fixtures/`. Pour régénérer
après un changement de rendu **intentionnel** :

    python -m tests.test_render --update

La comparaison utilise la **différence moyenne par pixel** (canal),
avec un seuil `MAX_MEAN_DIFF` permissif pour les variations subpixel
du rendu de texte selon la police disponible. Une régression
géométrique réelle (ex. cavité mal positionnée) dépasse largement le
seuil.

Skip silencieux si Pillow n'est pas installé.
"""

from __future__ import annotations

import dataclasses
import sys
import unittest
from pathlib import Path

# Le `tests/__init__.py` ajoute la racine du projet à sys.path.
from tests._fixtures import SCENARIOS, build_arbre

try:
    from PIL import Image, ImageChops  # noqa: F401
    HAS_PIL = True
except ImportError:
    HAS_PIL = False


FIXTURES_DIR = Path(__file__).resolve().parent / "fixtures"

# Seuil de différence moyenne par pixel/canal (0..255). 2.0 absorbe les
# variations subpixel de hinting des polices. Une régression
# géométrique réelle (ex. anneau d'écorce qui glisse de quelques cm)
# produit des différences bien au-delà.
MAX_MEAN_DIFF = 2.0

# Dimensions petites pour rendre les diffs lisibles et les fixtures
# légères. La géométrie reste correcte à toute échelle (cf. tests purs).
RENDER_W = 400
RENDER_H = 400


def _render(scenario: str):
    from pil_render import render_arbre_to_pil_image
    arbre = build_arbre(scenario)
    # `show_title=False` : pas de texte de titre dépendant des polices
    # locales. Les lettres cardinales restent (elles font partie du
    # rendu canonique) mais leur diff subpixel est absorbé par
    # `MAX_MEAN_DIFF`.
    img = render_arbre_to_pil_image(arbre, width=RENDER_W, height=RENDER_H,
                                      show_sondages=True,
                                      show_title=False,
                                      show_legend=False)
    return img.convert("RGB")  # mode stable indépendamment du backend


def _mean_diff(a, b) -> float:
    """Différence moyenne par pixel/canal, entre 0 et 255."""
    if a.size != b.size:
        raise AssertionError(f"taille différente : {a.size} vs {b.size}")
    if a.mode != b.mode:
        a = a.convert("RGB")
        b = b.convert("RGB")
    diff = ImageChops.difference(a, b)
    # `tobytes()` plutôt que `getdata()` (déprécié Pillow 12, retiré 14) :
    # stable sur toute la plage supportée, et donne directement la suite
    # des octets par canal (1/pixel en « L », 3/pixel en « RGB »). La
    # moyenne par octet = la moyenne par pixel·canal recherchée.
    data = diff.tobytes()
    if not data:
        return 0.0
    return sum(data) / len(data)


@unittest.skipUnless(HAS_PIL, "Pillow absent")
class GoldenImageTests(unittest.TestCase):
    """Vérifie que le rendu PIL n'a pas dérivé visuellement par rapport
    aux fixtures committées. Une régression géométrique (cavité
    décalée, contrefort oublié, dégradation mal positionnée) produit
    une diff bien au-dessus du seuil. Une simple variation de hinting
    de police reste en dessous."""

    def _assert_matches_fixture(self, scenario: str) -> None:
        fixture = FIXTURES_DIR / f"{scenario}.png"
        if not fixture.exists():
            self.fail(
                f"fixture absente : {fixture}\n"
                "Régénère les fixtures avec :\n"
                "    python -m tests.test_render --update")
        actual = _render(scenario)
        expected = Image.open(fixture).convert("RGB")
        diff = _mean_diff(actual, expected)
        self.assertLessEqual(
            diff, MAX_MEAN_DIFF,
            f"régression visuelle ({scenario}) : "
            f"diff moyenne {diff:.2f}/255 > seuil {MAX_MEAN_DIFF}. "
            f"Si le changement est INTENTIONNEL, régénérer "
            f"`{fixture.name}` avec `python -m tests.test_render --update`.")

    def test_arbre_nu(self):
        self._assert_matches_fixture("nu")

    def test_arbre_avec_ecorce_et_sondages(self):
        self._assert_matches_fixture("avec_ecorce")

    def test_contreforts_fusionnes(self):
        self._assert_matches_fixture("contreforts")

    def test_degradation_traverse_contrefort(self):
        self._assert_matches_fixture("degradation_sur_contrefort")

    def test_cepee_multi_brins(self):
        self._assert_matches_fixture("cepee")

    def test_cepee_rotation(self):
        self._assert_matches_fixture("cepee_rotation")


@unittest.skipUnless(HAS_PIL, "Pillow absent")
class CepeeExportLayoutTests(unittest.TestCase):
    """L'export PNG d'une cépée doit remplir la zone basse (brins centrés
    verticalement + légende), au lieu de laisser ~40 % de blanc en bas
    (régression du cadrage top-aligné)."""

    def test_cepee_remplit_la_zone_basse(self):
        from pil_render import render_arbre_to_pil_image
        from tests._fixtures import build_arbre
        a = build_arbre("cepee")
        H = 2400
        img = render_arbre_to_pil_image(a, 2400, H, show_sondages=True,
                                        show_legend=True)
        px = img.load()
        bg = px[0, 0]
        last = max((y for y in range(H)
                    if any(px[x, y] != bg for x in range(0, img.size[0], 7))),
                   default=0)
        # Le contenu (jusqu'à la légende) descend bien au-delà des 3/4 de la
        # hauteur — avant le correctif il s'arrêtait vers 60 %.
        self.assertGreater(last, 0.75 * H)


@unittest.skipUnless(HAS_PIL, "Pillow absent")
class ComparaisonExportPagesTests(unittest.TestCase):
    """Export de la ré-inspection : PDF vectoriel (deux pages par brin) et
    PNG d'évolution (un fichier par brin)."""

    @staticmethod
    def _arbre(n_brins: int, sain: float):
        from model import Arbre, Sondage
        a = Arbre(numero_arbre="1", port_arbre="libre")
        a.brins[0].set_rayon(20.0)
        for g in (0, 100, 200, 300):
            a.brins[0].sondages.append(
                Sondage(grade=g, bois_sain_cm=sain,
                        bois_altere_cm=20.0 - sain))
        for _ in range(n_brins - 1):
            a.ajouter_brin()
        return a

    def _pdf(self, ref, cur, **kw):
        from fiche_evolution import construire_pdf_evolution
        from model import Chantier
        pdf = construire_pdf_evolution(
            ref, cur, 2.0, ref_label="01/06/2024", cur_label="01/06/2026",
            chantier=Chantier(), **kw)
        pdf.compress = False
        return pdf

    def test_deux_pages_pour_mono_caule(self):
        pdf = self._pdf(self._arbre(1, 8.0), self._arbre(1, 5.0))
        self.assertEqual(pdf.page_no(), 2)
        self.assertTrue(bytes(pdf.output()).startswith(b"%PDF"))

    def test_deux_pages_par_brin_pour_cepee(self):
        pdf = self._pdf(self._arbre(1, 8.0), self._arbre(3, 5.0))
        self.assertEqual(pdf.page_no(), 6)

    def test_cases_sondages_et_cernes_respectees(self):
        ref, cur = self._arbre(1, 8.0), self._arbre(1, 5.0)

        def taille(**kw):
            return len(self._pdf(ref, cur, **kw).output())

        complet = taille()
        self.assertNotEqual(taille(show_sondages=False), complet)
        self.assertNotEqual(taille(show_cernes=False), complet)

    def test_dessin_d_evolution_suit_les_cases_sondages_et_cernes(self):
        """Régression : depuis la refonte, le dessin d'évolution ignorait
        les cases « Afficher sondages » / « Afficher les cernes »."""
        from comparaison_render import render_evolution_section_brin
        ref, cur = self._arbre(1, 8.0), self._arbre(1, 5.0)

        def rendu(**kw):
            return render_evolution_section_brin(
                ref.brins[0], cur.brins[0], 400, port=cur.port_arbre,
                meche=cur.meche_cm, **kw).tobytes()

        nu = rendu()
        self.assertNotEqual(rendu(show_sondages=True), nu)
        self.assertNotEqual(rendu(show_cernes=True), nu)

    def test_diametre_local_plus_grand_reste_dans_le_cadre(self):
        """Régression : un Ø local supérieur au Ø général débordait du
        dessin et tronquait la lettre S des sections Référence/Actuel."""
        from comparaison_render import render_brin_section
        from palette import COLOR_BARK
        a = self._arbre(1, 5.0)
        b = a.brins[0]
        b.set_diametre_local(200, 2 * b.rayon_tronc_cm * 1.3)
        self.assertGreater(b.rayon_cadre_cm(), b.rayon_tronc_cm)
        img = render_brin_section(a, b, 500).convert("RGB")
        brun = tuple(int(COLOR_BARK[i:i + 2], 16) for i in (1, 3, 5))
        bas = img.crop((0, img.height - 40, img.width, img.height))
        self.assertNotIn(brun, {c for _n, c in bas.getcolors(1 << 16)})

    def test_brin_de_cepee_dessine_seul_et_centre(self):
        """Régression : un brin décentré dans sa cépée était cadré comme la
        cépée entière (lettres cardinales tronquées sur le PDF)."""
        from comparaison_render import render_brin_section
        a = self._arbre(2, 5.0)
        b = a.brins[1]
        self.assertNotEqual((b.pos_x_cm, b.pos_y_cm), (0.0, 0.0))
        centre = dataclasses.replace(b, pos_x_cm=0.0, pos_y_cm=0.0)
        self.assertEqual(render_brin_section(a, b, 300).tobytes(),
                         render_brin_section(a, centre, 300).tobytes())

    def test_pdf_evolution_page_des_dessins_en_paysage(self):
        pdf = self._pdf(self._arbre(1, 8.0), self._arbre(1, 5.0))
        w1, h1 = pdf.pages[1].dimensions()
        w2, h2 = pdf.pages[2].dimensions()
        self.assertGreater(w1, h1)      # page 1 : dessins, paysage
        self.assertLess(w2, h2)         # page 2 : chiffres, portrait

    def test_legende_d_evolution_dynamique(self):
        """Sans changement entre les dates : ni orange (progression) ni
        hachures (écart) dans la légende compacte."""
        from comparaison_render import _ORANGE, render_evolution_section_brin
        a = self._arbre(1, 5.0)
        img = render_evolution_section_brin(a.brins[0], a.brins[0], 400)
        self.assertNotIn(_ORANGE, {c for _n, c in img.getcolors(1 << 16)})
        img = render_evolution_section_brin(
            self._arbre(1, 8.0).brins[0], a.brins[0], 400)
        self.assertIn(_ORANGE, {c for _n, c in img.getcolors(1 << 16)})

    def test_pdf_evolution_ajoute_a_un_document_existant(self):
        """Export de toute la mission : les pages de chaque arbre s'ajoutent
        au même document."""
        from fiche_evolution import construire_pdf_evolution
        from model import Chantier
        pdf = self._pdf(self._arbre(1, 8.0), self._arbre(1, 5.0))
        meme = construire_pdf_evolution(
            self._arbre(1, 8.0), self._arbre(1, 5.0), 2.0,
            ref_label="01/06/2024", cur_label="01/06/2026",
            chantier=Chantier(), pdf=pdf)
        self.assertIs(meme, pdf)
        self.assertEqual(pdf.page_no(), 4)

    def test_evolution_jpeg_et_chemins_prevus(self):
        import os
        import tempfile

        from PIL import Image

        from comparaison_render import (
            chemins_evolution,
            labels_evolution,
            render_evolution_pngs,
            save_evolution_pngs,
        )
        ref, cur = self._arbre(1, 8.0), self._arbre(2, 5.0)
        pngs = render_evolution_pngs("M", ref, cur, 2.0, ref_label="2024",
                                     cur_label="2026")
        path = os.path.join(tempfile.mkdtemp(), "evo.jpg")
        written = save_evolution_pngs(pngs, path, "jpeg")
        # Les chemins se prévoient sans rien rendre (avertissement
        # d'écrasement avant un export de toute la mission).
        self.assertEqual(written, chemins_evolution(
            path, labels_evolution(ref, cur)))
        for p in written:
            with Image.open(p) as im:
                self.assertEqual(im.format, "JPEG")

    def test_evolution_png_une_pour_mono_caule(self):
        from comparaison_render import render_evolution_pngs
        pngs = render_evolution_pngs(
            "M", self._arbre(1, 8.0), self._arbre(1, 5.0), 2.0,
            ref_label="2024", cur_label="2026")
        self.assertEqual(len(pngs), 1)
        self.assertEqual(pngs[0][0], "")   # pas de suffixe brin

    def test_evolution_png_une_par_brin_pour_cepee(self):
        from comparaison_render import render_evolution_pngs
        pngs = render_evolution_pngs(
            "M", self._arbre(1, 8.0), self._arbre(3, 5.0), 2.0,
            ref_label="2024", cur_label="2026")
        self.assertEqual(len(pngs), 3)
        self.assertEqual([label for label, _img in pngs], ["a", "b", "c"])

    def test_evolution_png_meme_format_que_export_classique(self):
        # Format du PNG « rapport » : un seul dessin carré (titre + section
        # + légende).
        from comparaison_render import (
            _EVOLUTION_PNG_SIZE,
            render_evolution_pngs,
        )
        _label, img = render_evolution_pngs(
            "M", self._arbre(1, 8.0), self._arbre(1, 5.0), 2.0,
            ref_label="2024", cur_label="2026")[0]
        self.assertEqual(img.size, (_EVOLUTION_PNG_SIZE, _EVOLUTION_PNG_SIZE))

    def test_evolution_png_cepee_ecrit_un_fichier_par_brin(self):
        # Contrairement au PDF (empilé/multi-pages), une cépée en PNG doit
        # produire des FICHIERS séparés — directement réinsérables dans un
        # rapport, sans recadrage d'une image empilée.
        import glob
        import os
        import tempfile

        from comparaison_render import render_evolution_pngs, save_evolution_pngs
        pngs = render_evolution_pngs(
            "M", self._arbre(1, 8.0), self._arbre(3, 5.0), 2.0,
            ref_label="2024", cur_label="2026")
        path = os.path.join(tempfile.mkdtemp(), "comparaison.png")
        written = save_evolution_pngs(pngs, path)
        self.assertEqual(len(written), 3)
        self.assertEqual(sorted(written), sorted(glob.glob(
            os.path.join(os.path.dirname(path), "comparaison_brin_*.png"))))
        for p in written:
            self.assertTrue(os.path.isfile(p))

    def test_evolution_png_mono_caule_ecrit_le_chemin_choisi(self):
        import os
        import tempfile

        from comparaison_render import render_evolution_pngs, save_evolution_pngs
        pngs = render_evolution_pngs(
            "M", self._arbre(1, 8.0), self._arbre(1, 5.0), 2.0,
            ref_label="2024", cur_label="2026")
        path = os.path.join(tempfile.mkdtemp(), "comparaison.png")
        written = save_evolution_pngs(pngs, path)
        self.assertEqual(written, [path])


def _regenerate_fixtures() -> None:
    if not HAS_PIL:
        print("Pillow absent — impossible de générer les fixtures.",
              file=sys.stderr)
        sys.exit(1)
    FIXTURES_DIR.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        img = _render(scenario)
        out = FIXTURES_DIR / f"{scenario}.png"
        img.save(out, format="PNG", optimize=True)
        print(f"  écrit : {out}")
    print(f"{len(SCENARIOS)} fixture(s) générée(s).")


if __name__ == "__main__":
    if "--update" in sys.argv:
        _regenerate_fixtures()
    else:
        unittest.main()
