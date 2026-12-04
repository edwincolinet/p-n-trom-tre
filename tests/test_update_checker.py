"""
Tests du filtrage de l'URL de mise à jour (`update_checker`).

`html_url` provient d'une réponse HTTP distante et finit dans
`webbrowser.open` : elle doit être vérifiée avant, sinon une réponse
détournée fait ouvrir une URL arbitraire.
"""

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from update_checker import (  # noqa: E402
    _RELEASES_URL,
    _parse_version,
    download_asset,
    find_update_asset,
    find_update_installer_path,
    url_de_release_sure,
    verify_sha256,
)


class _FakeResponse:
    """Faux objet renvoyé par `urlopen` — context manager autour de BytesIO."""

    def __init__(self, data: bytes):
        self._buf = io.BytesIO(data)

    def read(self, n=-1):
        return self._buf.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class UrlSureTests(unittest.TestCase):
    def test_url_du_depot_acceptee(self):
        u = _RELEASES_URL
        self.assertEqual(url_de_release_sure(u), u)

    def test_url_de_tag_acceptee(self):
        u = "https://github.com/edwincolinet/p-n-trom-tre/releases/tag/v4.0.0"
        self.assertEqual(url_de_release_sure(u), u)

    def test_autre_hote_rejete(self):
        for mauvais in (
            "https://evil.example/pwn",
            "https://github.com/attaquant/depot/releases",
            "https://github.com.evil.example/edwincolinet/p-n-trom-tre/",
            "http://github.com/edwincolinet/p-n-trom-tre/releases",  # pas HTTPS
        ):
            self.assertEqual(url_de_release_sure(mauvais), _RELEASES_URL,
                             mauvais)

    def test_schemas_non_http_rejetes(self):
        for mauvais in ("file:///etc/passwd", "javascript:alert(1)",
                        "data:text/html,<script>1</script>"):
            self.assertEqual(url_de_release_sure(mauvais), _RELEASES_URL,
                             mauvais)

    def test_types_inattendus_rejetes(self):
        for mauvais in (None, 42, {"url": "x"}, [], ""):
            self.assertEqual(url_de_release_sure(mauvais), _RELEASES_URL)


class VersionTests(unittest.TestCase):
    def test_parsing(self):
        self.assertEqual(_parse_version("v3.7.1"), (3, 7, 1))
        self.assertEqual(_parse_version("3.7.1"), (3, 7, 1))
        self.assertIsNone(_parse_version("pas-une-version"))


class DossierPartageTests(unittest.TestCase):
    def _dossier(self, *noms):
        import tempfile
        from pathlib import Path
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for n in noms:
            (Path(d.name) / n).write_bytes(b"")
        return d.name

    def test_plus_recent_trouve(self):
        from update_checker import check_for_update_folder
        d = self._dossier("Penetrometre-3.7.0-Setup.exe",
                          "Penetrometre-3.10.0-Setup.exe", "notes.txt")
        self.assertEqual(check_for_update_folder("3.7.0", d), ("v3.10.0", d))

    def test_a_jour_ou_vide(self):
        from update_checker import check_for_update_folder
        d = self._dossier("Penetrometre-3.7.0-Setup.exe")
        self.assertIsNone(check_for_update_folder("3.7.0", d))
        self.assertIsNone(check_for_update_folder("3.7.0", self._dossier()))

    def test_dossier_inaccessible_ou_non_configure(self):
        from update_checker import check_for_update_folder
        self.assertIsNone(check_for_update_folder("3.7.0", "/inexistant/xyz"))
        self.assertIsNone(check_for_update_folder("3.7.0", ""))


