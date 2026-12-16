"""
Réglages, préférences et mises à jour (mixin de `App`).

Regroupe les handlers de **préférences** (langue, barème t/R, taille du
texte, contraste élevé, logo/cabinet) et de **mises à jour** (vérification
en arrière-plan + bannière), extraits de `penetrometre.py` pour alléger
l'orchestrateur. Ces méthodes sont appelées soit depuis `__init__`
(`_apply_ui_scale`/`_apply_bareme`/`_apply_styles`, au démarrage), soit
depuis la barre de menu (`action_*`) ou les bannières de la barre d'état
(`action_restart`).

Elles lisent/mutent l'état d'`App` (`_settings`, le `_logo_frame`, les
bannières `_update_banner`/`_restart_banner` construites par
`LayoutMixin`) — déclaré dans le bloc `TYPE_CHECKING` ci-dessous (cf.
note d'architecture dans CLAUDE.md).
"""

from __future__ import annotations

import logging
import sys
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk
from typing import TYPE_CHECKING, Any, Optional

import angle_units

# `_RECOVERY_PATH` : écrit avant un redémarrage (cf. `action_restart`).
from app_recovery import _RECOVERY_PATH
from app_style import apply_ttk_styles
from bareme import (
    GROUPES_DEFAUT,
    get_groupes,
    groupes_vers_brut,
    set_groupes,
    seuils_depuis_brut,
)
from bareme_store import load_bareme, save_bareme
from dialogs import ProgressDialog
from i18n import _, get_language
from model import Chantier
from persistence import clear_recovery, save_recovery
from ui_fonts import resolve_brand_fonts, set_ui_scale

log = logging.getLogger("penetrometre")

# Relevé du résultat de la vérification automatique (thread) : toutes les
# 250 ms, abandon après ~30 s (le thread a un timeout réseau de 3 s).
_UPDATE_POLL_MS = 250
_UPDATE_POLL_MAX = 120

# Cf. note dans app_recovery : base `object` au runtime, `tk.Tk` pour mypy.
if TYPE_CHECKING:
    from app_settings import SettingsStore

    _MixinBase = tk.Tk
else:
    _MixinBase = object


