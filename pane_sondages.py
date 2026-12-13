"""
Onglet « Sondages » : grille des 16 directions, saisie directe sans modale.

Refonte ergonomique : le geste dominant sur le terrain est de saisir les
16 PRBS d'un arbre à la chaîne. Plutôt qu'une boîte de dialogue par
mesure, l'onglet présente les **16 directions pré-affichées** (rose des
vents N → NNO) ; l'opérateur ne fait que taper la valeur de bois sain et
descendre d'une ligne (Entrée / flèche bas).

Le contenu (grille 16 lignes + Ø local + bloc Aide déplié) peut dépasser
la hauteur disponible sur petit écran ou avec une taille de texte
agrandie : il vit donc dans un sous-`tk.Canvas` scrollable verticalement
(même motif que `pane_diagnostic`), pour rester accessible en entier.

Sémantique de la grille :
- **Case « Bois sain » vide** = direction non sondée (aucun `Sondage`).
- **Une valeur saisie** (y compris 0) = sondage existant à cette direction.
- **Quitter la case en la laissant vide** supprime le `Sondage` de cette
  direction (décidé au focus-out, pas à la frappe — vider la case sans en
  sortir, pour retaper une valeur, ne supprime rien).
- **Altéré** = rayon LOCAL − bois sain (lecture seule, recalculé en direct).
- **Ø local** = diamètre **sur écorce** (celui que l'on lit au ruban sur le
  terrain) mesuré à cette direction, optionnel, **indépendant du sondage**
  de la ligne (utilisable même sans bois sain saisi — p. ex. pour capter un
  méplat entre deux sondages sans multiplier les mesures au résistographe) ;
  vide = la direction retombe sur le diamètre général de l'onglet
  Identification (approche la vraie forme du tronc, jamais parfaitement
  cylindrique, sans passer par une ellipse globale). Le modèle stocke le Ø
  SOUS écorce : `Ø sur − 2 × épaisseur d'écorce de la direction`.
- **Ép. écorce** = épaisseur d'écorce LOCALE de la direction, optionnelle ;
  vide = épaisseur générale de l'onglet Identification. La modifier garde
  le Ø sur écorce mesuré (le bois sous l'écorce est recalculé).
- **Compartimentation** = liste déroulante, active uniquement quand un
  sondage existe sur la ligne.
- **Double-clic sur la direction/grade** ouvre le dialogue détaillé
  (`edit_sondage`) pour le commentaire ou changer la direction.

L'unicité « un seul sondage par direction » est garantie par construction
(une ligne par grade), donc plus aucune validation d'unicité nécessaire.

Contrat host (Protocol structural) :
- `_current_brin()`             : brin (ramet) courant à éditer, ou None.
                                  Mono-caule = `brins[0]` (inchangé) ;
                                  cépée = le brin du sélecteur.
- `on_sondages_changed()`       : notifie l'App d'une mutation (marque
                                  dirty + redraw debouncé + maj diag/état).
- `push_undo()`                 : snapshot avant une mutation discrète.
- `capture_undo_snapshot()`     : renvoie un snapshot de l'état courant
                                  (utilisé pour l'undo des éditions live).
- `push_undo_snapshot(snap)`    : empile un snapshot pré-édition capturé.
"""

from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, Optional, Protocol

import angle_units
from aide_repliable import AideRepliable
from campagnes import Precedent, precedent
from diagnostic import FUSION_WARN_TEXT, fusion_ecretee_par_grade
from dialogs_saisie import edit_sondage
from dialogs_shared import (
    COMPART_FR as _COMPART_FR,
)
from dialogs_shared import (
    COMPART_NR,
    angle_head,
    compart_choices,
    compart_from_label,
    compart_label,
    to_float,
    validate_numeric,
)
from evolution import EPS_CM
from geometry import GRADES, WIND_LABELS
from i18n import _
from model import Arbre, Brin, Sondage, direction_opposee
from palette import COLOR_ACCENT, COLOR_MUTED, COLOR_PANEL, COLOR_WARN
from tooltip import Tooltip
from ui_fonts import font_body_bold, font_small_bold, font_subheading

_COMPART_VALUES = compart_choices(_COMPART_FR)


class _SondagesHost(Protocol):
    def _current_brin(self) -> Optional[Brin]: ...
    def _current_arbre(self) -> Optional[Arbre]: ...
    def on_sondages_changed(self) -> None: ...
    def push_undo(self) -> None: ...
    def capture_undo_snapshot(self) -> dict: ...
    def push_undo_snapshot(self, snap: dict) -> None: ...
    def set_status(self, text: str) -> None: ...