class FindUpdateAssetTests(unittest.TestCase):
    """Pas de réseau : `urllib.request.urlopen` est simulé."""

    def _release(self, tag, assets):
        return json.dumps({"tag_name": tag, "assets": assets}).encode()

    def test_asset_trouve_avec_sidecar(self):
        contenu_sha = hashlib.sha256(b"peu importe").hexdigest()
        reponses = [
            self._release("v4.0.0", [
                {"name": "Penetrometre-4.0.0-Setup.exe",
                 "browser_download_url": "https://github.com/x/y/releases/download/v4.0.0/Penetrometre-4.0.0-Setup.exe",
                 "size": 12345},
                {"name": "Penetrometre-4.0.0-Setup.exe.sha256",
                 "browser_download_url": "https://github.com/x/y/releases/download/v4.0.0/Penetrometre-4.0.0-Setup.exe.sha256"},
            ]),
            contenu_sha.encode(),
        ]

        def fake_urlopen(req, timeout=None):
            return _FakeResponse(reponses.pop(0))

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            asset = find_update_asset("3.7.0")

        self.assertIsNotNone(asset)
        assert asset is not None
        self.assertEqual(asset.tag, "v4.0.0")
        self.assertEqual(asset.name, "Penetrometre-4.0.0-Setup.exe")
        self.assertEqual(asset.size, 12345)
        self.assertEqual(asset.sha256, contenu_sha)

    def test_sans_sidecar_sha256_none(self):
        data = self._release("v4.0.0", [
            {"name": "Penetrometre-4.0.0-Setup.exe",
             "browser_download_url": "https://github.com/x/y/releases/download/v4.0.0/Penetrometre-4.0.0-Setup.exe",
             "size": 999},
        ])
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResponse(data)):
            asset = find_update_asset("3.7.0")
        self.assertIsNotNone(asset)
        assert asset is not None
        self.assertIsNone(asset.sha256)

    def test_deja_a_jour(self):
        data = self._release("v3.7.0", [])
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResponse(data)):
            self.assertIsNone(find_update_asset("3.7.0"))

    def test_aucun_asset_installeur(self):
        data = self._release("v4.0.0", [
            {"name": "notes.txt",
             "browser_download_url": "https://github.com/x/y/releases/download/v4.0.0/notes.txt"},
        ])
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResponse(data)):
            self.assertIsNone(find_update_asset("3.7.0"))

    def test_url_non_https_rejetee(self):
        data = self._release("v4.0.0", [
            {"name": "Penetrometre-4.0.0-Setup.exe",
             "browser_download_url": "http://evil.example/Penetrometre-4.0.0-Setup.exe"},
        ])
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResponse(data)):
            self.assertIsNone(find_update_asset("3.7.0"))

    def test_panne_reseau(self):
        with mock.patch("urllib.request.urlopen", side_effect=OSError("boom")):
            self.assertIsNone(find_update_asset("3.7.0"))


class DownloadAssetTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dest = Path(self._tmp.name) / "installeur.exe"

    def test_telechargement_complet(self):
        payload = b"x" * 500_000
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResponse(payload)):
            ok = download_asset("https://example/installeur.exe", self.dest,
                                on_chunk=lambda n: True, chunk_size=1024)
        self.assertTrue(ok)
        self.assertEqual(self.dest.read_bytes(), payload)
        # Pas de fichier `.part` résiduel.
        self.assertFalse((self.dest.with_name(self.dest.name + ".part")).exists())

    def test_annulation_supprime_le_partiel(self):
        payload = b"x" * 500_000
        with mock.patch("urllib.request.urlopen",
                        return_value=_FakeResponse(payload)):
            ok = download_asset("https://example/installeur.exe", self.dest,
                                on_chunk=lambda n: n < 10_000, chunk_size=1024)
        self.assertFalse(ok)
        self.assertFalse(self.dest.exists())
        self.assertFalse((self.dest.with_name(self.dest.name + ".part")).exists())


class VerifySha256Tests(unittest.TestCase):
    def test_empreinte_correcte(self):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"contenu de test")
            p = Path(f.name)
        self.addCleanup(p.unlink)
        attendu = hashlib.sha256(b"contenu de test").hexdigest()
        self.assertTrue(verify_sha256(p, attendu))
        self.assertTrue(verify_sha256(p, attendu.upper()))
        self.assertFalse(verify_sha256(p, "0" * 64))


class FindUpdateInstallerPathTests(unittest.TestCase):
    def _dossier(self, *noms):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for n in noms:
            (Path(d.name) / n).write_bytes(b"")
        return d.name

    def test_chemin_du_plus_recent(self):
        d = self._dossier("Penetrometre-3.7.0-Setup.exe",
                          "Penetrometre-3.10.0-Setup.exe")
        chemin = find_update_installer_path("3.7.0", d)
        self.assertIsNotNone(chemin)
        assert chemin is not None
        self.assertEqual(chemin.name, "Penetrometre-3.10.0-Setup.exe")

    def test_rien_de_plus_recent(self):
        d = self._dossier("Penetrometre-3.7.0-Setup.exe")
        self.assertIsNone(find_update_installer_path("3.7.0", d))


if __name__ == "__main__":
    unittest.main()