class ReglagesMixin(_MixinBase):
    """Préférences + mises à jour. Mixin de `App` : s'appuie sur les
    attributs/méthodes propres à `App` déclarés ci-dessous."""

    if TYPE_CHECKING:
        # Fournis par App / les autres mixins (déclarés pour le type-check).
        _settings: SettingsStore
        pane_s: Any
        pane_de: Any
        _dirty: bool
        chantier: Chantier
        current_idx: int
        current_file: Optional[Path]
        _logo_frame: tk.Frame
        _logo_image: Optional[Any]
        _update_banner: ttk.Frame
        _update_banner_lbl: ttk.Label
        _update_banner_url: str
        _restart_banner: ttk.Frame

        def set_status(self, text: str) -> None: ...
        def _redraw_all(self) -> None: ...

    # --- Mise à jour -------------------------------------------------------

    def _check_for_update_async(self) -> None:
        """Lance la vérification de mise à jour dans un thread daemon.

        Appelé via `after(3000, …)` au démarrage, seulement si le réglage
        « vérification automatique » est activé. Le thread ne touche à
        RIEN de Tk (pas même `after()`, qui lève « main thread is not in
        main loop » dès que la boucle principale ne dispatche pas — boîte
        modale native ouverte sous Windows, p. ex. — et que le thread
        daemon avalait sans trace) : il dépose son résultat dans une
        boîte, relevée par `_poll_update_result` sur la boucle Tk."""
        if not self._settings.check_updates():
            return
        import threading

        from penetrometre import __version__

        boite: dict[str, Any] = {}

        def _worker() -> None:
            try:
                boite["resultat"] = self._chercher_mise_a_jour(__version__)
            except Exception:
                log.exception("Vérification automatique des mises à jour")
                boite["resultat"] = None

        threading.Thread(target=_worker, daemon=True,
                         name="update-check").start()
        self.after(_UPDATE_POLL_MS, self._poll_update_result, boite, 0)

    def _poll_update_result(self, boite: dict[str, Any], essais: int) -> None:
        """Relève (sur la boucle Tk) le résultat du thread de vérification.
        Abandon silencieux après `_UPDATE_POLL_MAX` relevés sans réponse."""
        if "resultat" not in boite:
            if essais < _UPDATE_POLL_MAX:
                self.after(_UPDATE_POLL_MS, self._poll_update_result,
                           boite, essais + 1)
            return
        result = boite["resultat"]
        if result is not None:
            tag, url = result
            self._on_update_result(tag, url)

    def _chercher_mise_a_jour(self, version: str, timeout: float = 3.0
                              ) -> Optional[tuple[str, str]]:
        """Interroge la source configurée : dossier partagé du cabinet s'il
        est défini (réglage `update_folder`), sinon les releases GitHub."""
        from update_checker import check_for_update, check_for_update_folder
        dossier = self._settings.update_folder()
        if dossier:
            return check_for_update_folder(version, dossier)
        return check_for_update(version, timeout=timeout)

    def action_set_update_folder(self) -> None:
        """Aide → Dossier des mises à jour… : choisit le dossier partagé
        contenant les installeurs (vide = releases GitHub)."""
        from tkinter import filedialog
        dossier = filedialog.askdirectory(
            parent=self, title=_("Dossier des mises à jour"),
            initialdir=self._settings.update_folder() or None)
        if dossier:
            self._settings.set_update_folder(dossier)
            self.set_status(_("Dossier des mises à jour enregistré."))

    def _on_update_result(self, tag: str, url: str) -> None:
        """Affiche la bannière de mise à jour (appelé depuis le thread de vérification)."""
        if not hasattr(self, "_update_banner"):
            return
        self._update_banner_url = url
        self._update_banner_lbl.configure(
            text=f"🆕 Nouvelle version disponible : {tag}")
        if not self._update_banner.winfo_ismapped():
            self._pack_banniere(self._update_banner)

    def _open_update_url(self) -> None:
        """Ouvre la page de téléchargement de la mise à jour dans le navigateur.

        Re-filtre l'URL au moment de l'ouverture : `check_for_update` la
        valide déjà à la réception, mais c'est ici qu'elle est passée au
        navigateur — le contrôle vit donc aussi au point d'usage, pour ne
        pas dépendre du chemin par lequel `_update_banner_url` a été posé.
        """
        import os
        import webbrowser

        from update_checker import url_de_release_sure
        url = getattr(self, "_update_banner_url", "")
        if not url:
            return
        if url == self._settings.update_folder() and os.path.isdir(url):
            # Dossier partagé du cabinet (réglage de poste) : on l'ouvre
            # dans l'explorateur ; jamais une URL issue du réseau.
            if sys.platform == "win32":
                os.startfile(url)  # type: ignore[attr-defined]
            else:
                webbrowser.open(Path(url).as_uri())
            return
        webbrowser.open(url_de_release_sure(url))

    def _pack_banniere(self, banniere: ttk.Frame) -> None:
        """Affiche une bannière juste au-dessus de la barre d'état.

        `before=self._paned` est indispensable : packée APRÈS le corps
        (3 colonnes, `expand=True`), la bannière ne recevait que l'espace
        restant — aucun dès que la fenêtre est plus petite que la taille
        demandée par le corps (cas de tout écran d'ordinateur portable).
        Elle n'était alors jamais mappée : la mise à jour était détectée
        (message en barre d'état) mais le bouton « Installer maintenant »
        restait invisible. Placée avant le corps dans l'ordre de packing,
        c'est le corps qui cède la place."""
        paned = getattr(self, "_paned", None)
        if paned is not None:
            banniere.pack(side="bottom", fill="x", before=paned)
        else:
            banniere.pack(side="bottom", fill="x")

    def _dismiss_update_banner(self) -> None:
        """Ferme la bannière pour la session courante (ne désactive pas le check)."""
        if hasattr(self, "_update_banner"):
            self._update_banner.pack_forget()

    # --- Mise à jour auto (Windows) ------------------------------------

    def action_install_update(self) -> None:
        """« Installer maintenant » (bannière de mise à jour) : télécharge
        (ou localise) l'installeur, le vérifie, le lance en silencieux
        puis quitte — `/RELAUNCH` (`build/installer.iss`) fait relancer
        l'app une fois l'installation terminée. N'est appelée que depuis
        le bouton, lui-même conditionné à Windows + binaire figé dans
        `app_layout._build_statusbar` : pas d'installeur ailleurs."""
        if self._dirty:
            if not messagebox.askyesno(
                    _("Mettre à jour"),
                    _("Des modifications non enregistrées seront perdues.")
                    + "\n" + _("Mettre à jour quand même ?"),
                    parent=self):
                return

        dossier = self._settings.update_folder()
        if dossier:
            self._install_update_from_folder(dossier)
        else:
            self._install_update_from_github()

    def _install_update_from_folder(self, dossier: str) -> None:
        """Dossier partagé du cabinet : l'installeur est déjà sur place,
        aucun téléchargement ni vérification d'empreinte — on fait
        confiance au partage réseau du cabinet, comme le flux manuel
        « Télécharger » qui ouvre déjà ce même dossier."""
        from penetrometre import __version__
        from update_checker import find_update_installer_path
        chemin = find_update_installer_path(__version__, dossier)
        if chemin is None:
            messagebox.showinfo(
                _("Mettre à jour"),
                _("Aucun installeur plus récent trouvé dans le dossier configuré."),
                parent=self)
            return
        if not messagebox.askyesno(
                _("Mettre à jour"),
                _("Installer {nom} et redémarrer l'application ?").format(
                    nom=chemin.name),
                parent=self):
            return
        self._lancer_installeur_et_quitter(chemin)

    def _install_update_from_github(self) -> None:
        """Releases GitHub : télécharge l'installeur puis vérifie son
        empreinte SHA256 (sidecar publié par la CI, cf. `build.yml`)
        avant toute exécution — contrairement au dossier du cabinet, ce
        fichier a transité par Internet."""
        from penetrometre import __version__
        from update_checker import find_update_asset
        self.set_status(_("Recherche de la mise à jour…"))
        asset = find_update_asset(__version__, timeout=5.0)
        if asset is None:
            self.set_status(_("Prêt."))
            messagebox.showinfo(
                _("Mettre à jour"),
                _("Aucune mise à jour disponible ou aucune connexion réseau."),
                parent=self)
            return
        if not messagebox.askyesno(
                _("Mettre à jour"),
                _("Télécharger et installer la version {tag} ?\n"
                  "L'application va se fermer puis redémarrer.").format(
                    tag=asset.tag),
                parent=self):
            self.set_status(_("Prêt."))
            return

        import tempfile

        from update_checker import download_asset, verify_sha256

        dest_dir = Path(tempfile.gettempdir()) / "Penetrometre-update"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / asset.name
        total = max(asset.size, 1)

        prog = ProgressDialog(
            self, _("Téléchargement de la mise à jour"), total,
            message=_("Téléchargement…"))

        def on_chunk(recu: int) -> bool:
            prog.avancer(recu, f"{recu // 1024} / {total // 1024} Ko")
            return not prog.demande_annulation()

        try:
            ok = download_asset(asset.download_url, dest, on_chunk)
        except Exception as e:
            prog.fermer()
            log.exception("Échec du téléchargement de la mise à jour")
            messagebox.showerror(_("Erreur de mise à jour"), str(e), parent=self)
            self.set_status(_("Prêt."))
            return
        prog.fermer()
        if not ok:
            self.set_status(_("Mise à jour annulée."))
            return

        if asset.sha256 is not None:
            if not verify_sha256(dest, asset.sha256):
                dest.unlink(missing_ok=True)
                log.error("Empreinte SHA256 invalide pour %s", asset.name)
                messagebox.showerror(
                    _("Erreur de mise à jour"),
                    _("Le fichier téléchargé ne correspond pas à l'empreinte "
                      "publiée — installation annulée par sécurité."),
                    parent=self)
                self.set_status(_("Prêt."))
                return
        elif not messagebox.askyesno(
                _("Mettre à jour"),
                _("L'intégrité du fichier téléchargé n'a pas pu être "
                  "vérifiée (empreinte absente de la release).\n"
                  "Installer quand même ?"),
                parent=self):
            dest.unlink(missing_ok=True)
            self.set_status(_("Mise à jour annulée."))
            return

        self._lancer_installeur_et_quitter(dest)

    def _lancer_installeur_et_quitter(self, installeur: Path) -> None:
        """Lance l'installeur Inno Setup en silencieux puis quitte
        immédiatement — `/RELAUNCH` (`build/installer.iss`) fait relancer
        l'app une fois l'installation terminée. Sortie par `os._exit`
        (pas de redémarrage de processus comme `action_restart` : c'est
        l'installeur qui relance l'app, pas nous) pour libérer le plus
        vite possible le verrou Windows sur l'exécutable en cours, avant
        que l'installeur n'essaie de le remplacer."""
        import os
        import subprocess
        try:
            subprocess.Popen(
                [str(installeur), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                 "/NORESTART", "/CLOSEAPPLICATIONS", "/RELAUNCH"],
                close_fds=True)
        except OSError as e:
            log.exception("Impossible de lancer l'installeur de mise à jour")
            messagebox.showerror(_("Erreur de mise à jour"), str(e), parent=self)
            return
        clear_recovery(_RECOVERY_PATH)
        try:
            self.destroy()
        finally:
            os._exit(0)

    def _show_restart_banner(self) -> None:
        """Affiche la bande « redémarrage requis » (réglages langue / taille
        du texte / contraste). Non-modale : laisse comparer plusieurs valeurs
        sans interruption, le bouton « Redémarrer maintenant » relance d'un
        clic. No-op si la barre d'état n'est pas construite (tests sans UI)."""
        if not hasattr(self, "_restart_banner"):
            return
        if not self._restart_banner.winfo_ismapped():
            self._pack_banniere(self._restart_banner)

    def _dismiss_restart_banner(self) -> None:
        """Ferme la bande de redémarrage pour la session courante."""
        if hasattr(self, "_restart_banner"):
            self._restart_banner.pack_forget()

    def action_check_updates(self) -> None:
        """Vérifie manuellement les mises à jour (Aide → Vérifier les mises à jour)."""
        from penetrometre import __version__
        self.set_status(_("Vérification des mises à jour…"))
        result = self._chercher_mise_a_jour(__version__, timeout=5.0)
        if result is None:
            from tkinter import messagebox as _mb
            _mb.showinfo(
                "Mises à jour",
                f"Vous utilisez la version {__version__}.\n\n"
                "Aucune mise à jour disponible ou aucune connexion réseau.",
                parent=self)
            self.set_status("Prêt.")
        else:
            tag, url = result
            self._on_update_result(tag, url)
            self.set_status(_("Mise à jour disponible : {tag}").format(tag=tag))

    def action_toggle_check_updates(self) -> None:
        """Active/désactive la vérification automatique des mises à jour."""
        new_val = not self._settings.check_updates()
        self._settings.set_check_updates(new_val)
        état = "activée" if new_val else "désactivée"
        self.set_status(_("Vérification automatique des mises à jour {état}.").format(état=état))

    def get_check_updates(self) -> bool:
        """État courant du réglage de vérification automatique."""
        return self._settings.check_updates()

    def action_set_language(self, lang: str) -> None:
        """Change la langue de l'interface. La langue n'est lue qu'à la
        création des widgets → un redémarrage est nécessaire ; on l'offre
        via la bande non-modale (bouton « Redémarrer maintenant »)."""
        if lang == self._settings.language():
            return
        self._settings.set_language(lang)
        self.set_status(_("Langue modifiée."))
        self._show_restart_banner()

    def action_restart(self) -> None:
        """Relance l'application en conservant la mission en cours : elle
        est écrite dans l'autosave avec un marqueur de redémarrage, que le
        lancement suivant recharge sans question (même fichier, même arbre,
        même état enregistré ou modifié). Si l'écriture échoue, on ne
        relance pas : rien ne doit se perdre."""
        import os
        import sys
        try:
            save_recovery(
                self.chantier,
                str(self.current_file) if self.current_file else None,
                _RECOVERY_PATH,
                redemarrage={"arbre": self.current_idx,
                             "dirty": bool(self._dirty)})
        except Exception:
            log.exception("Redémarrage annulé : mission non sauvegardée")
            messagebox.showerror(
                _("Redémarrer"),
                _("La mission n'a pas pu être sauvegardée : "
                  "redémarrage annulé."),
                parent=self)
            return
        os.execv(sys.executable, [sys.executable] + sys.argv)

    def get_language_code(self) -> str:
        """Code de langue courante (fr/en/it)."""
        return get_language()

    def _apply_bareme(self) -> None:
        """Charge le barème personnalisé depuis ~/.penetrometre/bareme.json
        et l'injecte dans `bareme.set_groupes`. No-op si le fichier est
        absent (les défauts codés dans bareme.py s'appliquent déjà)."""
        set_groupes(seuils_depuis_brut(load_bareme()))

    def action_bareme_settings(self) -> None:
        """Ouvre le dialog de paramétrage du barème t/R (Affichage → Barème…)."""
        from dialogs_settings import ask_bareme_settings
        result = ask_bareme_settings(self, get_groupes(), list(GROUPES_DEFAUT))
        if result is None:
            return
        save_bareme(groupes_vers_brut(result))
        set_groupes(result)
        # Redessiner l'arbre courant (les pastilles et le diagnostic
        # peuvent avoir changé de classe avec les nouveaux seuils).
        self._redraw_all()
        self.set_status("Barème mis à jour. Les diagnostics utilisent les nouveaux seuils.")

    def _apply_ui_scale(self, scale: float) -> None:
        """Applique le facteur d'échelle du texte. `tk scaling` étant
        inopérant sur plusieurs builds Tk/Linux (métriques de police
        indépendantes du scaling), on agit sur le **nombre de taille**
        de chaque police via `ui_fonts` : les styles ttk et les tuples
        de police explicites le lisent à leur création."""
        resolve_brand_fonts(self)
        set_ui_scale(scale)

    def _apply_styles(self) -> None:
        """Applique le thème ttk avec les réglages d'accessibilité courants
        (contraste élevé). Point unique pour ne jamais perdre le mode
        contraste en ré-appliquant les styles (p. ex. au changement de
        taille du texte)."""
        apply_ttk_styles(self, high_contrast=self._settings.high_contrast)

    def action_set_ui_scale(self, scale: float) -> None:
        """Change la taille du texte (menu Affichage) : persiste, met à
        jour le facteur, puis ré-applique les styles ttk pour un effet
        immédiat sur la majorité de l'UI. Les quelques widgets à police
        en tuple (déjà réalisés) ne se redimensionnent qu'au redémarrage
        — d'où la bande de redémarrage non-modale."""
        self._settings.set_ui_scale(scale)
        self._apply_ui_scale(self._settings.ui_scale)
        self._apply_styles()
        self.set_status(_("Taille du texte modifiée."))
        self._show_restart_banner()

    def action_set_high_contrast(self, on: bool) -> None:
        """Active/désactive le contraste élevé (menu Affichage) : persiste
        et ré-applique les styles ttk à chaud. Les widgets à couleur déjà
        peinte hors styles (tags de la liste, dessin) ne changent pas —
        d'où la bande de redémarrage non-modale pour un effet complet."""
        self._settings.set_high_contrast(on)
        self._apply_styles()
        self.set_status(
            _("Contraste élevé activé.") if on
            else _("Contraste élevé désactivé."))
        self._show_restart_banner()

    def action_set_angle_unit(self, unite: str) -> None:
        """Choisit l'unité d'affichage des angles (menu Affichage : grades /
        degrés). Pure préférence de poste : le modèle et les fichiers
        restent en grades. Applique à chaud aux grilles de saisie et au
        diagnostic ; les dialogues et exports lisent l'unité à l'ouverture."""
        self._settings.set_angle_unit(unite)
        angle_units.set_unite(self._settings.angle_unit)
        self.pane_s.refresh_unit()
        self.pane_de.refresh_unit()
        self._redraw_all()
        self.set_status(
            _("Angles affichés en degrés.") if angle_units.est_degre()
            else _("Angles affichés en grades."))

    def get_angle_unit(self) -> str:
        """Unité d'angle courante (pour cocher l'item de menu)."""
        return self._settings.angle_unit

    def get_high_contrast(self) -> bool:
        """État courant du contraste élevé (pour cocher l'item de menu)."""
        return self._settings.high_contrast

    def get_ui_scale(self) -> float:
        """Facteur d'échelle courant (pour cocher le bon item de menu)."""
        return self._settings.ui_scale

    def _reload_logo(self) -> None:
        """Recharge le logo depuis les settings et met à jour la zone header."""
        for child in self._logo_frame.winfo_children():
            child.destroy()
        self._logo_image = None

        logo_path_str = self._settings.logo_path
        if not logo_path_str:
            # Placeholder cliquable quand aucun logo n'est configuré
            btn = ttk.Button(self._logo_frame,
                             text=_("+ Logo cabinet"),
                             style="Ghost.TButton",
                             command=self.action_cabinet_settings)
            btn.pack()
            return
        try:
            from PIL import Image as PILImage
            from PIL import ImageTk
            p = Path(logo_path_str)
            if not p.exists():
                log.warning("Logo configuré introuvable : %s", p)
                return
            pil = PILImage.open(p)
            target_h = 56
            ratio = target_h / pil.height
            resized = pil.resize(
                (int(pil.width * ratio), target_h),
                PILImage.Resampling.LANCZOS)
            self._logo_image = ImageTk.PhotoImage(resized)
            lbl = ttk.Label(self._logo_frame, image=self._logo_image,
                            style="Panel.TLabel")
            lbl.pack()
            lbl.bind("<Button-1>",
                     lambda e: self.action_cabinet_settings())
        except ImportError as exc:
            log.warning(
                "Pillow indisponible (%s) — logo non affiché dans le header",
                exc)
        except Exception:
            log.exception("Échec du chargement du logo")

    def action_cabinet_settings(self) -> None:
        """Ouvre le dialogue de configuration du cabinet (logo + nom)."""
        from dialogs_settings import ask_cabinet_settings
        changed = ask_cabinet_settings(self, self._settings)
        if changed:
            self._reload_logo()
