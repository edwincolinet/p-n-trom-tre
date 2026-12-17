"""
Persistance JSON des missions du Pénétromètre.

Module dédié à la sérialisation des `Chantier`. Vit hors de `model.py`
pour que le modèle métier reste centré sur ses dataclasses et sa
logique d'extrapolation : la migration de format de fichier (rare,
mais elle grossit à chaque évolution) a son propre toit.

Contenu :
- `FORMAT_VERSION`     — version du format JSON écrit.
- `chantier_to_dict`   — sérialise un `Chantier` en dict prêt à
                          `json.dump`.
- `chantier_from_dict` — reconstruit un `Chantier` à partir d'un dict.
                          Tolère les anciens formats (migration des
                          libellés de port) et un format futur (filtre
                          des clés inconnues par
                          `__dataclass_fields__` à chaque niveau).
- `save_chantier`      — écrit le fichier JSON indenté UTF-8.
- `load_chantier`      — lit un fichier JSON et délègue à
                          `chantier_from_dict`.

Compat ascendante / descendante : voir CLAUDE.md →
« Compatibilité ascendante ET descendante des fichiers ».
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import tempfile
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple, Union

from bareme import get_groupes, groupes_vers_brut, normaliser_port, seuils_depuis_brut
from geometry import WIND_LABELS
from model import (
    Arbre,
    Brin,
    Chantier,
    DegradationExterne,
    Releve,
    Sondage,
    nouvel_id,
)

_log = logging.getLogger("penetrometre")


# Version du format JSON écrit par `chantier_to_dict`. Incrémenter
# (et ajouter une branche dans `chantier_from_dict`) quand une
# migration non triviale est nécessaire. La lecture tolère son absence
# (anciens fichiers pré-versionnés → traités comme v1).
#
# Historique :
#   1 — format initial (sondages + dégradations externes)
#   2 — ajout contreforts + port normalisé (v3.3)
#   3 — introduction des brins (cépées) : la géométrie et les mesures
#       (rayon, diamètre, écorce, sondages, dégradations, contreforts) qui
#       vivaient au niveau `arbre` passent dans `arbre.brins[i]`. Un fichier
#       v≤2 est migré en un arbre à brin unique (cf. `chantier_from_dict`).
#   4 — suivi dans le temps : identifiants stables d'arbre et de brin,
#       historique `arbre.campagnes` (relevés figés) et dégradation externe
#       `recouverte`. Un fichier v≤3 reçoit des identifiants à la lecture.
#
# Contreforts (2026-12) : la saisie des contreforts a été retirée (le Ø
# local par direction décrit mieux la forme réelle de la section). Sans
# changement de version : la clé `contreforts` d'un fichier antérieur est
# traduite en texte à la fin du commentaire de l'arbre
# (`_contreforts_en_texte`), puis disparaît au prochain enregistrement.
FORMAT_VERSION = 4


def _fmt_nombre(v: float) -> str:
    """`12.0` → `12`, `7.5` → `7,5` (écriture française, sans zéro inutile)."""
    return f"{v:g}".replace(".", ",")


def _contreforts_en_texte(brins: "list[tuple[str, Any]]") -> str:
    """Description lisible des contreforts d'un arbre lus dans un fichier
    antérieur à leur suppression, sur une seule ligne (le commentaire de
    l'arbre est un champ d'une ligne), contreforts séparés par « ; ».

    `brins` = liste de `(label du brin, liste brute des contreforts)`. Les
    entrées illisibles sont ignorées. Les mesures ne sont **jamais**
    converties en Ø local : ça modifierait le rayon local, donc le t/R et la
    classe d'un arbre déjà expertisé. Renvoie `""` s'il n'y a rien."""
    lignes = []
    for label, contreforts in brins:
        if not isinstance(contreforts, list):
            continue
        for c in contreforts:
            if not isinstance(c, dict):
                continue
            try:
                grade = int(c.get("grade_centre", 0)) % 400
                longueur = float(c.get("longueur_cm", 0.0))
                largeur = float(c.get("largeur_grades", 0))
            except (TypeError, ValueError):
                continue
            direction = WIND_LABELS.get(grade, "")
            texte = "Contrefort"
            if label:
                texte += f" (brin {label})"
            texte += (f" : {direction} ({grade} gr), saillie "
                      f"{_fmt_nombre(longueur)} cm, largeur "
                      f"{_fmt_nombre(largeur)} gr")
            com = str(c.get("commentaire", "") or "").strip()
            if com:
                texte += f" ({com})"
            lignes.append(texte)
    return " ; ".join(lignes)


