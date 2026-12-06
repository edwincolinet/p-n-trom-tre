"""Tests de la compatibilité ascendante des fichiers `.json`.

Le CLAUDE.md le dit explicitement : « l'app doit toujours pouvoir ouvrir
les anciens fichiers ». La migration silencieuse est dans
`persistence.chantier_from_dict`. Si un de ces tests casse, c'est
qu'on a perdu la compatibilité avec un format de mission déjà
enregistré sur le terrain.
"""

from __future__ import annotations

import os
import unittest
from datetime import datetime
from pathlib import Path

from diagnostic import repartition_classes
from model import (
    Arbre,
    Chantier,
    DegradationExterne,
    Sondage,
)
from persistence import (
    FORMAT_VERSION,
    chantier_from_dict,
    chantier_to_dict,
    list_backups,
    load_chantier,
    save_chantier,
    write_backup,
)


class FromDictTests(unittest.TestCase):

    def test_dict_minimal(self):
        c = chantier_from_dict({})
        self.assertEqual(c.nom, "")
        self.assertEqual(c.adresse, "")
        self.assertEqual(c.arbres, [])

    def test_arbre_sans_contreforts_commentaire_intact(self):
        # Pas de clé "contreforts" : le commentaire n'est pas touché.
        d = {"arbres": [{"numero_arbre": "A1", "rayon_tronc_cm": 18.0,
                         "commentaire": "Lierre"}]}
        c = chantier_from_dict(d)
        self.assertEqual(len(c.arbres), 1)
        self.assertEqual(c.arbres[0].commentaire, "Lierre")

    def test_contreforts_recopies_dans_le_commentaire(self):
        # Saisie des contreforts retirée (2026-12) : un fichier antérieur
        # ne perd rien, ses contreforts sont recopiés en texte à la suite
        # du commentaire de l'arbre (format v≤2, à plat).
        d = {"arbres": [{
            "numero_arbre": "A1", "rayon_tronc_cm": 18.0,
            "commentaire": "Lierre",
            "contreforts": [
                {"numero": 1, "grade_centre": 100, "largeur_grades": 75,
                 "longueur_cm": 12.0, "commentaire": "racine soulevée"},
                {"numero": 2, "grade_centre": 225, "largeur_grades": 50,
                 "longueur_cm": 7.5},
            ]}]}
        a = chantier_from_dict(d).arbres[0]
        self.assertEqual(
            a.commentaire,
            "Lierre — Contrefort : E (100 gr), saillie 12 cm, largeur 75 gr "
            "(racine soulevée) ; Contrefort : S-SO (225 gr), saillie 7,5 cm, "
            "largeur 50 gr")
        self.assertFalse(hasattr(a.brins[0], "contreforts"))

    def test_contreforts_de_cepee_portent_le_brin(self):
        # Format v3+ (brins) : chaque contrefort cite son brin.
        d = {"format_version": 4, "arbres": [{
            "numero_arbre": "C1",
            "brins": [
                {"label": "a", "rayon_tronc_cm": 15.0},
                {"label": "b", "rayon_tronc_cm": 12.0,
                 "contreforts": [{"grade_centre": 0, "largeur_grades": 50,
                                  "longueur_cm": 5.0}]},
            ]}]}
        a = chantier_from_dict(d).arbres[0]
        self.assertEqual(
            a.commentaire,
            "Contrefort (brin b) : N (0 gr), saillie 5 cm, largeur 50 gr")

    def test_contreforts_illisibles_ignores(self):
        d = {"arbres": [{"numero_arbre": "A1", "rayon_tronc_cm": 18.0,
                         "contreforts": [{"grade_centre": "?"}, "x"]}]}
        a = chantier_from_dict(d).arbres[0]
        self.assertEqual(a.commentaire, "")

    def test_migration_contreforts_ne_change_pas_le_diagnostic(self):
        # Les contreforts ne sont JAMAIS convertis en Ø local : le rayon
        # local, donc t/R et classe, restent ceux d'avant.
        base = {"numero_arbre": "1", "rayon_tronc_cm": 20.0,
                "sondages": [{"numero": i + 1, "grade": g,
                              "bois_sain_cm": 6.0, "bois_altere_cm": 14.0}
                             for i, g in enumerate((0, 100, 200, 300))]}
        avec = dict(base, contreforts=[{"grade_centre": 100,
                                         "largeur_grades": 75,
                                         "longueur_cm": 12.0}])
        a1 = chantier_from_dict({"arbres": [base]}).arbres[0]
        a2 = chantier_from_dict({"arbres": [avec]}).arbres[0]
        self.assertEqual(a2.diametres_locaux, {})
        self.assertEqual(repartition_classes(a1), repartition_classes(a2))

    def test_contreforts_migres_une_seule_fois(self):
        # Après un enregistrement, la clé a disparu : relire ne duplique pas.
        d = {"arbres": [{"numero_arbre": "A1", "rayon_tronc_cm": 18.0,
                         "contreforts": [{"grade_centre": 100,
                                          "largeur_grades": 50,
                                          "longueur_cm": 8.0}]}]}
        c = chantier_from_dict(d)
        d2 = chantier_to_dict(c)
        self.assertNotIn("contreforts", d2["arbres"][0]["brins"][0])
        c2 = chantier_from_dict(d2)
        self.assertEqual(c2.arbres[0].commentaire, c.arbres[0].commentaire)

    def test_arbre_sans_degradations_externes(self):
        d = {"arbres": [{"numero_arbre": "B2", "rayon_tronc_cm": 18.0}]}
        c = chantier_from_dict(d)
        self.assertEqual(c.arbres[0].degradations_externes, [])

    def test_port_legacy_libre_semi_libre_traumatique(self):
        # Ancien libellé v3.1 : groupé "Libre, semi-libre ou traumatique"
        # → migré silencieusement vers "libre".
        d = {"arbres": [{
            "numero_arbre": "1",
            "port_arbre": "Libre, semi-libre ou traumatique",
        }]}
        c = chantier_from_dict(d)
        self.assertEqual(c.arbres[0].port_arbre, "libre")

    def test_port_legacy_architecture_traumatique(self):
        d = {"arbres": [{
            "numero_arbre": "1",
            "port_arbre": "Architecturé ou traumatique",
        }]}
        c = chantier_from_dict(d)
        self.assertEqual(c.arbres[0].port_arbre, "architecturé")

    def test_port_recent_preserve(self):
        for port in ("libre", "semi-libre", "délaissé",
                     "architecturé", "traumatique"):
            with self.subTest(port=port):
                d = {"arbres": [{"numero_arbre": "1", "port_arbre": port}]}
                c = chantier_from_dict(d)
                self.assertEqual(c.arbres[0].port_arbre, port)

    def test_port_normalise_casse_et_espaces(self):
        # Variations de casse ou espaces : le port est normalisé à la
        # forme canonique attendue par classer_prbs.
        for raw, expected in (("LIBRE", "libre"),
                              ("  Architecturé  ", "architecturé"),
                              ("Semi-Libre", "semi-libre")):
            with self.subTest(raw=raw):
                d = {"arbres": [{"numero_arbre": "1", "port_arbre": raw}]}
                c = chantier_from_dict(d)
                self.assertEqual(c.arbres[0].port_arbre, expected)

    def test_port_inconnu_fallback_libre(self):
        # Faute de frappe ou libellé jamais supporté : on retombe sur
        # "libre" (défaut le moins permissif) plutôt que de laisser une
        # valeur qui ferait silencieusement basculer classer_prbs sur le
        # groupe libre par défaut, sans signal. Un WARNING est émis sur
        # le logger applicatif pour que l'opérateur puisse en prendre
        # connaissance.
        d = {"arbres": [{"numero_arbre": "1", "port_arbre": "libbre"}]}
        with self.assertLogs("penetrometre", level="WARNING") as cm:
            c = chantier_from_dict(d)
        self.assertEqual(c.arbres[0].port_arbre, "libre")
        self.assertTrue(any("libbre" in m for m in cm.output))

    def test_port_vide_fallback_libre(self):
        d = {"arbres": [{"numero_arbre": "1", "port_arbre": ""}]}
        with self.assertLogs("penetrometre", level="WARNING"):
            c = chantier_from_dict(d)
        self.assertEqual(c.arbres[0].port_arbre, "libre")

    def test_json_sans_format_version_est_lisible(self):
        # Anciens fichiers pré-versionnés : pas de clé format_version.
        # `from_dict` doit les charger sans broncher.
        d = {"nom": "Ancien", "arbres": [
            {"numero_arbre": "1", "rayon_tronc_cm": 20.0}]}
        self.assertNotIn("format_version", d)
        c = chantier_from_dict(d)
        self.assertEqual(c.nom, "Ancien")
        self.assertEqual(len(c.arbres), 1)


