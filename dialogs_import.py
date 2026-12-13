"""Dialogue de vérification de l'import de sondages .rgp (étape 2).

Présentation seulement : toutes les règles (blocages, conversion) vivent
dans `import_sondages` (pur, testé sans affichage). Le dialogue renvoie la
saisie validée ; l'appelant (`FichierMixin.action_import_rgp`) l'applique
à la mission avec annulation possible.
"""

from __future__ import annotations

import tkinter as tk
from functools import partial
from tkinter import ttk
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from dialogs import _make_modal
from dialogs_shared import (
    find_grade_choice,
    grade_choices,
    parse_grade,
    to_float,
    validate_numeric,
)
from i18n import _
from import_rgp import UNITE_DEGRE, UNITE_GRADE, MesureTriee
from import_sondages import (
    LigneImport,
    ParametresArbre,
    arbres_importables,
    grouper,
    problemes_arbre,
    problemes_ligne,
    resume_segments,
)
from model import Chantier
from palette import COLOR_ACCENT, COLOR_MUTED, COLOR_PANEL, COLOR_WARN
from tooltip import Tooltip

ResultatImport = Tuple[List[LigneImport], Dict[str, ParametresArbre], str]

def _fmt(valeur: Optional[float]) -> str:
    return "" if valeur is None else f"{valeur:g}".replace(".", ",")


def _nombre(texte: str) -> Optional[float]:
    t = (texte or "").strip()
    if not t:
        return None
    try:
        return to_float(t)
    except ValueError:
        return None