def chantier_to_dict(chantier: Chantier) -> Dict[str, Any]:
    """Sérialise un `Chantier` en dict prêt à `json.dump`.

    Écrit `format_version: FORMAT_VERSION`. La symétrie avec
    `chantier_from_dict` (qui tolère son absence) garantit qu'un round-
    trip save → load reproduit fidèlement la mission.
    """
    # Barème : on écrit les seuils EN VIGUEUR au moment de l'enregistrement,
    # pas ceux éventuellement chargés depuis le fichier. Le fichier doit
    # décrire comment ses classes ont été obtenues ; recopier une valeur
    # ancienne mentirait dès qu'on ré-enregistre après un changement de
    # réglage. Cf. `model.Chantier.bareme_seuils`.
    seuils = get_groupes()
    return {"format_version": FORMAT_VERSION,
            "nom": chantier.nom, "adresse": chantier.adresse,
            "client": chantier.client,
            "operateur": chantier.operateur,
            "date_releve": chantier.date_releve,
            "bareme_seuils": groupes_vers_brut(seuils),
            "arbres": [_sans_date_vide(_sans_profil_vide(asdict(a)))
                       for a in chantier.arbres]}


def _sans_date_vide(arbre: Dict[str, Any]) -> Dict[str, Any]:
    """Retire `date_releve` (ajout 2026-12) de l'arbre et de ses relevés
    archivés quand elle est vide (= date de la mission) : une mission sans
    campagne par arbre s'écrit comme avant."""
    if arbre.get("date_releve") == "":
        del arbre["date_releve"]
    for r in arbre.get("campagnes", []):
        if isinstance(r.get("arbre"), dict):
            _sans_date_vide(r["arbre"])
    return arbre


# Champs du profil importé (`Sondage.profil*`, ajout 2026-12) : omis quand
# ils sont vides, pour qu'une mission sans import s'écrive comme avant.
_PROFIL_VIDE: Tuple[Tuple[str, Any], ...] = (("profil", []), ("profondeur_forage_cm", None),
                ("profil_source", ""))


def _sans_profil_vide(obj: Any) -> Any:
    """Retire récursivement les champs d'import vides (profil des sondages,
    `direction_unique` des dégradations)."""
    if isinstance(obj, dict):
        if "profil" in obj and "grade" in obj:
            for cle, vide in _PROFIL_VIDE:
                if cle in obj and obj[cle] == vide:
                    del obj[cle]
        # Dégradation « 1 direction » (import .rgp) : omise si fausse.
        if obj.get("direction_unique") is False and "grade_debut" in obj:
            del obj["direction_unique"]
        for v in obj.values():
            _sans_profil_vide(v)
    elif isinstance(obj, list):
        for v in obj:
            _sans_profil_vide(v)
    return obj


