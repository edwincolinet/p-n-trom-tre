"""
Vérification des mises à jour via l'API GitHub Releases.

Module pur (stdlib uniquement, sans Tkinter ni PIL). Conçu pour être
appelé dans un thread daemon depuis `App._check_for_update_async` afin
de ne pas bloquer l'UI au démarrage. `find_update_asset`/`download_asset`/
`verify_sha256` sont en revanche appelés **synchroniquement sur la boucle
Tk** (jamais dans un thread) par `ReglagesMixin.action_install_update` —
cf. le découpage coopératif documenté dans `dialogs.ProgressDialog`.

Protocole :
  - Interroge https://api.github.com/repos/<owner>/<repo>/releases/latest
  - Compare la balise de la dernière release à `current_version`.
  - Renvoie `(tag, download_url)` si une version plus récente est
    disponible, `None` sinon.
  - Tout échec réseau ou de parsing → renvoie silencieusement `None`
    (pas d'exception propagée ; l'erreur est loggée).

Prérequis côté GitHub :
  - Le dépôt doit être **public** (ou la release accessible en anonyme)
    pour que l'API réponde sans authentification.

Mise à jour auto (Windows) :
  - `find_update_asset` cherche l'installeur `Penetrometre-X.Y.Z-Setup.exe`
    dans les assets de la release, plus son éventuel sidecar
    `<nom>.sha256` (publié par le workflow de build, cf. `build.yml`).
  - `download_asset` télécharge l'installeur par blocs ; `verify_sha256`
    vérifie l'empreinte avant exécution. Si le sidecar est absent,
    `UpdateAsset.sha256` vaut `None` — c'est à l'appelant de décider
    (avertir l'utilisateur plutôt que de lancer un exécutable non vérifié).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional, Tuple

log = logging.getLogger("penetrometre")

_GITHUB_OWNER = "edwincolinet"
_GITHUB_REPO  = "p-n-trom-tre"
_API_URL      = (f"https://api.github.com/repos/"
                 f"{_GITHUB_OWNER}/{_GITHUB_REPO}/releases/latest")
_RELEASES_URL = (f"https://github.com/"
                 f"{_GITHUB_OWNER}/{_GITHUB_REPO}/releases/latest")
# Toute URL ouverte dans le navigateur doit commencer par ce préfixe
# (schéma + hôte + dépôt figés) — cf. `url_de_release_sure`.
_PREFIXE_SUR = f"https://github.com/{_GITHUB_OWNER}/{_GITHUB_REPO}/"


def url_de_release_sure(url: object) -> str:
    """Filtre l'URL renvoyée par l'API avant de l'ouvrir dans un navigateur.

    `html_url` vient d'une réponse HTTP distante : on ne l'ouvre qu'après
    avoir vérifié qu'elle pointe bien vers le dépôt de releases, en HTTPS.
    Sans ce filtre, une réponse détournée (proxy d'entreprise mal
    configuré, DNS empoisonné, compromission côté service) suffirait à
    faire ouvrir une URL arbitraire — y compris un schéma non-HTTP que
    le navigateur ou le bureau interprète.

    Renvoie l'URL si elle est acceptable, sinon la page de releases
    officielle (repli sûr, jamais une chaîne vide).
    """
    if isinstance(url, str) and url.startswith(_PREFIXE_SUR):
        return url
    if url:
        log.warning("URL de release inattendue, ignorée : %r", url)
    return _RELEASES_URL


def _parse_version(tag: str) -> Optional[Tuple[int, ...]]:
    """'v3.7.1' ou '3.7.1' → (3, 7, 1). Renvoie None si non analysable."""
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)(?:[.\-].+)?", tag.strip())
    if not m:
        return None
    return tuple(int(x) for x in m.groups())


def check_for_update(
        current_version: str,
        timeout: float = 3.0,
) -> Optional[Tuple[str, str]]:
    """Interroge GitHub Releases et compare avec `current_version`.

    Retourne `(tag_name, release_url)` si une version plus récente est
    disponible, `None` sinon (aucune release, version identique, ou
    toute erreur réseau / parsing).

    `timeout` : délai maximal en secondes (résolution + lecture)."""
    current = _parse_version(current_version)
    if current is None:
        return None

    try:
        req = urllib.request.Request(
            _API_URL,
            headers={"Accept": "application/vnd.github+json",
                     "User-Agent": f"Penetrometre/{current_version}"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(65536).decode())
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Dépôt privé ou aucune release publiée — silencieux.
            log.debug("update_checker: aucune release trouvée (%s)", e.code)
        else:
            log.debug("update_checker: HTTP %s", e.code)
        return None
    except OSError:
        # Pas de réseau, timeout, DNS — silencieux.
        log.debug("update_checker: pas de réseau ou timeout")
        return None
    except Exception:
        log.exception("update_checker: erreur inattendue")
        return None

    tag = data.get("tag_name", "")
    latest = _parse_version(tag)
    if latest is None or latest <= current:
        return None

    return tag, url_de_release_sure(data.get("html_url"))


_RE_INSTALLEUR = re.compile(r"Penetrometre-(\d+\.\d+\.\d+)-Setup\.exe", re.IGNORECASE)
_RE_SHA256 = re.compile(r"\b[0-9a-fA-F]{64}\b")
_USER_AGENT = "Penetrometre-updater"


@dataclass(frozen=True)
class UpdateAsset:
    """Installeur Windows d'une release GitHub, prêt à télécharger."""
    tag: str
    download_url: str
    name: str
    size: int
    sha256: Optional[str]  # None si le sidecar *.sha256 est absent/illisible