class FormatVersionTests(unittest.TestCase):
    """Le JSON écrit par to_dict porte un champ format_version."""

    def test_to_dict_inclut_format_version(self):
        c = Chantier(nom="X")
        d = chantier_to_dict(c)
        self.assertEqual(d.get("format_version"), FORMAT_VERSION)

    def test_format_futur_log_warning(self):
        # Fichier produit par une version plus récente que la nôtre :
        # le chargement reste possible (clés inconnues filtrées) mais
        # un warning est émis pour signaler que des champs récents ont
        # potentiellement été ignorés.
        d = {"format_version": FORMAT_VERSION + 5, "nom": "futur",
             "arbres": []}
        with self.assertLogs("penetrometre", level="WARNING") as cm:
            c = chantier_from_dict(d)
        self.assertEqual(c.nom, "futur")
        self.assertTrue(any("format" in m.lower() for m in cm.output))

    def test_format_version_egale_pas_de_warning(self):
        d = {"format_version": FORMAT_VERSION, "nom": "present",
             "arbres": []}
        # Pas de warning attendu — un with assertLogs lèverait
        # AssertionError si rien n'est loggé, donc on bascule sur
        # assertNoLogs (Python 3.10+) ou inspection manuelle.
        import logging
        logger = logging.getLogger("penetrometre")
        with self.assertLogs(logger, level="WARNING") as cm:
            # On émet un warning factice pour que le context manager
            # ne lève pas, puis on vérifie qu'aucun de nos messages
            # n'est dans le buffer.
            c = chantier_from_dict(d)
            logger.warning("sentinel")
        self.assertEqual(c.nom, "present")
        self.assertFalse(any("Fichier au format" in m for m in cm.output))