def save_chantier(chantier: Chantier, path: Union[str, Path]) -> None:
    """Sauvegarde la mission au format JSON indenté UTF-8.

    Le format est versionné via `format_version` (cf. `chantier_to_dict`).
    L'app garantit de pouvoir relire les anciens fichiers (cf.
    `chantier_from_dict` qui ignore les clés inconnues et migre les
    ports renommés).
    """
    dest = Path(path)
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".tmp",
                               prefix=dest.stem + "_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(chantier_to_dict(chantier), f,
                      indent=2, ensure_ascii=False)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def file_stamp(path: Union[str, Path]) -> Optional[Tuple[int, int]]:
    """Empreinte légère d'un fichier (mtime en ns, taille) ou `None` s'il
    est absent/inaccessible. Sert au garde-fou multi-poste : si l'empreinte
    a changé entre l'ouverture et l'enregistrement, un autre poste (ou une
    autre session) a écrit le fichier entre-temps."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


# --- Sauvegardes glissantes (anti-écrasement / anti-corruption) --------
# L'autosave (`save_recovery`) protège du CRASH ; ces backups protègent de
# l'ÉCRASEMENT volontaire ou d'un fichier devenu illisible — une mission =
# une journée entière de relevés. À chaque `action_save`, une copie
# horodatée est déposée et les anciennes purgées (on garde les N dernières
# de CETTE mission). Best-effort : un échec ici n'interrompt jamais
# l'enregistrement réel.
BACKUP_KEEP_DEFAULT = 12
_BACKUP_STAMP_RE = r"\d{8}-\d{6}"


def _backup_name(stem: str, suffix: str, when: datetime) -> str:
    return f"{stem}_{when.strftime('%Y%m%d-%H%M%S')}{suffix}"


def write_backup(source: Union[str, Path], backup_dir: Union[str, Path],
                 *, keep: int = BACKUP_KEEP_DEFAULT,
                 when: Optional[datetime] = None) -> Optional[Path]:
    """Dépose une copie horodatée de `source` dans `backup_dir`, puis purge
    pour ne conserver que les `keep` plus récentes **de cette mission**
    (mêmes `stem`+`suffix`). Renvoie le chemin de la copie, ou `None` en
    cas d'échec (loggé, jamais propagé — la sauvegarde réelle prime)."""
    try:
        src = Path(source)
        if not src.exists():
            return None
        bdir = Path(backup_dir)
        bdir.mkdir(parents=True, exist_ok=True)
        dest = bdir / _backup_name(src.stem, src.suffix,
                                   when or datetime.now())
        shutil.copy2(src, dest)
        _prune_backups(bdir, src.stem, src.suffix, keep)
        return dest
    except Exception:
        _log.exception("Échec de la sauvegarde glissante (backup)")
        return None


def list_backups(backup_dir: Union[str, Path], stem: str,
                 suffix: str) -> list[Path]:
    """Backups de la mission `stem`+`suffix`, du PLUS RÉCENT au plus ancien
    (le nom horodaté est trié lexicographiquement = chronologiquement)."""
    bdir = Path(backup_dir)
    if not bdir.is_dir():
        return []
    pat = re.compile(rf"^{re.escape(stem)}_{_BACKUP_STAMP_RE}"
                     rf"{re.escape(suffix)}$")
    matches = [p for p in bdir.iterdir() if pat.match(p.name)]
    return sorted(matches, key=lambda p: p.name, reverse=True)


def _prune_backups(backup_dir: Path, stem: str, suffix: str,
                   keep: int) -> None:
    for old in list_backups(backup_dir, stem, suffix)[max(keep, 0):]:
        try:
            old.unlink()
        except OSError:
            _log.warning("Impossible de purger le backup %s", old)


def save_recovery(chantier: Chantier, original_file: Union[str, None],
                  path: Union[str, Path], *,
                  redemarrage: Optional[Dict[str, Any]] = None) -> None:
    """Écrit une sauvegarde de récupération (autosave) atomique.

    Enveloppe le `chantier` sérialisé dans un dict portant des
    métadonnées de récupération : horodatage et chemin du fichier
    d'origine (ou `None` si la mission n'a jamais été enregistrée). Sert
    à proposer une reprise après un crash (cf. `load_recovery`).

    Écriture atomique (`.tmp` + `os.replace`) comme `save_chantier` : un
    crash pendant l'écriture ne corrompt pas un autosave précédent.

    `redemarrage` (facultatif) marque un autosave écrit juste avant un
    redémarrage volontaire (réglages langue/taille/contraste) : l'état de
    session à rétablir sans question au lancement suivant
    (cf. `load_recovery_redemarrage`).
    """
    dest = Path(path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "_recovery": True,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "original_file": str(original_file) if original_file else None,
        "chantier": chantier_to_dict(chantier),
    }
    if redemarrage is not None:
        payload["redemarrage"] = redemarrage
    fd, tmp = tempfile.mkstemp(dir=dest.parent, suffix=".tmp",
                               prefix=dest.stem + "_")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.replace(tmp, dest)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _json_load_borne(f: Any) -> Any:
    """`json.load` avec un message clair sur un fichier hostile/corrompu
    trop profondément imbriqué.

    Un `.json` de mission est une entrée semi-fiable (il circule entre
    confrères, cf. CLAUDE.md `photo_paths.py`) : un JSON imbriqué à
    l'excès (générée à la main ou par un fichier corrompu) fait lever au
    décodeur un `RecursionError` plutôt qu'un message exploitable. Les
    appelants Tk l'auraient de toute façon rattrapé via leur `except
    Exception` générique, mais avec la trace Python brute affichée à
    l'opérateur — ce garde-fou la remplace par un message clair, cohérent
    avec le traitement de `json.JSONDecodeError`."""
    try:
        return json.load(f)
    except RecursionError as e:
        raise ValueError(
            "Fichier JSON trop profondément imbriqué (structure "
            "invalide ou corrompue).") from e