def _http_get_json(url: str, timeout: float) -> Optional[dict]:
    """GET + parse JSON. `None` sur tout échec réseau/parsing (loggé)."""
    try:
        req = urllib.request.Request(
            url, headers={"Accept": "application/vnd.github+json",
                          "User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(1_048_576).decode())
    except urllib.error.HTTPError as e:
        log.debug("update_checker: HTTP %s sur %s", e.code, url)
        return None
    except OSError:
        log.debug("update_checker: pas de réseau ou timeout (%s)", url)
        return None
    except Exception:
        log.exception("update_checker: erreur inattendue (%s)", url)
        return None
    return data if isinstance(data, dict) else None


def _fetch_sha256_sidecar(url: str, timeout: float) -> Optional[str]:
    """Lit un petit fichier `<nom>.sha256` et en extrait l'empreinte hex.

    Format toléré : empreinte seule, ou ligne `<hex>  <nom-fichier>`
    (convention `sha256sum`). `None` sur tout échec — un sidecar
    illisible ne doit jamais faire planter la vérification de mise à
    jour, seulement priver `UpdateAsset.sha256`."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            texte = resp.read(4096).decode("ascii", errors="ignore")
    except Exception:
        log.debug("update_checker: sidecar sha256 illisible (%s)", url)
        return None
    m = _RE_SHA256.search(texte)
    return m.group(0).lower() if m else None


def find_update_asset(current_version: str, timeout: float = 5.0
                      ) -> Optional[UpdateAsset]:
    """Cherche l'installeur Windows de la dernière release GitHub.

    Renvoie `None` si aucune version plus récente, si le dépôt n'a pas
    d'asset `Penetrometre-X.Y.Z-Setup.exe` sur la release (ex. release
    créée à la main sans CI), ou sur tout échec réseau."""
    current = _parse_version(current_version)
    if current is None:
        return None
    data = _http_get_json(_API_URL, timeout)
    if data is None:
        return None
    tag = data.get("tag_name", "")
    latest = _parse_version(tag)
    if latest is None or latest <= current:
        return None

    assets = data.get("assets")
    if not isinstance(assets, list):
        return None
    installeur = next(
        (a for a in assets if isinstance(a, dict)
         and _RE_INSTALLEUR.fullmatch(str(a.get("name", "")))),
        None)
    if installeur is None:
        return None
    url = installeur.get("browser_download_url")
    if not isinstance(url, str) or not url.startswith("https://"):
        return None
    nom = str(installeur.get("name"))
    taille = installeur.get("size")

    sha256 = None
    sidecar = next(
        (a for a in assets if isinstance(a, dict)
         and a.get("name") == f"{nom}.sha256"),
        None)
    if sidecar is not None:
        sidecar_url = sidecar.get("browser_download_url")
        if isinstance(sidecar_url, str) and sidecar_url.startswith("https://"):
            sha256 = _fetch_sha256_sidecar(sidecar_url, timeout)

    return UpdateAsset(tag=tag, download_url=url, name=nom,
                       size=taille if isinstance(taille, int) else 0,
                       sha256=sha256)


def download_asset(
        url: str,
        dest: Path,
        on_chunk: Callable[[int], bool],
        timeout: float = 10.0,
        chunk_size: int = 262_144,
) -> bool:
    """Télécharge `url` vers `dest` par blocs de `chunk_size` octets.

    `on_chunk(total_reçu)` est rappelé après chaque bloc écrit ; s'il
    renvoie `False`, le téléchargement s'arrête, le fichier partiel est
    supprimé et la fonction renvoie `False` (annulation, jamais une
    exception). Toute autre erreur (réseau, disque) se propage — à
    l'appelant de l'attraper, comme les autres exports (cf. `app_exports`).

    Pur stdlib, aucun widget Tk : c'est à l'appelant de piloter une
    `ProgressDialog` depuis `on_chunk`, en restant sur la boucle Tk."""
    tmp = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            recu = 0
            with open(tmp, "wb") as f:
                while True:
                    chunk = resp.read(chunk_size)
                    if not chunk:
                        break
                    f.write(chunk)
                    recu += len(chunk)
                    if not on_chunk(recu):
                        return False
        tmp.replace(dest)
        return True
    finally:
        tmp.unlink(missing_ok=True)


def verify_sha256(path: Path, expected: str) -> bool:
    """Vérifie l'empreinte SHA-256 d'un fichier téléchargé avant exécution."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().lower() == expected.strip().lower()


def check_for_update_folder(
        current_version: str,
        folder: str,
) -> Optional[Tuple[str, str]]:
    """Cherche un installeur plus récent dans un dossier partagé du cabinet.

    Alternative à `check_for_update` quand le dépôt GitHub est privé : les
    installeurs `Penetrometre-X.Y.Z-Setup.exe` sont déposés dans un dossier
    commun. Retourne `("vX.Y.Z", dossier)` pour la version la plus récente
    strictement supérieure à `current_version`, `None` sinon (dossier
    absent/inaccessible, aucun installeur, déjà à jour). Jamais d'exception."""
    trouve = _meilleur_installeur_dossier(current_version, folder)
    if trouve is None:
        return None
    version, _chemin = trouve
    return "v" + ".".join(str(x) for x in version), str(folder)


def find_update_installer_path(current_version: str, folder: str
                               ) -> Optional[Path]:
    """Chemin du **fichier installeur** le plus récent du dossier partagé.

    Même recherche que `check_for_update_folder`, mais renvoie le fichier
    à exécuter plutôt que le dossier à ouvrir dans l'explorateur — utilisé
    par `action_install_update` pour le lancer silencieusement (pas de
    téléchargement : le fichier est déjà sur le poste/réseau du cabinet)."""
    trouve = _meilleur_installeur_dossier(current_version, folder)
    return trouve[1] if trouve is not None else None


def _meilleur_installeur_dossier(current_version: str, folder: str
                                 ) -> Optional[Tuple[Tuple[int, ...], Path]]:
    current = _parse_version(current_version)
    if current is None or not folder:
        return None
    try:
        meilleure: Optional[Tuple[Tuple[int, ...], Path]] = None
        for f in Path(folder).iterdir():
            m = _RE_INSTALLEUR.fullmatch(f.name)
            if m is None:
                continue
            v = tuple(int(x) for x in m.group(1).split("."))
            if v > current and (meilleure is None or v > meilleure[0]):
                meilleure = (v, f)
    except OSError:
        log.debug("update_checker: dossier de mises à jour inaccessible")
        return None
    return meilleure