class RoundTripTests(unittest.TestCase):
    """Sérialisation → désérialisation : le contenu doit être préservé."""

    def test_chantier_complet_roundtrip(self):
        c = Chantier(nom="Mission test", adresse="42 rue des chênes",
                     operateur="EC", date_releve="01/05/2026")
        a = Arbre(numero_arbre="1", essence="Platane",
                   rayon_tronc_cm=22.5, port_arbre="semi-libre",
                   meche_cm=40.0, epaisseur_ecorce_cm=1.5)
        a.sondages.append(Sondage(numero=1, grade=0,
                                    bois_sain_cm=18.0, bois_altere_cm=4.5,
                                    compartimentation="active"))
        a.degradations_externes.append(
            DegradationExterne(numero=1, grade_debut=50, grade_fin=100,
                                profondeur_cm=2.0,
                                comprend_ecorce=False,
                                commentaire="cicatrice"))
        c.arbres.append(a)

        d = chantier_to_dict(c)
        c2 = chantier_from_dict(d)

        self.assertEqual(c2.nom, c.nom)
        self.assertEqual(c2.adresse, c.adresse)
        self.assertEqual(c2.operateur, c.operateur)
        self.assertEqual(c2.date_releve, c.date_releve)
        self.assertEqual(len(c2.arbres), 1)

        a2 = c2.arbres[0]
        self.assertEqual(a2.numero_arbre, "1")
        self.assertEqual(a2.essence, "Platane")
        self.assertAlmostEqual(a2.rayon_tronc_cm, 22.5)
        self.assertEqual(a2.port_arbre, "semi-libre")
        self.assertAlmostEqual(a2.epaisseur_ecorce_cm, 1.5)

        self.assertEqual(len(a2.sondages), 1)
        self.assertEqual(a2.sondages[0].grade, 0)
        self.assertAlmostEqual(a2.sondages[0].bois_sain_cm, 18.0)
        self.assertEqual(a2.sondages[0].compartimentation, "active")

        self.assertEqual(len(a2.degradations_externes), 1)
        self.assertEqual(a2.degradations_externes[0].grade_debut, 50)
        self.assertAlmostEqual(
            a2.degradations_externes[0].profondeur_cm, 2.0)
        self.assertFalse(
            a2.degradations_externes[0].comprend_ecorce)

    def test_arbres_multiples_preserves(self):
        c = Chantier(nom="Multi")
        c.arbres.append(Arbre(numero_arbre="A", rayon_tronc_cm=15.0))
        c.arbres.append(Arbre(numero_arbre="B", rayon_tronc_cm=22.0))
        c.arbres.append(Arbre(numero_arbre="C", rayon_tronc_cm=30.0))
        c2 = chantier_from_dict(chantier_to_dict(c))
        self.assertEqual([a.numero_arbre for a in c2.arbres],
                         ["A", "B", "C"])
        self.assertAlmostEqual(c2.arbres[1].rayon_tronc_cm, 22.0)

    def test_from_dict_ne_mute_pas_l_entree(self):
        # Verrou de non-effet-de-bord : un dict passé à from_dict doit
        # rester intact pour que le caller puisse le réutiliser
        # (sérialisation, log, comparaison, etc.). Régression possible
        # si quelqu'un remet un `a.pop(...)` dans la boucle des arbres.
        import copy
        d = {
            "nom": "Test",
            "arbres": [{
                "numero_arbre": "1",
                "rayon_tronc_cm": 18.0,
                "port_arbre": "Libre, semi-libre ou traumatique",  # legacy
                "sondages": [{"numero": 1, "grade": 0,
                              "bois_sain_cm": 5.0, "bois_altere_cm": 3.0}],
                "degradations_externes": [{"numero": 1, "grade_debut": 0,
                                            "grade_fin": 50,
                                            "profondeur_cm": 1.0}],
                "contreforts": [{"numero": 1, "grade_centre": 100,
                                  "largeur_grades": 50,
                                  "longueur_cm": 8.0}],
            }],
        }
        snapshot = copy.deepcopy(d)
        chantier_from_dict(d)
        self.assertEqual(d, snapshot)

    def test_champs_inconnus_ignores(self):
        # Compatibilité descendante : un JSON futur peut contenir des
        # champs qu'une ancienne version de l'app ne connaît pas
        # encore. from_dict doit les ignorer silencieusement plutôt que
        # planter avec TypeError sur "unexpected keyword argument".
        d = {
            "nom": "Future",
            "_version_future": "v9.9",          # clé inconnue niveau Chantier
            "arbres": [{
                "numero_arbre": "1",
                "rayon_tronc_cm": 18.0,
                "futur_metier_inconnu": 42,    # clé inconnue niveau Arbre
                "sondages": [{
                    "numero": 1, "grade": 0,
                    "bois_sain_cm": 10.0, "bois_altere_cm": 8.0,
                    "nouveau_champ": "X",      # clé inconnue niveau Sondage
                }],
                "degradations_externes": [{
                    "numero": 1, "grade_debut": 50, "grade_fin": 100,
                    "profondeur_cm": 2.0,
                    "tag_v9": True,            # clé inconnue niveau Dégradation
                }],
                "contreforts": [{
                    "numero": 1, "grade_centre": 0,
                    "largeur_grades": 50, "longueur_cm": 10.0,
                    "stade_v9": "active",      # clé inconnue niveau Contrefort
                }],
            }],
        }
        c = chantier_from_dict(d)  # ne doit PAS lever
        self.assertEqual(c.nom, "Future")
        self.assertEqual(len(c.arbres), 1)
        a = c.arbres[0]
        self.assertEqual(a.numero_arbre, "1")
        self.assertAlmostEqual(a.rayon_tronc_cm, 18.0)
        self.assertEqual(len(a.sondages), 1)
        self.assertEqual(len(a.degradations_externes), 1)
        self.assertIn("Contrefort", a.commentaire)
        # Fichier antérieur (sans le champ) → défaut True : la déduction de
        # l'écorce s'applique rétroactivement (correction appliquée à tous).
        self.assertTrue(a.degradations_externes[0].comprend_ecorce)