def ask_import_rgp(parent: tk.Misc, triees: Sequence[MesureTriee],
                   chantier: Chantier,
                   erreurs_lecture: Sequence[str] = ()
                   ) -> Optional[ResultatImport]:
    """Fait compléter et vérifier l'import. Renvoie ``(lignes, paramètres
    par arbre, unité)`` si le technicien valide, `None` s'il annule."""
    dlg = tk.Toplevel(parent)
    dlg.title(_("Importer des sondages (.rgp)"))
    dlg.configure(bg=COLOR_PANEL)
    resultat: List[Optional[ResultatImport]] = [None]
    lignes = [LigneImport.depuis(t) for t in triees]
    params: Dict[str, ParametresArbre] = {}
    for num, ls in grouper(lignes).items():
        params[num] = ParametresArbre.depuis_lignes(ls)
    vcmd = (dlg.register(validate_numeric), "%P")

    # --- En-tête : consigne + unité (toujours demandée) -----------------
    ttk.Label(dlg, style="Panel.TLabel", wraplength=900, justify="left",
              text=_("Les champs lus dans les fichiers sont pré-remplis ; "
                     "vérifiez-les et complétez les cases vides. Seuls les "
                     "arbres sans aucun blocage sont importés.")
              ).pack(anchor="w", padx=12, pady=(12, 6))
    if erreurs_lecture:
        ttk.Label(dlg, style="Panel.TLabel", foreground=COLOR_WARN,
                  wraplength=900, justify="left",
                  text=_("Fichiers illisibles, ignorés :") + "\n"
                  + "\n".join(erreurs_lecture[:8])
                  ).pack(anchor="w", padx=12, pady=(0, 6))
    f_unite = ttk.Frame(dlg, style="Panel.TFrame")
    f_unite.pack(anchor="w", padx=12, pady=(0, 8))
    var_unite = tk.StringVar(value="")
    ttk.Label(f_unite, style="Panel.TLabel",
              text=_("Unité des directions écrites sans unité :")
              ).pack(side="left", padx=(0, 8))
    for val, lib in ((UNITE_DEGRE, _("degrés")), (UNITE_GRADE, _("grades"))):
        ttk.Radiobutton(f_unite, text=lib, value=val, variable=var_unite
                        ).pack(side="left", padx=(0, 8))

    def unite() -> Optional[str]:
        return var_unite.get() or None

    # --- Zone défilante : mesures puis arbres ---------------------------
    zone = ttk.Frame(dlg, style="Panel.TFrame")
    zone.pack(fill="both", expand=True, padx=12)
    canvas = tk.Canvas(zone, bg=COLOR_PANEL, highlightthickness=0,
                       width=1200, height=460)
    vsb = ttk.Scrollbar(zone, orient="vertical", command=canvas.yview)
    canvas.configure(yscrollcommand=vsb.set)
    vsb.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    inner = ttk.Frame(canvas, style="Panel.TFrame")
    canvas.create_window((0, 0), window=inner, anchor="nw")
    inner.bind("<Configure>",
               lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))

    def _molette(e: Any) -> None:
        canvas.yview_scroll(-1 if (e.num == 4 or e.delta > 0) else 1,
                            "units")
    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        dlg.bind(seq, _molette)

    ttk.Label(inner, text=_("Mesures"), style="Panel.TLabel",
              font=("TkDefaultFont", 10, "bold")
              ).grid(row=0, column=0, columnspan=8, sticky="w", pady=(0, 4))
    colonnes = (_("Importer"), _("Mesure"),
                _("Analyse (cm le long du forage)"), _("Direction saisie"),
                _("Direction retenue"), _("Hauteur (cm)"),
                _("Ø sur écorce (cm)"), _("État"))
    for c, titre in enumerate(colonnes):
        ttk.Label(inner, text=titre, style="Muted.TLabel"
                  ).grid(row=1, column=c, sticky="w", padx=(0, 8))

    choix_grades = [""] + grade_choices()
    widgets: List[Dict[str, Any]] = []
    suspend = [False]

    def _evt(fn: Callable[[LigneImport, Dict[str, Any]], None],
             li: LigneImport, w: Dict[str, Any], _e: object) -> None:
        fn(li, w)

    def _trace(fn: Callable[[LigneImport, Dict[str, Any]], None],
               li: LigneImport, w: Dict[str, Any], *_a: object) -> None:
        fn(li, w)

    def _on_importer_arbre(p: ParametresArbre, wa: Dict[str, Any]) -> None:
        p.importer = bool(wa["imp"].get())
        _rafraichir()

    def _on_diametre(p: ParametresArbre, wa: Dict[str, Any]) -> None:
        p.diametre_sur_ecorce_cm = _nombre(wa["d"].get())
        _rafraichir()

    def _on_essence(p: ParametresArbre, wa: Dict[str, Any]) -> None:
        p.essence = wa["ess"].get().strip()

    def _trace_arbre(fn: Callable[[ParametresArbre, Dict[str, Any]], None],
                     p: ParametresArbre, wa: Dict[str, Any],
                     *_a: object) -> None:
        fn(p, wa)

    def _trace_hauteur(num: str, wa: Dict[str, Any], *_a: object) -> None:
        _hauteur_commune(num, wa["h"].get())

    # --- Callbacks ---------------------------------------------------------
    def _on_inclus(li: LigneImport, w: Dict[str, Any]) -> None:
        li.incluse = bool(w["inc"].get())
        _rafraichir()

    def _on_nom(li: LigneImport, w: Dict[str, Any]) -> None:
        nouveau = w["nom"].get().strip()
        if nouveau and nouveau != li.nom:
            li.nom = nouveau
            if li.arbre not in params:
                params[li.arbre] = ParametresArbre.depuis_lignes(
                    grouper(lignes).get(li.arbre, []))
            _rafraichir()

    def _maj_direction(li: LigneImport, w: Dict[str, Any]) -> None:
        li.direction_saisie = _nombre(w["dir"].get())
        li.preselectionner_direction(unite())
        exact = li.grade
        suspend[0] = True
        try:
            w["grade"].set(find_grade_choice(choix_grades[1:], exact)
                           if exact is not None else "")
        finally:
            suspend[0] = False

    def _on_dir(li: LigneImport, w: Dict[str, Any]) -> None:
        _maj_direction(li, w)
        _rafraichir()

    def _on_grade(li: LigneImport, w: Dict[str, Any]) -> None:
        if suspend[0]:
            return
        v = w["grade"].get()
        li.grade = parse_grade(v) if v else None
        _rafraichir()

    def _on_h(li: LigneImport, w: Dict[str, Any]) -> None:
        li.hauteur_cm = _nombre(w["h"].get())
        _rafraichir()

    def _on_diam_ligne(li: LigneImport, w: Dict[str, Any]) -> None:
        d = _nombre(w["diam"].get())
        li.diametre_sur_ecorce_cm = d if d and d > 0 else None
        _rafraichir()

    def _on_unite(*_a: object) -> None:
        for li, w in zip(lignes, widgets):
            _maj_direction(li, w)
        _rafraichir()


    for r, li in enumerate(lignes, start=2):
        w: Dict[str, Any] = {}
        w["inc"] = tk.BooleanVar(value=li.incluse)
        ttk.Checkbutton(inner, variable=w["inc"], style="Panel.TCheckbutton",
                        command=partial(_on_inclus, li, w)
                        ).grid(row=r, column=0, sticky="w")
        w["nom"] = tk.StringVar(value=li.nom)
        e_nom = ttk.Entry(inner, textvariable=w["nom"], width=12)
        e_nom.grid(row=r, column=1, sticky="w", padx=(0, 8), pady=1)
        e_nom.bind("<FocusOut>", partial(_evt, _on_nom, li, w))
        resume = resume_segments(li.segments) or "—"
        lbl = ttk.Label(inner, style="Panel.TLabel", width=40,
                        text=resume if len(resume) <= 46
                        else resume[:44] + "…")
        lbl.grid(row=r, column=2, sticky="w", padx=(0, 8))
        Tooltip(lbl, resume)
        w["dir"] = tk.StringVar(value=_fmt(li.direction_saisie))
        f_dir = ttk.Frame(inner, style="Panel.TFrame")
        f_dir.grid(row=r, column=3, sticky="w", padx=(0, 8))
        ttk.Entry(f_dir, textvariable=w["dir"], width=6, validate="key",
                  validatecommand=vcmd).pack(side="left")
        if li.unite_propre:
            ttk.Label(f_dir, style="Muted.TLabel", text=" " + (
                _("gr") if li.unite_propre == UNITE_GRADE else "°")
                ).pack(side="left")
        w["dir"].trace_add("write", partial(_trace, _on_dir, li, w))
        w["grade"] = tk.StringVar(value=find_grade_choice(
            choix_grades[1:], li.grade) if li.grade is not None else "")
        cmb = ttk.Combobox(inner, textvariable=w["grade"], width=14,
                           values=choix_grades, state="readonly")
        cmb.grid(row=r, column=4, sticky="w", padx=(0, 8))
        cmb.bind("<<ComboboxSelected>>", partial(_evt, _on_grade, li, w))
        w["h"] = tk.StringVar(value=_fmt(li.hauteur_cm))
        ttk.Entry(inner, textvariable=w["h"], width=7, validate="key",
                  validatecommand=vcmd).grid(row=r, column=5, sticky="w",
                                             padx=(0, 8))
        w["h"].trace_add("write", partial(_trace, _on_h, li, w))
        w["diam"] = tk.StringVar(value=_fmt(li.diametre_sur_ecorce_cm))
        e_diam = ttk.Entry(inner, textvariable=w["diam"], width=7,
                           validate="key", validatecommand=vcmd)
        e_diam.grid(row=r, column=6, sticky="w", padx=(0, 8))
        Tooltip(e_diam, _("Diamètre mesuré dans l'axe de ce sondage : "
                          "devient le Ø local de sa direction."))
        w["diam"].trace_add("write", partial(_trace, _on_diam_ligne, li, w))
        w["etat"] = ttk.Label(inner, style="Panel.TLabel", width=40)
        w["etat"].grid(row=r, column=7, sticky="w")
        w["tip"] = Tooltip(w["etat"], "")
        widgets.append(w)

    r_arbres = len(lignes) + 3
    ttk.Separator(inner).grid(row=r_arbres - 1, column=0, columnspan=8,
                              sticky="ew", pady=8)
    ttk.Label(inner, text=_("Arbres"), style="Panel.TLabel",
              font=("TkDefaultFont", 10, "bold")
              ).grid(row=r_arbres, column=0, columnspan=8, sticky="w")
    f_arbres = ttk.Frame(inner, style="Panel.TFrame")
    f_arbres.grid(row=r_arbres + 1, column=0, columnspan=8, sticky="w")
    arbres_affiches: List[str] = []
    w_arbres: Dict[str, Dict[str, Any]] = {}

    # --- Pied ------------------------------------------------------------
    pied = ttk.Frame(dlg, style="Panel.TFrame", padding=12)
    pied.pack(fill="x")
    lbl_bilan = ttk.Label(pied, style="Panel.TLabel")
    lbl_bilan.pack(side="left")
    btn_ok = ttk.Button(pied, text=_("Importer"), style="Accent.TButton")
    btn_ok.pack(side="right")
    ttk.Button(pied, text=_("Annuler"), command=dlg.destroy
               ).pack(side="right", padx=(0, 8))

    # --- Rafraîchissement -----------------------------------------------
    def _construire_arbres() -> None:
        groupes0 = grouper(lignes)
        numeros = list(groupes0)
        if numeros == arbres_affiches:
            return
        for child in f_arbres.winfo_children():
            child.destroy()
        arbres_affiches[:] = numeros
        w_arbres.clear()
        for c, titre in enumerate((_("Importer"), _("Arbre"), _("Essence"),
                                   _("Ø général sur écorce (cm)"),
                                   _("Hauteur (cm)"), _("État"))):
            ttk.Label(f_arbres, text=titre, style="Muted.TLabel"
                      ).grid(row=0, column=c, sticky="w", padx=(0, 8))
        for r, num in enumerate(numeros, start=1):
            p = params.setdefault(
                num, ParametresArbre.depuis_lignes(groupes0.get(num, [])))
            wa: Dict[str, Any] = {}
            wa["imp"] = tk.BooleanVar(value=p.importer)
            ttk.Checkbutton(f_arbres, variable=wa["imp"],
                            style="Panel.TCheckbutton",
                            command=partial(_on_importer_arbre, p, wa)
                            ).grid(row=r, column=0, sticky="w")
            ttk.Label(f_arbres, text=f"n° {num}", style="Panel.TLabel"
                      ).grid(row=r, column=1, sticky="w", padx=(0, 8))
            wa["ess"] = tk.StringVar(value=p.essence)
            ttk.Entry(f_arbres, textvariable=wa["ess"], width=18
                      ).grid(row=r, column=2, sticky="w", padx=(0, 8))
            wa["ess"].trace_add("write", partial(_trace_arbre, _on_essence,
                                                 p, wa))
            wa["d"] = tk.StringVar(value=_fmt(p.diametre_sur_ecorce_cm))
            e_d = ttk.Entry(f_arbres, textvariable=wa["d"], width=8,
                            validate="key", validatecommand=vcmd)
            e_d.grid(row=r, column=3, sticky="w", padx=(0, 8))
            Tooltip(e_d, _("Médiane des Ø des sondages par défaut. Chaque "
                           "direction sondée garde son propre Ø local."))
            wa["d"].trace_add("write", partial(_trace_arbre, _on_diametre,
                                               p, wa))
            # Hauteur commune : remplit toutes les mesures de l'arbre.
            hs = {li.hauteur_cm for li in groupes0.get(num, [])}
            wa["h"] = tk.StringVar(
                value=_fmt(hs.pop()) if len(hs) == 1 else "")
            e_h = ttk.Entry(f_arbres, textvariable=wa["h"], width=7,
                            validate="key", validatecommand=vcmd)
            e_h.grid(row=r, column=4, sticky="w", padx=(0, 8))
            Tooltip(e_h, _("Hauteur commune : remplit la hauteur de toutes "
                           "les mesures de cet arbre."))
            wa["h"].trace_add("write", partial(_trace_hauteur, num, wa))
            wa["etat"] = ttk.Label(f_arbres, style="Panel.TLabel",
                                   wraplength=640, justify="left")
            wa["etat"].grid(row=r, column=5, sticky="w")
            w_arbres[num] = wa

    def _hauteur_commune(num: str, texte: str) -> None:
        for li, w in zip(lignes, widgets):
            if li.incluse and li.arbre == num:
                w["h"].set(texte)

    def _rafraichir() -> None:
        u = unite()
        for li, w in zip(lignes, widgets):
            probs = problemes_ligne(li, u)
            if not li.incluse:
                txt = li.triee.motif_exclusion or _("Non importée")
                col = COLOR_MUTED
            elif probs:
                txt, col = "▲ " + probs[0], COLOR_WARN
            else:
                txt, col = "✓ " + _("Prête"), COLOR_ACCENT
                note = li.note_diametre()
                if note:
                    txt += " · " + _("Ø mesuré par l'outil")
                ecart = li.ecart_arrondi(u)
                if ecart > 0:
                    txt += " · " + _("arrondi de {e} gr").format(
                        e=f"{ecart:g}".replace(".", ","))
            w["etat"].configure(text=txt if len(txt) <= 60
                                else txt[:58] + "…", foreground=col)
            w["tip"].text = "\n".join(
                probs + li.triee.avertissements
                + ([li.note_diametre()] if li.note_diametre() else [])
            ) or txt
        _construire_arbres()
        groupes = grouper(lignes)
        for num, wa in w_arbres.items():
            p = params[num]
            if not p.importer:
                wa["etat"].configure(text=_("Non importé"),
                                     foreground=COLOR_MUTED)
                continue
            bloq, avert = problemes_arbre(num, groupes.get(num, []), p, u,
                                          chantier)
            if bloq:
                wa["etat"].configure(
                    text="▲ " + bloq[0] + (f" (+{len(bloq) - 1})"
                                           if len(bloq) > 1 else ""),
                    foreground=COLOR_WARN)
            else:
                wa["etat"].configure(text="✓ " + " · ".join(avert),
                                     foreground=COLOR_ACCENT)
        ok, bloques = arbres_importables(lignes, params, u, chantier)
        n_mes = sum(len(groupes[n]) for n in ok)
        lbl_bilan.configure(text=_(
            "{n} arbre(s) prêt(s), {m} mesure(s) ; {b} arbre(s) bloqué(s)"
        ).format(n=len(ok), m=n_mes, b=len(bloques)))
        btn_ok.configure(state="normal" if ok and not bloques
                         else "disabled")

    var_unite.trace_add("write", _on_unite)

    def _valider(_e: object = None) -> None:
        u = unite()
        ok, bloques = arbres_importables(lignes, params, u, chantier)
        if not ok or bloques:
            return
        resultat[0] = (lignes, params, u or "")
        dlg.destroy()

    btn_ok.configure(command=_valider)
    dlg.bind("<Escape>", lambda _e: dlg.destroy())
    _rafraichir()
    _make_modal(dlg, parent)
    dlg.wait_window()
    return resultat[0]