def load_recovery(
    path: Union[str, Path]
) -> "tuple[Chantier, Union[str, None], str]":
    """Lit une sauvegarde de récupération.

    Renvoie `(chantier, original_file, saved_at)`. `original_file` peut
    être `None` (mission jamais enregistrée). Lève si le fichier est
    illisible ou n'a pas la structure attendue — au caller de gérer
    (journaliser + ignorer l'autosave corrompu).
    """
    with open(path, "r", encoding="utf-8") as f:
        data = _json_load_borne(f)
    chantier = chantier_from_dict(data["chantier"])
    original = data.get("original_file")
    saved_at = data.get("saved_at", "")
    return chantier, original, saved_at


def load_recovery_redemarrage(
        path: Union[str, Path]) -> Optional[Dict[str, Any]]:
    """Métadonnées de redémarrage d'un autosave, ou `None` s'il ne vient
    pas d'un redémarrage volontaire (autosave de crash) ou est illisible.
    Ne lève jamais : un autosave douteux retombe sur la reprise classique
    (avec question)."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = _json_load_borne(f)
    except (OSError, ValueError):
        return None
    meta = data.get("redemarrage") if isinstance(data, dict) else None
    return meta if isinstance(meta, dict) else None


def clear_recovery(path: Union[str, Path]) -> None:
    """Supprime la sauvegarde de récupération si elle existe. Silencieux
    (best-effort) : un échec de suppression ne doit jamais bloquer l'app."""
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        _log.exception("Échec suppression autosave %s", path)


def load_chantier(path: Union[str, Path]) -> Chantier:
    """Lit un fichier JSON de mission et reconstruit le `Chantier`
    correspondant. Délègue le filtrage / la migration à
    `chantier_from_dict` : robuste aux clés inconnues d'un format futur
    et aux anciens libellés de port.
    """
    with open(path, "r", encoding="utf-8") as f:
        data = _json_load_borne(f)
    return chantier_from_dict(data)