class SondagesPane(ttk.Frame):
    """Pane Tk autonome : grille fixe de 16 directions, saisie directe."""

    def __init__(self, master: tk.Misc, host: _SondagesHost, **kw: Any) -> None:
        super().__init__(master, style="Panel.TFrame", **kw)
        self._host = host
        self._suspend = False
        self._undo_snap: Optional[dict] = None
        self._focus_in_value = ""
        # État undo dédié au champ Commentaire (séparé de celui de la case
        # « bois sain » pour ne pas brouiller son aller-retour de focus).
        self._com_undo_snap: Optional[dict] = None
        self._com_focus_in_value = ""
        # Idem pour le champ Ø local.
        self._diam_undo_snap: Optional[dict] = None
        self._diam_focus_in_value = ""
        # Idem pour le champ Ép. écorce (locale).
        self._ep_undo_snap: Optional[dict] = None
        self._ep_focus_in_value = ""
        # Par grade : {"sain","alt","comp","com","diam": StringVar ;
        # "entry","combo","com_entry","diam_entry","alt_lbl","inc","chk_inc"}.
        self._rows: Dict[int, Dict[str, Any]] = {}
        self._entries_order: list[ttk.Entry] = []
        self._com_entries_order: list[ttk.Entry] = []
        self._diam_entries_order: list[ttk.Entry] = []
        self._ep_entries_order: list[ttk.Entry] = []
        self._build()

    def _build(self) -> None:
        # Canvas + scrollbar : la grille (16 lignes + Ø local) et le bloc
        # Aide déplié peuvent dépasser la hauteur disponible (petit écran,
        # ou taille de texte agrandie) sans qu'aucun moyen de scroller ne
        # soit offert autrement — même motif que `pane_diagnostic`.
        canvas = tk.Canvas(self, bg=COLOR_PANEL, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(self, orient="vertical", command=canvas.yview)
        scroll_x = ttk.Scrollbar(self, orient="horizontal",
                                 command=canvas.xview)
        canvas.configure(yscrollcommand=scroll.set,
                         xscrollcommand=scroll_x.set)
        # Les barres d'abord : le canevas prend la place restante.
        scroll.pack(side="right", fill="y")
        scroll_x.pack(side="bottom", fill="x")
        canvas.pack(side="left", fill="both", expand=True)
        self._canvas, self._scroll_x = canvas, scroll_x

        content = ttk.Frame(canvas, style="Panel.TFrame", padding=10)
        content_window = canvas.create_window((0, 0), window=content,
                                               anchor="nw")

        def _ajuster(_e: "Optional[tk.Event[tk.Misc]]" = None) -> None:
            # Le contenu garde au moins sa largeur naturelle : au-delà de
            # la place disponible, il défile au lieu d'être tronqué.
            canvas.itemconfigure(content_window, width=max(
                canvas.winfo_width(), content.winfo_reqwidth()))
            canvas.configure(scrollregion=canvas.bbox("all"))

        content.bind("<Configure>", _ajuster)
        canvas.bind("<Configure>", _ajuster)

        # Molette : bindings globaux N'ACTIVÉS QUE si pointeur sur ce
        # canvas — sinon la molette détourne le scroll des autres onglets.
        def _on_mousewheel(event: "tk.Event[tk.Misc]") -> None:
            canvas.yview_scroll(int(-event.delta / 120), "units")

        def _on_mousewheel_linux(event: "tk.Event[tk.Misc]") -> None:
            canvas.yview_scroll(-1 if event.num == 4 else 1, "units")

        # Maj + molette : défilement horizontal.
        def _on_shift_wheel(event: "tk.Event[tk.Misc]") -> None:
            sens = (-1 if event.num == 4 or getattr(event, "delta", 0) > 0
                    else 1)
            canvas.xview_scroll(sens * 3, "units")

        def _bind_wheel(_e: "tk.Event[tk.Misc]") -> None:
            canvas.bind_all("<MouseWheel>", _on_mousewheel)
            canvas.bind_all("<Button-4>", _on_mousewheel_linux)
            canvas.bind_all("<Button-5>", _on_mousewheel_linux)
            for seq in ("<Shift-MouseWheel>", "<Shift-Button-4>",
                        "<Shift-Button-5>"):
                canvas.bind_all(seq, _on_shift_wheel)

        def _unbind_wheel(_e: "tk.Event[tk.Misc]") -> None:
            canvas.unbind_all("<MouseWheel>")
            canvas.unbind_all("<Button-4>")
            canvas.unbind_all("<Button-5>")
            for seq in ("<Shift-MouseWheel>", "<Shift-Button-4>",
                        "<Shift-Button-5>"):
                canvas.unbind_all(seq)

        canvas.bind("<Enter>", _bind_wheel)
        canvas.bind("<Leave>", _unbind_wheel)

        self._build_content(content)

    def _build_content(self, parent: ttk.Frame) -> None:
        # Rappel du brin édité (cépée) — placé en tête, au plus près de la
        # grille où vont les yeux pendant la saisie. Vide pour un mono-caule
        # (dépacké → pane inchangé) ; « ▸ Saisie du brin b » sinon. Le
        # sélecteur global « Brin a/b/c » reste au-dessus des onglets ;
        # cet écho évite de saisir 16 PRBS sur le mauvais brin. Maj `refresh`.
        self._brin_title = ttk.Label(
            parent, text="", style="Panel.TLabel", foreground=COLOR_ACCENT,
            font=font_subheading())

        self._intro = ttk.Label(
            parent,
            text=_("Tapez la PRBS (bois sain) de chaque direction, puis "
                 "Entrée (ou ↓) pour descendre. Le dessin et le diagnostic "
                 "se recalculent en direct."),
            style="Muted.TLabel", wraplength=420, justify="left")
        self._intro.pack(anchor="w", pady=(0, 8))

        # Bandeau « rayon manquant » : créé non packé, montré par `refresh`
        # tant que le brin courant n'a pas de rayon (R<=0). Sans rayon, le
        # bois altéré ne peut pas être calculé (colonne « — ») et le bois
        # sain n'est pas borné — d'où ce rappel explicite (lève la confusion
        # « pourquoi des — partout ? » de qui attaque Sondages avant le rayon).
        self._lbl_no_radius = ttk.Label(
            parent,
            text=_("⚠ Renseignez le rayon du tronc dans l'onglet Identification :"
                 " sans lui, le bois altéré n'est pas calculé."),
            style="Panel.TLabel", foreground=COLOR_WARN,
            wraplength=420, justify="left")

        grid = ttk.Frame(parent, style="Panel.TFrame")
        grid.pack(fill="both", expand=True)
        self._grid = grid

        # Colonne 7 (« Douteux (~) ») : en-tête en toutes lettres plutôt que
        # le seul « ~ » (repéré comme trop cryptique à l'usage — rien
        # n'indique à qui ne connaît pas déjà la fonctionnalité qu'une case
        # à cocher se cache derrière un tiret). Le symbole reste affiché
        # entre parenthèses pour le lien visuel avec le préfixe « ~ » que
        # portent les exports (PDF/XLSX/CSV) pour une mesure incertaine.
        _COL_INCERTAIN = 9
        heads = [_("Direction"), angle_head(), _("Ø sur écorce (cm)"),
                 _("Ép. écorce (cm)"),
                 _("Bois sain (cm)"), _("Altéré (cm)"), _("Préc. / écart"),
                 _("Compart."),
                 _("Commentaire"), _("Douteux (~)")]
        # Réutilisée par la case à cocher de chaque ligne (§ ci-dessous).
        _tip_incertain = _(
            "Sondage incertain (angle de mèche, pression, accès difficile…). "
            "Reste compté dans le diagnostic, mais préfixé « ~ » dans les "
            "exports (PDF, XLSX, CSV) pour signaler la mesure comme moins "
            "fiable.")
        self._lbls_gr: Dict[int, ttk.Label] = {}
        for c, h in enumerate(heads):
            lbl_head = ttk.Label(grid, text=h, style="Panel.TLabel",
                                 font=font_small_bold())
            lbl_head.grid(row=0, column=c, sticky="w", padx=6, pady=(0, 4))
            if c == 1:
                self._lbl_head_angle = lbl_head
            if c == 6:
                self._lbl_head_prec = lbl_head
                Tooltip(lbl_head, _(
                    "Bois sain du relevé précédent, et évolution de la "
                    "cavité : ▲ elle a grandi, = inchangée, ≈ elle semble "
                    "avoir reculé — impossible, donc écart de mesure, compté "
                    "comme inchangé."))
            if c == _COL_INCERTAIN:
                Tooltip(lbl_head, _tip_incertain)
            if c == 2:
                Tooltip(lbl_head, _(
                    "Diamètre mesuré au ruban SUR l'écorce, à cette "
                    "direction. Il vaut aussi pour la direction opposée si "
                    "elle n'a pas le sien. Vide = diamètre général."))
            if c == 3:
                Tooltip(lbl_head, _(
                    "Épaisseur de l'écorce à cette direction. Vide = "
                    "épaisseur générale (onglet Identification)."))

        vcmd = (self.register(validate_numeric), "%P")
        for r, g in enumerate(GRADES, start=1):
            var_diam = tk.StringVar()
            var_ep = tk.StringVar()
            var_sain = tk.StringVar()
            var_alt = tk.StringVar(value="—")
            var_comp = tk.StringVar(value=compart_label(COMPART_NR))
            var_com = tk.StringVar()

            lbl_dir = ttk.Label(grid, text=WIND_LABELS[g],
                                style="Panel.TLabel", width=6,
                                cursor="hand2",
                                font=font_body_bold())
            lbl_dir.grid(row=r, column=0, sticky="w", padx=6, pady=1)
            lbl_gr = ttk.Label(grid, text=angle_units.fmt(g),
                               style="Muted.TLabel", width=7, cursor="hand2")
            self._lbls_gr[g] = lbl_gr
            lbl_gr.grid(row=r, column=1, sticky="w", padx=6, pady=1)

            ent_diam = ttk.Entry(grid, textvariable=var_diam, width=9,
                                 validate="key", validatecommand=vcmd,
                                 justify="center")
            ent_diam.grid(row=r, column=2, sticky="w", padx=6, pady=1)

            ent_ep = ttk.Entry(grid, textvariable=var_ep, width=7,
                               validate="key", validatecommand=vcmd,
                               justify="center")
            ent_ep.grid(row=r, column=3, sticky="w", padx=6, pady=1)

            ent = ttk.Entry(grid, textvariable=var_sain, width=10,
                            validate="key", validatecommand=vcmd,
                            justify="center")
            ent.grid(row=r, column=4, sticky="w", padx=6, pady=1)

            lbl_alt = ttk.Label(grid, textvariable=var_alt,
                                style="Panel.TLabel", width=9,
                                anchor="center")
            lbl_alt.grid(row=r, column=5, sticky="w", padx=6, pady=1)

            lbl_prec = ttk.Label(grid, style="Muted.TLabel", width=14)
            lbl_prec.grid(row=r, column=6, sticky="w", padx=6, pady=1)

            cmb = ttk.Combobox(grid, textvariable=var_comp,
                               values=_COMPART_VALUES, state="disabled",
                               width=14)
            cmb.grid(row=r, column=7, sticky="w", padx=6, pady=1)

            com = ttk.Entry(grid, textvariable=var_com, width=10,
                            state="disabled")
            com.grid(row=r, column=8, sticky="we", padx=6, pady=1)

            var_inc = tk.BooleanVar(value=False)
            # `textvariable` (et non `variable` seul) affichait la valeur du
            # BooleanVar comme LIBELLÉ de la case (« 0 »/« 1 » visible à
            # côté du carré) — la case avait donc l'air d'une étiquette
            # figée plutôt que d'un contrôle cliquable. Seul `variable`
            # pilote l'état coché/décoché ; pas de texte affiché.
            chk_inc = ttk.Checkbutton(grid, variable=var_inc,
                                      style="Panel.TCheckbutton")
            chk_inc.grid(row=r, column=9, sticky="w", padx=2, pady=1)
            chk_inc.configure(state="disabled")
            Tooltip(chk_inc, _tip_incertain)
            var_inc.trace_add("write", lambda *a, gr=g: self._on_incertain_changed(gr))

            self._rows[g] = {"sain": var_sain, "alt": var_alt,
                             "comp": var_comp, "entry": ent, "combo": cmb,
                             "alt_lbl": lbl_alt, "inc": var_inc,
                             "chk_inc": chk_inc, "com": var_com,
                             "com_entry": com, "diam": var_diam,
                             "diam_entry": ent_diam, "ep": var_ep,
                             "ep_entry": ent_ep, "prec": lbl_prec}
            self._entries_order.append(ent)

            var_sain.trace_add(
                "write", lambda *a, gr=g: self._on_sain_write(gr))
            ent.bind("<FocusIn>", lambda e, gr=g: self._on_focus_in(gr))
            ent.bind("<FocusOut>", lambda e, gr=g: self._on_focus_out(gr))
            # Navigation verticale rapide (saisie au kilomètre).
            row_idx = r - 1
            ent.bind("<Return>",
                     lambda e, gr=g, i=row_idx: self._valider_et_suivre(gr, i))
            lbl_prec.bind("<Button-1>", lambda e, gr=g: self.confirmer(gr))
            ent.bind("<Down>", lambda e, i=row_idx: self._focus_entry(i + 1))
            ent.bind("<Up>", lambda e, i=row_idx: self._focus_entry(i - 1))
            cmb.bind("<<ComboboxSelected>>",
                     lambda e, gr=g: self._on_comp_changed(gr))
            var_com.trace_add(
                "write", lambda *a, gr=g: self._on_com_write(gr))
            com.bind("<FocusIn>", lambda e, gr=g: self._on_com_focus_in(gr))
            com.bind("<FocusOut>", lambda e, gr=g: self._on_com_focus_out(gr))
            # Même navigation verticale que « Bois sain », dans la colonne
            # Commentaire (cf. `pane_degradations` pour la même correction).
            self._com_entries_order.append(com)
            com.bind("<Return>",
                     lambda e, i=row_idx: self._focus_com_entry(i + 1))
            com.bind("<Down>",
                     lambda e, i=row_idx: self._focus_com_entry(i + 1))
            com.bind("<Up>",
                     lambda e, i=row_idx: self._focus_com_entry(i - 1))
            var_diam.trace_add(
                "write", lambda *a, gr=g: self._on_diam_write(gr))
            ent_diam.bind("<FocusIn>", lambda e, gr=g: self._on_diam_focus_in(gr))
            ent_diam.bind("<FocusOut>", lambda e, gr=g: self._on_diam_focus_out(gr))
            # Même navigation verticale, dans la colonne Ø local.
            self._diam_entries_order.append(ent_diam)
            ent_diam.bind("<Return>",
                          lambda e, i=row_idx: self._focus_diam_entry(i + 1))
            ent_diam.bind("<Down>",
                          lambda e, i=row_idx: self._focus_diam_entry(i + 1))
            ent_diam.bind("<Up>",
                          lambda e, i=row_idx: self._focus_diam_entry(i - 1))
            var_ep.trace_add(
                "write", lambda *a, gr=g: self._on_ep_write(gr))
            ent_ep.bind("<FocusIn>", lambda e, gr=g: self._on_ep_focus_in(gr))
            ent_ep.bind("<FocusOut>", lambda e, gr=g: self._on_ep_focus_out(gr))
            self._ep_entries_order.append(ent_ep)
            ent_ep.bind("<Return>",
                        lambda e, i=row_idx: self._focus_ep_entry(i + 1))
            ent_ep.bind("<Down>",
                        lambda e, i=row_idx: self._focus_ep_entry(i + 1))
            ent_ep.bind("<Up>",
                        lambda e, i=row_idx: self._focus_ep_entry(i - 1))
            # Détail (redirection de grade) via double-clic sur les
            # libellés non éditables — l'Entry garde le double-clic natif
            # (sélection de mot).
            _tip = _("Double-cliquez pour le détail (commentaire, grade)")
            for w in (lbl_dir, lbl_gr):
                w.bind("<Double-1>", lambda e, gr=g: self._open_dialog(gr))
                Tooltip(w, _tip)

        grid.columnconfigure(8, weight=1)  # la colonne Commentaire s'étire

        # Bandeau du garde-fou fusion : créé non packé, montré/caché par
        # `refresh_fusion_warnings` quand une direction est écrêtée.
        self._lbl_fusion = ttk.Label(
            parent, text=FUSION_WARN_TEXT, style="Panel.TLabel",
            foreground=COLOR_WARN, wraplength=420, justify="left")

        # Rappel du relevé précédent (créé non packé, cf.
        # `refresh_precedent`).
        self._lbl_prec_info = ttk.Label(
            parent, text="", style="Muted.TLabel", wraplength=420,
            justify="left")

        self._aide = AideRepliable(
            parent,
            _("Laissez vide une direction non sondée. Effacer supprime le sondage "
              "(commentaire, compartimentation et Ø local compris). "
              "Double-cliquez pour le détail."),
            _("Ø sur écorce : diamètre mesuré au ruban SUR l'écorce, à CETTE "
              "direction (un tronc n'est jamais parfaitement cylindrique). "
              "Laissez vide pour utiliser le diamètre général de l'onglet "
              "Identification."),
            _("Ép. écorce : épaisseur d'écorce propre à cette direction "
              "(vide = épaisseur générale). La modifier conserve le Ø sur "
              "écorce mesuré : c'est le bois sous l'écorce qui est recalculé."),
            _("Case « Douteux (~) » : marque un sondage incertain (angle de "
              "mèche, pression, accès difficile…). La valeur reste comptée "
              "dans le diagnostic, mais est préfixée « ~ » dans les exports "
              "(PDF, XLSX, CSV) pour signaler la mesure comme moins fiable."),
            wraplength=420,
        )
        self._aide.pack(anchor="w", pady=(8, 0))

    # --- Navigation ---------------------------------------------------

    def _focus_entry(self, i: int) -> str:
        """Place le focus sur la case de saisie de la ligne `i` (bornée)
        et sélectionne son contenu pour réécriture immédiate."""
        if 0 <= i < len(self._entries_order):
            e = self._entries_order[i]
            e.focus_set()
            e.select_range(0, "end")
        return "break"

    def _focus_com_entry(self, i: int) -> str:
        """Même chose que `_focus_entry`, pour la colonne Commentaire."""
        if 0 <= i < len(self._com_entries_order):
            e = self._com_entries_order[i]
            e.focus_set()
            e.select_range(0, "end")
        return "break"

    def _focus_ep_entry(self, i: int) -> str:
        """Même chose que `_focus_entry`, pour la colonne Ép. écorce."""
        if 0 <= i < len(self._ep_entries_order):
            e = self._ep_entries_order[i]
            e.focus_set()
            e.select_range(0, "end")
        return "break"

    def _focus_diam_entry(self, i: int) -> str:
        """Même chose que `_focus_entry`, pour la colonne Ø local."""
        if 0 <= i < len(self._diam_entries_order):
            e = self._diam_entries_order[i]
            e.focus_set()
            e.select_range(0, "end")
        return "break"

    # --- Refresh ------------------------------------------------------

    def refresh_unit(self) -> None:
        """Ré-applique l'unité d'angle (grades/degrés) : en-tête et
        libellés de la colonne d'angle."""
        self._lbl_head_angle.configure(text=angle_head())
        for g, lbl in self._lbls_gr.items():
            lbl.configure(text=angle_units.fmt(g))

    def refresh(self) -> None:
        """Recharge la grille depuis l'arbre courant. Suspend la synchro
        pour ne pas re-muter le modèle pendant qu'on écrit les vars."""
        b = self._host._current_brin()
        R = b.rayon_tronc_cm if b else 0.0
        # Écho du brin courant (cépée seulement → label non vide).
        label = b.label if b else ""
        if label:
            self._brin_title.configure(text=_("▸ Saisie du brin {label}").format(label=label))
            self._brin_title.pack(anchor="w", pady=(0, 6),
                                  before=self._intro)
        else:
            self._brin_title.pack_forget()
        # Rappel « rayon d'abord » tant que R<=0 (placé en tête, au-dessus
        # de la grille). Régler le rayon (onglet Identification) déclenche
        # `_refresh_sondages_table` → ce refresh → le bandeau disparaît.
        if R > 0:
            self._lbl_no_radius.pack_forget()
        else:
            self._lbl_no_radius.pack(anchor="w", pady=(0, 8),
                                     before=self._grid)
        by_grade: Dict[int, Sondage] = {}
        if b:
            for sd in b.sondages:
                by_grade[sd.grade] = sd
        self._suspend = True
        try:
            for g, row in self._rows.items():
                s: Optional[Sondage] = by_grade.get(g)
                row["entry"].configure(style=(
                    "AConfirmer.TEntry" if s is not None and s.a_confirmer
                    else "TEntry"))
                # Ø local : indépendant du sondage, toujours actif.
                d = b.diametre_local_sur_ecorce(g) if b else 0.0
                row["diam"].set(f"{d:g}" if d else "")
                e_loc = b.epaisseurs_ecorce_locales.get(g) if b else None
                row["ep"].set("" if e_loc is None else f"{e_loc:g}")
                if s is None:
                    row["sain"].set("")
                    row["alt"].set("—")
                    row["comp"].set(compart_label(COMPART_NR))
                    row["combo"].configure(state="disabled")
                    row["com"].set("")
                    row["com_entry"].configure(state="disabled")
                    row["inc"].set(False)
                    row["chk_inc"].configure(state="disabled")
                else:
                    row["sain"].set(f"{s.bois_sain_cm:g}")
                    row["alt"].set(f"{s.bois_altere_cm:g}" if R > 0 else "—")
                    comp = compart_label(
                        s.compartimentation
                        if s.compartimentation in _COMPART_FR else COMPART_NR)
                    row["comp"].set(comp)
                    row["combo"].configure(state="readonly")
                    row["com"].set(s.commentaire)
                    row["com_entry"].configure(state="normal")
                    row["inc"].set(s.incertain)
                    row["chk_inc"].configure(state="normal")
        finally:
            self._suspend = False
        self.refresh_precedent()

    def refresh_precedent(self) -> None:
        """Colonne « Préc. / écart » et rappel du relevé précédent, montrés
        seulement si le brin courant a un historique. Lecture seule."""
        a = self._host._current_arbre()
        b = self._host._current_brin()
        prec = precedent(a, b) if a is not None and b is not None else None
        widgets = [self._lbl_head_prec] + [r["prec"]
                                           for r in self._rows.values()]
        if prec is None or b is None:
            for w in widgets:
                w.grid_remove()
            self._lbl_prec_info.pack_forget()
            return
        for w in widgets:
            w.grid()
        anciens = {s.grade: s for s in prec.brin.sondages}
        for g, row in self._rows.items():
            texte, couleur = self._texte_precedent(
                prec, anciens.get(g), self._find_sondage(b, g))
            row["prec"].configure(text=texte, foreground=couleur)
        diametre = 2.0 * (prec.brin.rayon_tronc_cm
                          + prec.brin.epaisseur_ecorce_cm)
        info = _("Relevé précédent : {date} — Ø sur écorce {d:g} cm "
                 "(à re-mesurer).").format(date=prec.date, d=diametre)
        if any(s.a_confirmer for s in b.sondages):
            info += " " + _("Valeurs grisées : retapez-les, ou validez avec "
                            "Entrée ou un clic sur « à confirmer ».")
        if prec.hauteurs:
            info += " " + _("⚠ Hauteur de sondage différente ({a:g} cm "
                            "au lieu de {b:g} cm) : pas de comparaison.").format(
                                a=prec.hauteurs[1], b=prec.hauteurs[0])
        self._lbl_prec_info.configure(text=info)
        self._lbl_prec_info.pack(anchor="w", pady=(0, 8), before=self._grid)

    @staticmethod
    def _texte_precedent(prec: Precedent, ancien: Optional[Sondage],
                         courant: Optional[Sondage]) -> "tuple[str, str]":
        if ancien is None:
            return "—", ""
        texte = f"{ancien.bois_sain_cm:g}"
        if prec.hauteurs:
            return texte, ""
        if courant is None:
            return texte + " · " + _("à sonder"), ""
        if courant.a_confirmer:
            return texte + " · " + _("à confirmer"), COLOR_WARN
        ecart = courant.bois_altere_cm - ancien.bois_altere_cm
        if ecart > EPS_CM:
            return f"{texte} · ▲ +{ecart:.1f}", COLOR_WARN
        if ecart < -EPS_CM:
            return f"{texte} · ≈ −{-ecart:.1f}", COLOR_MUTED
        return f"{texte} · =", ""

    def refresh_fusion_warnings(self) -> None:
        """Garde-fou non bloquant : suffixe « ⚠ » (ambre) sur la colonne
        Altéré des directions sondées où altération + dégradation externe
        dépassent le rayon — la PRBS y est écrêtée à 0 par la fusion des
        deux zones (cf. `diagnostic.fusion_ecretee_par_grade`).

        Ne touche que des labels en lecture seule (jamais les Entry) :
        appelable à tout moment, y compris pendant la frappe — câblée sur
        `App._redraw_all` (debouncé) pour suivre aussi les éditions
        faites dans l'onglet Dégradations."""
        self.refresh_precedent()
        b = self._host._current_brin()
        flags = fusion_ecretee_par_grade(b) if b else [False] * 16
        any_ecrete = False
        for i, g in enumerate(GRADES):
            row = self._rows[g]
            ecrete = (flags[i] and b is not None
                      and self._find_sondage(b, g) is not None)
            any_ecrete = any_ecrete or ecrete
            # `var_alt` n'a pas de trace (colonne en lecture seule) : on
            # peut la réécrire sans précaution de réentrance.
            txt = row["alt"].get().replace(" ⚠", "")
            if ecrete:
                txt += " ⚠"
            row["alt"].set(txt)
            row["alt_lbl"].configure(
                foreground=COLOR_WARN if ecrete else "")
        # Bandeau explicatif sous la grille (le ⚠ seul ne dit pas quoi
        # corriger). `pack(before=…)` le garde au-dessus de l'aide.
        if any_ecrete:
            self._lbl_fusion.pack(anchor="w", pady=(8, 0),
                                  before=self._aide)
        else:
            self._lbl_fusion.pack_forget()

    # --- Modèle (helpers) ---------------------------------------------

    def _find_sondage(self, b: Brin, g: int) -> Optional[Sondage]:
        for s in b.sondages:
            if s.grade == g:
                return s
        return None

    def _get_or_create_sondage(self, b: Brin, g: int) -> Sondage:
        s = self._find_sondage(b, g)
        if s is not None:
            return s
        s = Sondage(numero=0, grade=g, bois_sain_cm=0.0, bois_altere_cm=0.0)
        b.sondages.append(s)
        b.sondages.sort(key=lambda x: x.grade)
        b.renumeroter_sondages()
        return s

    def _remove_sondage(self, b: Brin, g: int) -> None:
        before = len(b.sondages)
        b.sondages[:] = [s for s in b.sondages if s.grade != g]
        if len(b.sondages) != before:
            b.renumeroter_sondages()

    # --- Saisie live --------------------------------------------------

    def _on_sain_write(self, g: int) -> None:
        if self._suspend:
            return
        b = self._host._current_brin()
        if not b:
            return
        row = self._rows[g]
        raw = row["sain"].get().strip()
        R = b.rayon_tronc_cm

        if raw == "":
            # NE PAS supprimer le sondage ici : un champ vidé pendant la
            # frappe est souvent une étape transitoire (l'opérateur efface
            # pour retaper une valeur corrigée), pas une intention de
            # supprimer la direction. La suppression réelle (bois sain,
            # commentaire, compartimentation — le Ø local n'est PAS
            # concerné, il vit indépendamment du sondage) n'est décidée
            # qu'à la sortie du champ si celui-ci est TOUJOURS vide
            # (`_on_focus_out`).
            return

        try:
            sain = to_float(raw)
        except ValueError:
            return
        # Rayon LOCAL de la direction : celui du diamètre mesuré à cette
        # ligne s'il existe, sinon le rayon général du brin.
        r_loc = b.rayon_a_grade(g) if R > 0 else 0.0
        sain = max(0.0, min(sain, r_loc)) if R > 0 else max(0.0, sain)

        s = self._get_or_create_sondage(b, g)
        s.bois_sain_cm = sain
        if s.a_confirmer:           # retaper la valeur la confirme
            s.a_confirmer = False
            row["entry"].configure(style="TEntry")
        s.bois_altere_cm = max(0.0, r_loc - sain) if R > 0 else 0.0
        row["alt"].set(f"{s.bois_altere_cm:g}" if R > 0 else "—")
        if str(row["combo"].cget("state")) == "disabled":
            row["combo"].configure(state="readonly")
        if str(row["com_entry"].cget("state")) == "disabled":
            row["com_entry"].configure(state="normal")
        if str(row["chk_inc"].cget("state")) == "disabled":
            row["chk_inc"].configure(state="normal")
        self._host.on_sondages_changed()

    def confirmer(self, g: int) -> None:
        """Valide telle quelle la valeur reprise du relevé précédent."""
        b = self._host._current_brin()
        s = self._find_sondage(b, g) if b else None
        if s is None or not s.a_confirmer:
            return
        self._host.push_undo()
        s.a_confirmer = False
        self._rows[g]["entry"].configure(style="TEntry")
        self._host.on_sondages_changed()
        self.refresh_precedent()

    def _valider_et_suivre(self, g: int, ligne: int) -> str:
        self.confirmer(g)
        return self._focus_entry(ligne + 1)

    def _on_focus_in(self, g: int) -> None:
        # Snapshot pré-édition : empilé sur l'undo seulement si la valeur
        # change réellement d'ici le focus-out (évite les undo parasites
        # d'un simple aller-retour de focus).
        self._undo_snap = self._host.capture_undo_snapshot()
        self._focus_in_value = self._rows[g]["sain"].get()

    def _on_focus_out(self, g: int) -> None:
        b = self._host._current_brin()
        capped_to: Optional[float] = None
        row = self._rows[g]
        if b is not None and row["sain"].get().strip() == "":
            # Le champ est resté vide jusqu'à la sortie de la case (pas
            # juste une étape de retype, cf. `_on_sain_write`) : c'est ici
            # que la suppression de la direction est réellement décidée et
            # appliquée — bois sain, commentaire, compartimentation (le Ø
            # local n'est PAS concerné, il vit indépendamment du sondage :
            # cf. `_on_diam_write`). Si la ligne portait l'un de ces
            # éléments, la perte serait muette : on la signale.
            removed = self._find_sondage(b, g)
            if removed is not None:
                had_meta = (removed.commentaire.strip() != ""
                           or removed.compartimentation != COMPART_NR)
                self._remove_sondage(b, g)
                row["alt"].set("—")
                row["comp"].set(compart_label(COMPART_NR))
                row["combo"].configure(state="disabled")
                row["com"].set("")
                row["com_entry"].configure(state="disabled")
                row["inc"].set(False)
                row["chk_inc"].configure(state="disabled")
                self._host.on_sondages_changed()
                if self._undo_snap is not None:
                    self._host.push_undo_snapshot(self._undo_snap)
                if had_meta:
                    self._host.set_status(
                        f"Sondage {WIND_LABELS[g]} supprimé (avec son "
                        "commentaire / sa compartimentation) — "
                        "Ctrl+Z pour annuler.")
            self._undo_snap = None
            return
        # Normalise l'affichage à la valeur réellement stockée (clamp à R,
        # mise au format `:g`) — ex. "99" sur R=20 redevient "20". Le clamp
        # est appliqué dès la frappe (`_on_sain_write`) ; ici on détecte
        # qu'il a joué pour le SIGNALER (sinon le plafonnement est muet).
        if b is not None:
            s = self._find_sondage(b, g)
            if s is not None:
                R = b.rayon_tronc_cm
                r_loc = b.rayon_a_grade(g) if R > 0 else 0.0
                typed = self._rows[g]["sain"].get().strip()
                if R > 0 and typed:
                    try:
                        if to_float(typed) > r_loc:
                            capped_to = r_loc
                    except ValueError:
                        pass
                self._suspend = True
                try:
                    self._rows[g]["sain"].set(f"{s.bois_sain_cm:g}")
                finally:
                    self._suspend = False
        cur = self._rows[g]["sain"].get()
        if cur != self._focus_in_value:
            # PRBS retapée avec une autre valeur : le profil importé ne
            # décrit plus ce sondage (décidé ici, pas à la frappe, pour
            # qu'un retype de la même valeur le garde).
            s_fin = self._find_sondage(b, g) if b is not None else None
            if s_fin is not None:
                s_fin.oublier_profil()
        if self._undo_snap is not None and cur != self._focus_in_value:
            self._host.push_undo_snapshot(self._undo_snap)
        self._undo_snap = None
        if capped_to is not None:
            self._host.set_status(
                _("Bois sain limité au rayon ({r:g} cm) : la PRBS ne peut pas dépasser le rayon.").format(r=capped_to))

    def _on_incertain_changed(self, g: int) -> None:
        """Toggle du flag 'sondage incertain' sur la checkbox de la ligne."""
        if self._suspend:
            return
        b = self._host._current_brin()
        if not b:
            return
        s = self._find_sondage(b, g)
        if s is None:
            return
        new_val = bool(self._rows[g]["inc"].get())
        if new_val == s.incertain:
            return
        self._host.push_undo()
        s.incertain = new_val
        self._host.on_sondages_changed()

    def _on_comp_changed(self, g: int) -> None:
        b = self._host._current_brin()
        if not b:
            return
        s = self._find_sondage(b, g)
        if s is None:
            # Pas de sondage sur cette direction : la compartimentation n'a
            # pas de sens, on revient à la valeur neutre.
            self._suspend = True
            try:
                self._rows[g]["comp"].set(compart_label(COMPART_NR))
            finally:
                self._suspend = False
            return
        new = compart_from_label(self._rows[g]["comp"].get())
        if new == s.compartimentation:
            return
        self._host.push_undo()
        s.compartimentation = new
        self._host.on_sondages_changed()

    def _on_com_write(self, g: int) -> None:
        """Frappe dans le champ Commentaire : reporte sur le sondage. Pas
        de sondage sur la ligne → no-op (le champ est de toute façon
        désactivé). L'undo est géré au focus-in/out (texte libre)."""
        if self._suspend:
            return
        b = self._host._current_brin()
        if not b:
            return
        s = self._find_sondage(b, g)
        if s is None:
            return
        s.commentaire = self._rows[g]["com"].get()
        self._host.on_sondages_changed()

    def _on_com_focus_in(self, g: int) -> None:
        # Snapshot pré-édition, empilé au focus-out seulement si le texte a
        # changé (même mécanique que la case « bois sain », mais sur un
        # snapshot dédié pour ne pas brouiller celui de la saisie numérique).
        self._com_undo_snap = self._host.capture_undo_snapshot()
        self._com_focus_in_value = self._rows[g]["com"].get()

    def _on_com_focus_out(self, g: int) -> None:
        cur = self._rows[g]["com"].get()
        if self._com_undo_snap is not None and cur != self._com_focus_in_value:
            self._host.push_undo_snapshot(self._com_undo_snap)
        self._com_undo_snap = None

    def _on_diam_write(self, g: int) -> None:
        """Frappe dans le champ Ø local : diamètre sous écorce mesuré à
        CETTE direction, **indépendant de tout sondage** — utilisable même
        sans bois sain saisi sur la ligne (p. ex. pour capter un méplat
        entre deux sondages sans multiplier les mesures au résistographe).
        Vide = non renseigné, retombe sur le diamètre général du brin
        (`Brin.rayon_a_grade`).

        Réaligne le bois altéré du sondage éventuellement présent sur la
        ligne via `set_diametre_local` — **sans jamais retoucher sa PRBS**
        (`Bois sain`). Empêche en revanche un diamètre local trop petit
        QUAND un sondage existe sur la ligne : il ne peut jamais donner un
        rayon local inférieur à la PRBS déjà saisie (physiquement
        impossible) — la valeur appliquée au modèle est relevée au minimum
        valide (2 × bois sain), même principe que le plafonnement de
        « Bois sain » au rayon. Sans sondage sur la ligne, aucune
        contrainte (rien à violer). Le champ affiché n'est normalisé qu'au
        focus-out (`_on_diam_focus_out`), pour ne pas gêner la frappe d'un
        nombre à plusieurs chiffres."""
        if self._suspend:
            return
        b = self._host._current_brin()
        if not b:
            return
        row = self._rows[g]
        raw = row["diam"].get().strip()
        try:
            diam = to_float(raw) if raw else 0.0
        except ValueError:
            return
        R = b.rayon_tronc_cm
        s = self._find_sondage(b, g)
        opp = direction_opposee(g)
        s_opp = self._find_sondage(b, opp)
        if diam > 0 and R > 0 and s is not None:
            # Rayon local ≥ bois sain ⟺ Ø sur écorce ≥ 2 × sain + 2 × écorce.
            diam = max(diam, s.bois_sain_cm * 2.0 + 2.0 * b.ep_a_grade(g))
        if (diam > 0 and R > 0 and s_opp is not None
                and b.diametres_locaux.get(opp, 0.0) <= 0):
            # Le Ø vaut sur tout l'axe : la direction opposée (sans Ø local
            # propre) ne doit pas non plus manquer de bois.
            diam = max(diam, s_opp.bois_sain_cm * 2.0
                       + 2.0 * b.ep_a_grade(opp))
        b.set_diametre_local_sur_ecorce(g, diam)
        self._suspend = True
        try:
            for gr, sd in ((g, s), (opp, s_opp)):
                if sd is not None:
                    self._rows[gr]["alt"].set(
                        f"{sd.bois_altere_cm:g}" if R > 0 else "—")
        finally:
            self._suspend = False
        self._host.on_sondages_changed()

    def _on_diam_focus_in(self, g: int) -> None:
        # Même mécanique que `_on_com_focus_in`, snapshot dédié.
        self._diam_undo_snap = self._host.capture_undo_snapshot()
        self._diam_focus_in_value = self._rows[g]["diam"].get()

    def _on_diam_focus_out(self, g: int) -> None:
        b = self._host._current_brin()
        raised_to: Optional[float] = None
        too_small: Optional[float] = None
        # Normalise l'affichage à la valeur réellement stockée — ex. un Ø
        # local trop petit a été relevé au minimum valide dès la frappe
        # (`_on_diam_write`) ; ici on détecte que ça a joué pour le
        # SIGNALER (sinon le relèvement est muet), comme pour « Bois sain ».
        if b is not None:
            stored = b.diametre_local_sur_ecorce(g)
            typed = self._rows[g]["diam"].get().strip()
            if typed:
                try:
                    typed_v = to_float(typed)
                    if typed_v > 0 and typed_v <= 2.0 * b.ep_a_grade(g):
                        too_small = 2.0 * b.ep_a_grade(g)
                    elif typed_v < stored:
                        raised_to = stored
                except ValueError:
                    pass
            self._suspend = True
            try:
                self._rows[g]["diam"].set(f"{stored:g}" if stored else "")
            finally:
                self._suspend = False
        cur = self._rows[g]["diam"].get()
        if self._diam_undo_snap is not None and cur != self._diam_focus_in_value:
            self._host.push_undo_snapshot(self._diam_undo_snap)
        self._diam_undo_snap = None
        if too_small is not None:
            self._host.set_status(
                _("Ø sur écorce ignoré : il doit dépasser 2 × l'épaisseur "
                  "d'écorce ({d:g} cm).").format(d=too_small))
        if raised_to is not None:
            self._host.set_status(
                _("Ø local relevé à {d:g} cm : ne peut pas donner un rayon "
                  "local inférieur au bois sain déjà saisi.")
                .format(d=raised_to))

    def _on_ep_write(self, g: int) -> None:
        """Frappe dans Ép. écorce : épaisseur d'écorce LOCALE de la direction
        (vide = épaisseur générale). Le Ø sur écorce mesuré à cette direction
        est conservé (le bois sous l'écorce est recalculé). Une valeur
        inadmissible (plus de bois) est ignorée et signalée au focus-out."""
        if self._suspend:
            return
        b = self._host._current_brin()
        if not b:
            return
        row = self._rows[g]
        raw = row["ep"].get().strip()
        try:
            val: Optional[float] = to_float(raw) if raw else None
        except ValueError:
            return
        b.set_epaisseur_locale(g, val)
        s = self._find_sondage(b, g)
        if s is not None:
            self._suspend = True
            try:
                row["alt"].set(f"{s.bois_altere_cm:g}"
                               if b.rayon_tronc_cm > 0 else "—")
            finally:
                self._suspend = False
        self._host.on_sondages_changed()

    def _on_ep_focus_in(self, g: int) -> None:
        self._ep_undo_snap = self._host.capture_undo_snapshot()
        self._ep_focus_in_value = self._rows[g]["ep"].get()

    def _on_ep_focus_out(self, g: int) -> None:
        b = self._host._current_brin()
        refused = False
        if b is not None:
            stored = b.epaisseurs_ecorce_locales.get(g)
            typed = self._rows[g]["ep"].get().strip()
            if typed:
                try:
                    refused = (stored is None
                               or abs(to_float(typed) - stored) > 1e-9)
                except ValueError:
                    refused = True
            self._suspend = True
            try:
                self._rows[g]["ep"].set("" if stored is None else f"{stored:g}")
            finally:
                self._suspend = False
        cur = self._rows[g]["ep"].get()
        if self._ep_undo_snap is not None and cur != self._ep_focus_in_value:
            self._host.push_undo_snapshot(self._ep_undo_snap)
        self._ep_undo_snap = None
        if refused:
            self._host.set_status(
                _("Épaisseur d'écorce refusée : elle dépasserait le Ø mesuré "
                  "à cette direction (plus de bois sous l'écorce)."))

    # --- Détail (dialogue) --------------------------------------------

    def _open_dialog(self, g: int) -> str:
        """Double-clic sur une ligne : ouvre `edit_sondage` pour le détail
        (commentaire, redirection vers un autre grade). Crée le sondage si
        la direction est encore vide."""
        b = self._host._current_brin()
        if not b:
            return "break"
        s = self._find_sondage(b, g)
        created = s is None
        if s is None:
            s = Sondage(numero=len(b.sondages) + 1, grade=g,
                        bois_sain_cm=b.rayon_tronc_cm, bois_altere_cm=0.0)
        snap = self._host.capture_undo_snapshot()
        if edit_sondage(self, b, s):
            self._host.push_undo_snapshot(snap)
            if created:
                b.sondages.append(s)
            s.a_confirmer = False
            b.sondages.sort(key=lambda x: x.grade)
            b.renumeroter_sondages()
            self.refresh()
            self._host.on_sondages_changed()
        return "break"