class AtomicSaveTests(unittest.TestCase):
    """Vérifie que save_chantier est atomique (write-tmp-then-rename)."""

    def test_save_ne_corrompt_pas_le_fichier_existant(self):
        """Un fichier existant reste intact si save_chantier échoue."""
        import json
        import tempfile
        from unittest.mock import patch
        original = Chantier(nom="Original")
        original.arbres.append(Arbre(numero_arbre="1", rayon_tronc_cm=20.0))
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False,
                                         mode="w") as f:
            json.dump(chantier_to_dict(original), f, ensure_ascii=False)
            path = f.name
        try:
            bad = Chantier(nom="Bad")
            bad.arbres.append(Arbre(numero_arbre="2"))
            with patch("json.dump", side_effect=IOError("disk full")):
                with self.assertRaises(IOError):
                    save_chantier(bad, path)
            reloaded = load_chantier(path)
            self.assertEqual(reloaded.nom, "Original")
        finally:
            import os
            os.unlink(path)

    def test_save_roundtrip(self):
        """Écriture atomique produit un fichier lisible."""
        import tempfile
        ch = Chantier(nom="Roundtrip", adresse="123 rue")
        ch.arbres.append(Arbre(numero_arbre="1", rayon_tronc_cm=15.0))
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            save_chantier(ch, path)
            reloaded = load_chantier(path)
            self.assertEqual(reloaded.nom, "Roundtrip")
            self.assertEqual(reloaded.adresse, "123 rue")
            self.assertEqual(len(reloaded.arbres), 1)
        finally:
            import os
            os.unlink(path)

    def test_save_pas_de_fichier_tmp_residuel(self):
        """Après un save réussi, aucun .tmp ne traîne dans le dossier."""
        import glob
        import tempfile
        d = tempfile.mkdtemp()
        path = os.path.join(d, "mission.json")
        ch = Chantier(nom="Clean")
        ch.arbres.append(Arbre(numero_arbre="1"))
        try:
            save_chantier(ch, path)
            tmps = glob.glob(os.path.join(d, "*.tmp"))
            self.assertEqual(tmps, [])
        finally:
            os.unlink(path)
            os.rmdir(d)