def chantier_from_dict(d: Dict[str, Any]) -> Chantier:
    """Reconstruit un `Chantier` à partir d'un dict JSON.

    Gère deux axes de compat :
    - **Ascendant** : migration des anciens libellés de port
      (v3.1 → v3.2) et fallback `"libre"` si le port est inconnu
      (faute de frappe dans un JSON édité à la main).
    - **Descendant** : filtre chaque dict d'entrée par
      `Class.__dataclass_fields__` avant `Class(**kwargs)` — les clés
      inconnues d'un format futur sont ignorées silencieusement, et un
      WARNING est journalisé pour signaler la situation.
    """
    # Compatibilité descendante : un fichier produit par une version
    # plus récente porte un format_version supérieur. Les clés
    # inconnues sont déjà filtrées par dataclass plus bas, mais on
    # journalise pour qu'un opérateur qui charge un fichier "trop
    # récent" puisse comprendre si quelque chose semble manquer.
    # L'absence de format_version (anciens fichiers pré-versionnés)
    # est traitée silencieusement comme v1.
    version = d.get("format_version", 1)
    if isinstance(version, int) and version > FORMAT_VERSION:
        _log.warning(
            "Fichier au format v%d — cette version de l'app gère "
            "jusqu'au v%d. Les champs récents seront ignorés.",
            version, FORMAT_VERSION)
    # Mapping de migration des anciens libellés de port (v3.1 → v3.2)
    port_legacy = {
        "Libre, semi-libre ou traumatique": "libre",
        "Architecturé ou traumatique": "architecturé",
    }
    # Migration des anciens niveaux d'urgence (renommage 2026-06).
    # Deux schémas antérieurs cohabitent dans les fichiers du terrain :
    # le libellé « à délai » (« Court terme (< 1 an) ») ET son ancêtre nu
    # (« Court terme »), tous deux rabattus sur les niveaux actuels de
    # `model.URGENCE_NIVEAUX` — sinon la valeur reste orpheline et le badge
    # d'urgence (fiche PDF) comme la cellule de synthèse XLSX s'affichent en
    # gris neutre au lieu de la couleur du délai.
    urgence_legacy = {
        "Court terme (< 1 an)":  "< 1 an",
        "Moyen terme (1-3 ans)": "< 2 ans",
        "Court terme":           "< 1 an",
        "Moyen terme":           "< 2 ans",
        "Surveillance":          "",
        "Sans objet":            "",
    }
    # Champs connus de chaque dataclass : permet d'ignorer
    # silencieusement un champ inconnu dans un JSON futur (ascendance
    # garantie même si on ajoute un champ côté code et qu'on revient
    # à une ancienne version de l'app, ou inversement). Sans ce
    # filtre, `Arbre(**a)` lèverait TypeError sur clé inattendue.
    arbre_fields = set(Arbre.__dataclass_fields__)
    brin_fields = set(Brin.__dataclass_fields__)
    sondage_fields = set(Sondage.__dataclass_fields__)
    deg_fields = set(DegradationExterne.__dataclass_fields__)

    def _id(valeur: Any) -> str:
        """Identifiant lu, ou nouveau s'il est absent ou invalide."""
        return valeur if isinstance(valeur, str) and valeur else nouvel_id()

    def _brin_from_dict(bd: Dict[str, Any]) -> Brin:
        """Reconstruit un `Brin` (géométrie + mesures) à partir d'un dict.

        Sert pour les **deux** axes de compat :
        - format v3+ : `bd` est un dict de `arbre["brins"][i]` ;
        - format v≤2 : `bd` est le dict `arbre` lui-même, qui porte encore
          la géométrie et les mesures à plat (migration vers brin unique).
        Dans les deux cas, seules les clés connues de `Brin` sont retenues
        (compat descendante : un champ futur est ignoré silencieusement).
        """
        sondages = []
        # Migration (2026-08) : le diamètre local vivait sur le `Sondage`
        # avant d'être promu au niveau du brin (indépendant de tout
        # sondage, pour modéliser un méplat même sans PRBS mesurée à cette
        # direction). Une clé `diametre_sous_ecorce_cm` sur un sondage d'un
        # fichier antérieur est reportée dans `diametres_locaux` avant
        # d'être filtrée (elle n'est plus un champ de `Sondage`).
        diametres_locaux: Dict[int, float] = {}
        for s in bd.get("sondages", []):
            legacy_diam = s.get("diametre_sous_ecorce_cm")
            s = {k: v for k, v in s.items() if k in sondage_fields}
            # Migration libellé compartimentation : "-" → "non renseignée"
            if s.get("compartimentation") == "-":
                s["compartimentation"] = "non renseignée"
            sondage = Sondage(**s)
            sondages.append(sondage)
            if legacy_diam and legacy_diam > 0:
                diametres_locaux.setdefault(sondage.grade, float(legacy_diam))
        for k, v in bd.get("diametres_locaux", {}).items():
            try:
                grade, diam = int(k), float(v)
            except (TypeError, ValueError):
                continue
            if diam > 0:
                diametres_locaux[grade] = diam
        # Épaisseurs d'écorce locales (ajout 2026-11) : absentes des anciens
        # fichiers → table vide (écorce uniforme, comportement historique).
        ecorces_locales: Dict[int, float] = {}
        for k, v in bd.get("epaisseurs_ecorce_locales", {}).items():
            try:
                grade, ep = int(k), float(v)
            except (TypeError, ValueError):
                continue
            if ep >= 0:
                ecorces_locales[grade] = ep
        degs = [DegradationExterne(**{k: v for k, v in dg.items()
                                      if k in deg_fields})
                for dg in bd.get("degradations_externes", [])]
        geom = {k: v for k, v in bd.items()
                if k in brin_fields
                and k not in ("sondages", "degradations_externes",
                              "diametres_locaux",
                              "epaisseurs_ecorce_locales")}
        brin = Brin(**geom)
        brin.id = _id(brin.id)
        brin.sondages = sondages
        brin.degradations_externes = degs
        brin.diametres_locaux = diametres_locaux
        brin.epaisseurs_ecorce_locales = ecorces_locales
        return brin

    def _arbre_from_dict(a: Dict[str, Any],
                         historique: bool = True) -> Arbre:
        """Un arbre courant, ou (`historique=False`) l'arbre d'un relevé
        archivé, qui n'a jamais lui-même d'historique."""
        # Migration du port si ancien format. On copie le dict pour
        # appliquer la migration sans toucher à l'entrée du caller
        # (lecture non destructive).
        a_norm = dict(a)
        if "port_arbre" in a_norm:
            raw_port = a_norm["port_arbre"]
            migrated = port_legacy.get(raw_port, raw_port)
            normalized = normaliser_port(migrated)
            if not normalized:
                # Port inconnu (faute de frappe dans un JSON édité
                # à la main, ancien libellé non couvert par la
                # migration). On retombe sur "libre" — c'est le
                # défaut le moins permissif (seuils plus tolérants
                # que strict, donc moins de faux Vert).
                _log.warning(
                    "Arbre n°%s : port_arbre inconnu %r — "
                    "remplacé par 'libre'.",
                    a_norm.get("numero_arbre", "?"), raw_port)
                normalized = "libre"
            a_norm["port_arbre"] = normalized
        # Migration urgence (anciens libellés → nouveaux)
        if a_norm.get("urgence") in urgence_legacy:
            a_norm["urgence"] = urgence_legacy[a_norm["urgence"]]
        # Identité du genet : on exclut `brins` (reconstruit en objets
        # ci-dessous) et les anciens champs de géométrie/mesures (qui ne
        # sont plus des champs d'`Arbre` et seraient filtrés de toute façon).
        arb = Arbre(**{k: v for k, v in a_norm.items()
                       if k in arbre_fields
                       and k not in ("brins", "campagnes", "id")})
        arb.id = _id(a_norm.get("id"))
        if "brins" in a:
            # Format v3+ : brins explicites. Au moins un brin garanti.
            arb.brins = [_brin_from_dict(bd)
                         for bd in a.get("brins", [])] or [Brin()]
        else:
            # Format v≤2 : géométrie et mesures à plat sur l'arbre →
            # migration en un brin unique centré.
            arb.brins = [_brin_from_dict(
                {k: v for k, v in a_norm.items() if k != "id"})]
        # Contreforts (saisie retirée en 2026-12) : recopiés en texte dans
        # le commentaire pour ne rien perdre de ce qui avait été relevé.
        if "brins" in a:
            cf_bruts = [(str(bd.get("label", "") or ""), bd.get("contreforts"))
                        for bd in a.get("brins", []) if isinstance(bd, dict)]
        else:
            cf_bruts = [("", a.get("contreforts"))]
        note_cf = _contreforts_en_texte(cf_bruts)
        if note_cf:
            arb.commentaire = (f"{arb.commentaire.strip()} — {note_cf}"
                               if arb.commentaire.strip() else note_cf)
            _log.info("Arbre n°%s : contreforts recopiés dans le commentaire.",
                      arb.numero_arbre)
        if historique:
            arb.campagnes = [_releve_from_dict(r)
                             for r in a.get("campagnes", [])]
        return arb

    def _releve_from_dict(r: Dict[str, Any]) -> Releve:
        seuils = r.get("bareme_seuils") or []
        return Releve(
            date=r.get("date", ""), operateur=r.get("operateur", ""),
            bareme_seuils=(groupes_vers_brut(seuils_depuis_brut(seuils))
                           if seuils else []),
            arbre=_arbre_from_dict(r.get("arbre", {}), historique=False))

    arbres = [_arbre_from_dict(a) for a in d.get("arbres", [])]
    c = Chantier(nom=d.get("nom", ""), adresse=d.get("adresse", ""),
                  client=d.get("client", ""),
                  operateur=d.get("operateur", ""),
                  date_releve=d.get("date_releve", ""))
    # Barème d'origine : **relu mais pas appliqué**. Ouvrir une mission ne
    # doit pas reconfigurer le poste en douce ; en revanche l'app peut
    # signaler l'écart (cf. `App._avertir_bareme_different`) et les
    # exports peuvent citer le barème réellement utilisé.
    # Absent (missions antérieures) ⟹ liste vide = « inconnu ». Un ancien
    # format mission (2 groupes fixes) est normalisé au passage.
    if "bareme_seuils" in d:
        c.bareme_seuils = groupes_vers_brut(
            seuils_depuis_brut(d["bareme_seuils"]))
    c.arbres = arbres
    return c