class PreconisationRoundTripTests(unittest.TestCase):
    """Les champs de préconisation (genet) survivent au save/load, et un
    fichier ancien sans ces clés retombe sur les défauts vides."""

    def test_round_trip(self):
        a = Arbre(numero_arbre="1", urgence="< 1 an",
                  echeance="14/06/2027", preconisation="Élagage côté voirie")
        c = chantier_from_dict(chantier_to_dict(Chantier(arbres=[a])))
        a2 = c.arbres[0]
        self.assertEqual(a2.urgence, "< 1 an")
        self.assertEqual(a2.echeance, "14/06/2027")
        self.assertEqual(a2.preconisation, "Élagage côté voirie")

    def test_migration_urgence_legacy(self):
        """Les anciens libellés d'urgence sont migrés au chargement."""
        legacy_map = {
            "Court terme (< 1 an)":  "< 1 an",
            "Moyen terme (1-3 ans)": "< 2 ans",
            # Ancêtre nu (sans le délai entre parenthèses) — présent dans les
            # fichiers du terrain les plus anciens (dont la mission de démo).
            "Court terme":           "< 1 an",
            "Moyen terme":           "< 2 ans",
            "Surveillance":          "",
            "Sans objet":            "",
        }
        for old, new in legacy_map.items():
            d = {"arbres": [{"numero_arbre": "1", "urgence": old}]}
            a = chantier_from_dict(d).arbres[0]
            self.assertEqual(a.urgence, new, f"Migration de {old!r}")

    def test_fichier_ancien_defauts_vides(self):
        d = {"arbres": [{"numero_arbre": "9", "rayon_tronc_cm": 18.0}]}
        a = chantier_from_dict(d).arbres[0]
        self.assertEqual((a.urgence, a.echeance, a.preconisation),
                         ("", "", ""))


class BackupTests(unittest.TestCase):
    """Sauvegardes glissantes (`write_backup`/`list_backups`) — pures, sur
    tempdir."""

    def setUp(self):
        from tempfile import TemporaryDirectory
        self._tmp = TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.bdir = self.root / "backups"
        self.src = self.root / "mission.json"
        self.src.write_text('{"k": 1}', encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def _stamp(self, i):
        # Horodatages distincts et croissants pour un ordre déterministe.
        return datetime(2026, 6, 14, 10, 0, i)

    def test_copie_horodatee_creee(self):
        dest = write_backup(self.src, self.bdir, when=self._stamp(0))
        self.assertIsNotNone(dest)
        self.assertTrue(dest.exists())
        self.assertEqual(dest.read_text(encoding="utf-8"), '{"k": 1}')
        self.assertEqual(len(list_backups(self.bdir, "mission", ".json")), 1)

    def test_rotation_garde_les_n_plus_recents(self):
        for i in range(5):
            write_backup(self.src, self.bdir, keep=3, when=self._stamp(i))
        noms = [p.name for p in list_backups(self.bdir, "mission", ".json")]
        self.assertEqual(len(noms), 3)
        # Les 3 plus récents (secondes 4,3,2), du plus récent au plus ancien.
        self.assertEqual(noms[0], "mission_20260614-100004.json")
        self.assertEqual(noms[-1], "mission_20260614-100002.json")

    def test_missions_distinctes_ne_se_purgent_pas(self):
        autre = self.root / "autre.json"
        autre.write_text("{}", encoding="utf-8")
        write_backup(self.src, self.bdir, keep=1, when=self._stamp(0))
        write_backup(autre, self.bdir, keep=1, when=self._stamp(1))
        self.assertEqual(len(list_backups(self.bdir, "mission", ".json")), 1)
        self.assertEqual(len(list_backups(self.bdir, "autre", ".json")), 1)

    def test_source_absente_renvoie_none(self):
        dest = write_backup(self.root / "rien.json", self.bdir)
        self.assertIsNone(dest)


if __name__ == "__main__":
    unittest.main()
