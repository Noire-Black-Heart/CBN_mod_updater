#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CDDA / CBN Mod Manager GUI & CLI entrypoint (Pure Python stdlib + Tkinter).
Supports English & Simplified Chinese hot-switching via mod_i18n.
"""

from __future__ import annotations

import argparse
import ctypes
import datetime
import os
import sys
import threading
from collections import defaultdict
from typing import Dict, List, Optional, Set, Tuple

APP_DIR = os.path.dirname(os.path.abspath(__file__))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import mod_core as core
import mod_i18n as i18n
from mod_i18n import tr


def launch_gui() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, ttk

    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

    class ModManagerApp(tk.Tk):
        def __init__(self) -> None:
            super().__init__()
            self.cfg = core.load_config()
            active_lang = i18n.set_language(self.cfg.get("language", ""))
            self.cfg["language"] = active_lang

            self.title(tr("app_title"))
            self.geometry("1460x900")
            self.minsize(1180, 720)

            self.snapshot: Optional[core.WorkspaceSnapshot] = None
            self.reg_mods: List[core.BNRegistryMod] = []
            self.reg_fetched_at: str = ""
            self._skipped_dirs: List[str] = []
            self._busy = False
            self._registry_busy = False

            # Tab 1: BN Registry
            self.bn_items: List[core.BNRegistryViewItem] = []
            self.bn_by_id: Dict[str, core.BNRegistryViewItem] = {}
            self.bn_checked_ids: Set[str] = set()
            self.bn_filter = tk.StringVar(value="all")
            self.bn_search_var = tk.StringVar(value="")
            self.bn_sort_col = "status"
            self.bn_sort_rev = False
            self.bn_col_headings: Dict[str, str] = {}

            # Tab 2: Local Symlink Manager
            self.local_items: List[core.LocalModItem] = []
            self.local_by_uid: Dict[str, core.LocalModItem] = {}
            self.local_checked_uids: Set[str] = set()
            self.local_filter = tk.StringVar(value="all")
            self.local_search_var = tk.StringVar(value="")
            self.local_sort_col = "status"
            self.local_sort_rev = False
            self.local_col_headings: Dict[str, str] = {}

            # Tab 3: Git Repo Manager
            self.git_items: List[core.GitRepoInfo] = []
            self.git_by_path: Dict[str, core.GitRepoInfo] = {}
            self.git_checked_paths: Set[str] = set()
            self.git_behind_map: Dict[str, int] = {}
            self.git_sort_col = "status"
            self.git_sort_rev = False
            self.git_col_headings: Dict[str, str] = {}
            self.var_git_url = tk.StringVar(value="")
            self.var_git_shallow = tk.BooleanVar(value=False)
            self.var_git_autolink = tk.BooleanVar(value=True)

            # Tab 4: Third-party Mod Diff
            self.mp_items: List[core.ComparisonItem] = []
            self.mp_by_id: Dict[str, core.ComparisonItem] = {}
            self.mp_checked_ids: Set[str] = set()
            self.mp_filter = tk.StringVar(value="all")
            self.mp_search_var = tk.StringVar(value="")
            self.mp_sort_col = "status"
            self.mp_sort_rev = False
            self.mp_col_headings: Dict[str, str] = {}

            # Tab 5: Built-in Overlap
            self.builtin_items: List[core.BuiltinOverlapItem] = []
            self.builtin_by_uid: Dict[str, core.BuiltinOverlapItem] = {}
            self.builtin_checked_uids: Set[str] = set()
            self.builtin_filter = tk.StringVar(value="all")
            self.builtin_search_var = tk.StringVar(value="")
            self.builtin_sort_col = "source"
            self.builtin_sort_rev = False
            self.builtin_col_headings: Dict[str, str] = {}

            # Settings variables
            self.var_modpack = tk.StringVar(value=self.cfg.get("modpack_dir", ""))
            self.var_repo = tk.StringVar(value=self.cfg.get("mod_repo_dir", ""))
            self.var_userdata = tk.StringVar(value=self.cfg.get("userdata_mods_dir", ""))
            self.var_game_dir = tk.StringVar(value=self.cfg.get("game_dir", ""))
            self.var_backup = tk.StringVar(value=self.cfg.get("backup_root_dir", ""))
            self.var_cache = tk.StringVar(value=self.cfg.get("cache_dir", ""))
            self.var_proxy = tk.StringVar(value=self.cfg.get("proxy_url", ""))
            self.var_lang_display = tk.StringVar(value=self._lang_code_to_display(active_lang))

            self.var_opt_repo = tk.BooleanVar(value=self.cfg.get("update_mod_repo", True))
            self.var_opt_ud = tk.BooleanVar(value=self.cfg.get("update_userdata_copies", True))
            self.var_opt_backup = tk.BooleanVar(value=self.cfg.get("create_backup", True))

            self._build_styles()
            self._build_ui()

            self.bn_search_var.trace_add("write", lambda *_: self._refresh_bn_tree())
            self.local_search_var.trace_add("write", lambda *_: self._refresh_local_tree())
            self.mp_search_var.trace_add("write", lambda *_: self._refresh_mp_tree())
            self.builtin_search_var.trace_add("write", lambda *_: self._refresh_builtin_tree())
            self.var_game_dir.trace_add("write", lambda *_: self._update_settings_previews())
            self.var_backup.trace_add("write", lambda *_: self._update_settings_previews())
            self.var_cache.trace_add("write", lambda *_: self._update_settings_previews())
            self._update_settings_previews()

            cached_mods, cached_at = core.load_cached_bn_registry(core.resolve_cache_dir(self.cfg))
            if cached_mods:
                self.reg_mods = cached_mods
                self.reg_fetched_at = cached_at
                self.lbl_bn_cache.configure(text=tr("bn_cached_at", time=cached_at, count=len(cached_mods)))

            self.after(150, self._startup_sequence)

        def _lang_code_to_display(self, code: str) -> str:
            for c, label in i18n.SUPPORTED_LANGUAGES:
                if c == code:
                    return label
            return i18n.SUPPORTED_LANGUAGES[0][1]

        def _display_to_lang_code(self, display: str) -> str:
            for c, label in i18n.SUPPORTED_LANGUAGES:
                if label == display:
                    return c
            return "zh"

        def _startup_sequence(self) -> None:
            if not self.var_repo.get().strip() and not self.var_userdata.get().strip():
                self.main_notebook.select(self.tab_settings)
                self._update_top_summary()
                self.lbl_status.configure(text=tr("welcome_status"))
                if not self.reg_mods:
                    self.start_fetch_bn_registry(silent=True)
                return
            self.start_scan(on_done=lambda: self.start_fetch_bn_registry(silent=True) if not self.reg_mods else None)

        def _build_styles(self) -> None:
            style = ttk.Style(self)
            try:
                style.theme_use("vista")
            except Exception:
                pass
            font_family = "Microsoft YaHei UI" if sys.platform == "win32" else "TkDefaultFont"
            style.configure("Treeview", rowheight=26, font=(font_family, 9))
            style.configure("Treeview.Heading", font=(font_family, 9, "bold"))
            style.configure("TButton", font=(font_family, 9))
            style.configure("TLabel", font=(font_family, 9))
            style.configure("TLabelframe.Label", font=(font_family, 9, "bold"))
            style.configure("Accent.TButton", font=(font_family, 9, "bold"))
            style.configure("TNotebook.Tab", font=(font_family, 9, "bold"), padding=(12, 4))

        def _build_ui(self) -> None:
            self.bn_col_headings.clear()
            self.local_col_headings.clear()
            self.git_col_headings.clear()
            self.mp_col_headings.clear()
            self.builtin_col_headings.clear()

            # --- 1. Top Slim Toolbar ---
            top_bar = ttk.Frame(self, padding=(10, 6, 10, 2))
            top_bar.pack(fill=tk.X)

            self.lbl_top_summary = ttk.Label(top_bar, text=tr("status_checking_dirs"), foreground="#333333")
            self.lbl_top_summary.pack(side=tk.LEFT)

            self.btn_scan = ttk.Button(
                top_bar, text=tr("btn_refresh_scan"), width=16,
                style="Accent.TButton", command=self.start_scan,
            )
            self.btn_scan.pack(side=tk.RIGHT, padx=(6, 0))

            ttk.Button(
                top_bar, text=tr("btn_open_settings"), width=14,
                command=lambda: self.main_notebook.select(self.tab_settings),
            ).pack(side=tk.RIGHT)

            self.cmb_lang = ttk.Combobox(
                top_bar,
                textvariable=self.var_lang_display,
                values=[label for _, label in i18n.SUPPORTED_LANGUAGES],
                state="readonly",
                width=18,
            )
            self.cmb_lang.pack(side=tk.RIGHT, padx=(4, 8))
            self.cmb_lang.bind("<<ComboboxSelected>>", self._on_language_changed)
            ttk.Label(top_bar, text="🌐").pack(side=tk.RIGHT)

            # --- 2. 6-Tab Main Notebook ---
            self.main_notebook = ttk.Notebook(self)
            self.main_notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=(4, 2))

            self.tab_bn = ttk.Frame(self.main_notebook)
            self.tab_local = ttk.Frame(self.main_notebook)
            self.tab_git = ttk.Frame(self.main_notebook)
            self.tab_mp = ttk.Frame(self.main_notebook)
            self.tab_builtin = ttk.Frame(self.main_notebook)
            self.tab_settings = ttk.Frame(self.main_notebook)

            self.main_notebook.add(self.tab_bn,       text=tr("tab_bn_plain"))
            self.main_notebook.add(self.tab_local,    text=tr("tab_local"))
            self.main_notebook.add(self.tab_git,      text=tr("tab_git_count", count=0))
            self.main_notebook.add(self.tab_mp,       text=tr("tab_mp"))
            self.main_notebook.add(self.tab_builtin,  text=tr("tab_builtin_count", count=0))
            self.main_notebook.add(self.tab_settings, text=tr("tab_settings"))

            self._build_bn_tab(self.tab_bn)
            self._build_local_tab(self.tab_local)
            self._build_git_tab(self.tab_git)
            self._build_modpack_tab(self.tab_mp)
            self._build_builtin_tab(self.tab_builtin)
            self._build_settings_tab(self.tab_settings)

            # --- 3. Bottom Status Bar ---
            status_bar = ttk.Frame(self, padding=(10, 2, 10, 6))
            status_bar.pack(fill=tk.X)
            self.lbl_status = ttk.Label(status_bar, text=tr("status_ready"), foreground="#444444")
            self.lbl_status.pack(side=tk.LEFT)
            self.progress = ttk.Progressbar(status_bar, mode="indeterminate", length=220)
            self.progress.pack(side=tk.RIGHT)

        def _on_language_changed(self, _event=None) -> None:
            if self._busy or self._registry_busy:
                self.var_lang_display.set(self._lang_code_to_display(i18n.get_language()))
                return
            new_code = self._display_to_lang_code(self.var_lang_display.get())
            if new_code == i18n.get_language():
                return
            i18n.set_language(new_code)
            self.cfg["language"] = new_code
            self._save_current_config()

            cur_tab_idx = 0
            try:
                cur_tab_idx = self.main_notebook.index(self.main_notebook.select())
            except Exception:
                cur_tab_idx = 0

            self.title(tr("app_title"))
            for child in list(self.winfo_children()):
                child.destroy()
            self._build_ui()
            self._update_settings_previews()
            self._update_top_summary()
            if self.reg_mods and self.reg_fetched_at:
                self.lbl_bn_cache.configure(text=tr("bn_cached_at", time=self.reg_fetched_at, count=len(self.reg_mods)))
            tabs = self.main_notebook.tabs()
            if 0 <= cur_tab_idx < len(tabs):
                self.main_notebook.select(tabs[cur_tab_idx])
            self.start_scan()

        # ==================== Tab 1: BN Official Mods ====================

        def _build_bn_tab(self, parent: ttk.Frame) -> None:
            top_bar = ttk.Frame(parent, padding=(6, 6, 6, 2))
            top_bar.pack(fill=tk.X)

            self.btn_fetch_bn = ttk.Button(
                top_bar, text=tr("bn_btn_fetch"),
                style="Accent.TButton", command=lambda: self.start_fetch_bn_registry(silent=False),
            )
            self.btn_fetch_bn.pack(side=tk.LEFT, padx=(0, 8))

            ttk.Button(
                top_bar, text=tr("bn_btn_web"),
                command=lambda: core.open_url(core.BN_MODS_WEB_URL),
            ).pack(side=tk.LEFT, padx=(0, 12))

            self.lbl_bn_cache = ttk.Label(top_bar, text=tr("bn_not_fetched"), foreground="#555555")
            self.lbl_bn_cache.pack(side=tk.LEFT)

            ttk.Entry(top_bar, textvariable=self.var_proxy, width=22).pack(side=tk.RIGHT)
            ttk.Label(top_bar, text=tr("bn_proxy_lbl")).pack(side=tk.RIGHT, padx=(8, 4))

            flt_bar = ttk.Frame(parent, padding=(6, 2))
            flt_bar.pack(fill=tk.X)

            self.bn_filter_buttons: Dict[str, ttk.Radiobutton] = {}
            bn_flts = [
                ("all", tr("bn_flt_all")),
                (core.BN_ST_UPDATE, core.get_bn_status_label(core.BN_ST_UPDATE)),
                (core.BN_ST_INSTALLED_OK, core.get_bn_status_label(core.BN_ST_INSTALLED_OK)),
                (core.BN_ST_REPO_OK, core.get_bn_status_label(core.BN_ST_REPO_OK)),
                (core.BN_ST_UNTRACKED, core.get_bn_status_label(core.BN_ST_UNTRACKED)),
                (core.BN_ST_AVAILABLE, core.get_bn_status_label(core.BN_ST_AVAILABLE)),
                (core.BN_ST_BUILTIN, core.get_bn_status_label(core.BN_ST_BUILTIN)),
                (core.BN_ST_GIT, core.get_bn_status_label(core.BN_ST_GIT)),
            ]
            for key, label in bn_flts:
                rb = ttk.Radiobutton(
                    flt_bar, text=label, value=key,
                    variable=self.bn_filter, command=self._refresh_bn_tree,
                )
                rb.pack(side=tk.LEFT, padx=(0, 8))
                self.bn_filter_buttons[key] = rb

            ttk.Entry(flt_bar, textvariable=self.bn_search_var, width=24).pack(side=tk.RIGHT)
            ttk.Label(flt_bar, text=tr("bn_search_lbl")).pack(side=tk.RIGHT, padx=(8, 4))

            sel_bar = ttk.Frame(parent, padding=(6, 2))
            sel_bar.pack(fill=tk.X)

            ttk.Button(sel_bar, text=tr("bn_btn_sel_upd"), command=lambda: self._select_bn_by_status({core.BN_ST_UPDATE})).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("bn_btn_sel_untracked"), command=lambda: self._select_bn_by_status({core.BN_ST_UNTRACKED}, additive=True)).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("btn_clear_checks"), command=self._clear_bn_selection).pack(side=tk.LEFT, padx=(0, 12))

            self.lbl_bn_checked = ttk.Label(sel_bar, text=tr("checked_count", count=0), foreground="#1565C0")
            self.lbl_bn_checked.pack(side=tk.LEFT)
            ttk.Label(sel_bar, text=tr("bn_hint"), foreground="#666666").pack(side=tk.RIGHT)

            paned = ttk.PanedWindow(parent, orient=tk.VERTICAL)
            paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)

            tree_frame = ttk.Frame(paned)
            cols = ("check", "status", "game_state", "name", "mod_id", "category", "version", "updated", "detail")
            self.bn_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="extended")

            specs = [
                ("check",      tr("col_check"),         42,  "center", False),
                ("status",     tr("col_online_status"), 115, "center", False),
                ("game_state", tr("col_game_state"),    95,  "center", False),
                ("name",       tr("col_name"),          220, "w",      True),
                ("mod_id",     tr("col_mod_id"),        155, "w",      True),
                ("category",   tr("col_category"),      95,  "center", False),
                ("version",    tr("col_online_ver"),    135, "center", False),
                ("updated",    tr("col_last_updated"),  95,  "center", False),
                ("detail",     tr("col_detail"),        280, "w",      True),
            ]
            for cid, head, w, anc, stretch in specs:
                self.bn_col_headings[cid] = head
                self.bn_tree.heading(cid, text=head, command=lambda c=cid: self._on_bn_heading_click(c))
                self.bn_tree.column(cid, width=w, anchor=anc, stretch=stretch)
            self._update_heading_arrows(self.bn_tree, self.bn_col_headings, self.bn_sort_col, self.bn_sort_rev)

            for st_key, (_, _, fg, bg) in core.BN_STATUS_META.items():
                self.bn_tree.tag_configure(st_key, foreground=fg, background=bg)

            vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.bn_tree.yview)
            hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.bn_tree.xview)
            self.bn_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
            self.bn_tree.grid(row=0, column=0, sticky="nsew")
            vsb.grid(row=0, column=1, sticky="ns")
            hsb.grid(row=1, column=0, sticky="ew")
            tree_frame.rowconfigure(0, weight=1)
            tree_frame.columnconfigure(0, weight=1)

            self.bn_tree.bind("<Button-1>", self._on_bn_tree_click)
            self.bn_tree.bind("<space>", self._on_bn_tree_space)
            self.bn_tree.bind("<<TreeviewSelect>>", self._on_bn_tree_select)
            self._bind_tree_context_menu(self.bn_tree, self._ctx_resolve_bn)
            paned.add(tree_frame, weight=3)

            nb = ttk.Notebook(paned)
            d_tab = ttk.Frame(nb, padding=6)
            d_bar = ttk.Frame(d_tab)
            d_bar.pack(fill=tk.X, pady=(0, 4))

            self.btn_bn_open_home = ttk.Button(d_bar, text=tr("bn_btn_open_home"), state="disabled", command=self._open_bn_homepage)
            self.btn_bn_open_home.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_bn_open_repo = ttk.Button(d_bar, text=tr("bn_btn_open_repo"), state="disabled", command=self._open_bn_repo)
            self.btn_bn_open_repo.pack(side=tk.LEFT, padx=(0, 6))

            self.txt_bn_detail = tk.Text(d_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#FAFAFA", relief="solid", borderwidth=1)
            dsb = ttk.Scrollbar(d_tab, orient="vertical", command=self.txt_bn_detail.yview)
            self.txt_bn_detail.configure(yscrollcommand=dsb.set)
            self.txt_bn_detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            dsb.pack(side=tk.RIGHT, fill=tk.Y)

            l_tab = ttk.Frame(nb, padding=6)
            self.txt_bn_log = tk.Text(l_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#1E1E1E", fg="#E0E0E0", relief="solid", borderwidth=1)
            lsb = ttk.Scrollbar(l_tab, orient="vertical", command=self.txt_bn_log.yview)
            self.txt_bn_log.configure(yscrollcommand=lsb.set)
            self.txt_bn_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            lsb.pack(side=tk.RIGHT, fill=tk.Y)

            self.bn_notebook = nb
            nb.add(d_tab, text=tr("bn_subtab_detail"))
            nb.add(l_tab, text=tr("bn_subtab_log"))
            paned.add(nb, weight=2)

            act = ttk.Frame(parent, padding=(6, 4))
            act.pack(fill=tk.X)

            ttk.Checkbutton(act, text=tr("bn_chk_backup"), variable=self.var_opt_backup, command=self._save_current_config).pack(side=tk.LEFT, padx=(0, 12))
            self.btn_bn_install = ttk.Button(act, text=tr("bn_btn_install"), style="Accent.TButton", command=lambda: self._on_bn_download_clicked(also_link=True))
            self.btn_bn_install.pack(side=tk.RIGHT, padx=(6, 0))
            self.btn_bn_repo_only = ttk.Button(act, text=tr("bn_btn_repo_only"), command=lambda: self._on_bn_download_clicked(also_link=False))
            self.btn_bn_repo_only.pack(side=tk.RIGHT, padx=(6, 0))
            ttk.Button(act, text=tr("btn_open_backup"), command=self._open_backup_dir).pack(side=tk.RIGHT, padx=(6, 0))

        # ==================== Tab 2: Local Symlink Manager ====================

        def _build_local_tab(self, parent: ttk.Frame) -> None:
            flt_bar = ttk.Frame(parent, padding=(6, 6, 6, 2))
            flt_bar.pack(fill=tk.X)

            self.local_filter_buttons: Dict[str, ttk.Radiobutton] = {}
            l_flts = [
                ("all", tr("local_flt_all")),
                ("installed", tr("local_flt_installed")),
                (core.LOCAL_ST_SYMLINK, core.get_local_status_label(core.LOCAL_ST_SYMLINK)),
                (core.LOCAL_ST_COPY, core.get_local_status_label(core.LOCAL_ST_COPY)),
                (core.LOCAL_ST_REPO_ONLY, core.get_local_status_label(core.LOCAL_ST_REPO_ONLY)),
                (core.LOCAL_ST_BROKEN, core.get_local_status_label(core.LOCAL_ST_BROKEN)),
            ]
            for key, label in l_flts:
                rb = ttk.Radiobutton(flt_bar, text=label, value=key, variable=self.local_filter, command=self._refresh_local_tree)
                rb.pack(side=tk.LEFT, padx=(0, 8))
                self.local_filter_buttons[key] = rb

            ttk.Entry(flt_bar, textvariable=self.local_search_var, width=24).pack(side=tk.RIGHT)
            ttk.Label(flt_bar, text=tr("local_search_lbl")).pack(side=tk.RIGHT, padx=(8, 4))

            sel_bar = ttk.Frame(parent, padding=(6, 2))
            sel_bar.pack(fill=tk.X)

            ttk.Button(sel_bar, text=tr("local_btn_sel_copy"), command=lambda: self._select_local_by_status({core.LOCAL_ST_COPY})).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("local_btn_sel_broken"), command=lambda: self._select_local_by_status({core.LOCAL_ST_BROKEN})).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("btn_clear_checks"), command=self._clear_local_selection).pack(side=tk.LEFT, padx=(0, 12))

            self.lbl_local_checked = ttk.Label(sel_bar, text=tr("checked_count", count=0), foreground="#1565C0")
            self.lbl_local_checked.pack(side=tk.LEFT)
            ttk.Label(sel_bar, text=tr("local_hint"), foreground="#2E7D32").pack(side=tk.RIGHT)

            paned = ttk.PanedWindow(parent, orient=tk.VERTICAL)
            paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)

            tree_frame = ttk.Frame(paned)
            cols = ("check", "status", "name", "mod_id", "origin", "install_mode", "version", "category", "note")
            self.local_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="extended")

            specs = [
                ("check",        tr("col_check"),        42,  "center", False),
                ("status",       tr("col_status"),       105, "center", False),
                ("name",         tr("col_name"),         220, "w",      True),
                ("mod_id",       tr("col_mod_id"),       160, "w",      True),
                ("origin",       tr("col_origin"),       165, "w",      False),
                ("install_mode", tr("col_install_mode"), 140, "center", False),
                ("version",      tr("col_version"),      110, "center", False),
                ("category",     tr("col_category"),     90,  "center", False),
                ("note",         tr("col_detail"),       260, "w",      True),
            ]
            for cid, head, w, anc, stretch in specs:
                self.local_col_headings[cid] = head
                self.local_tree.heading(cid, text=head, command=lambda c=cid: self._on_local_heading_click(c))
                self.local_tree.column(cid, width=w, anchor=anc, stretch=stretch)
            self._update_heading_arrows(self.local_tree, self.local_col_headings, self.local_sort_col, self.local_sort_rev)

            for st_key, (_, _, fg, bg) in core.LOCAL_STATUS_META.items():
                self.local_tree.tag_configure(st_key, foreground=fg, background=bg)

            vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.local_tree.yview)
            hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.local_tree.xview)
            self.local_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
            self.local_tree.grid(row=0, column=0, sticky="nsew")
            vsb.grid(row=0, column=1, sticky="ns")
            hsb.grid(row=1, column=0, sticky="ew")
            tree_frame.rowconfigure(0, weight=1)
            tree_frame.columnconfigure(0, weight=1)

            self.local_tree.bind("<Button-1>", self._on_local_tree_click)
            self.local_tree.bind("<space>", self._on_local_tree_space)
            self.local_tree.bind("<<TreeviewSelect>>", self._on_local_tree_select)
            self._bind_tree_context_menu(self.local_tree, self._ctx_resolve_local)
            paned.add(tree_frame, weight=3)

            nb = ttk.Notebook(paned)
            d_tab = ttk.Frame(nb, padding=6)
            d_bar = ttk.Frame(d_tab)
            d_bar.pack(fill=tk.X, pady=(0, 4))

            self.btn_local_open_repo = ttk.Button(d_bar, text=tr("local_btn_open_repo"), state="disabled", command=self._open_local_repo)
            self.btn_local_open_repo.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_local_open_ud = ttk.Button(d_bar, text=tr("local_btn_open_ud"), state="disabled", command=self._open_local_ud)
            self.btn_local_open_ud.pack(side=tk.LEFT, padx=(0, 6))

            self.txt_local_detail = tk.Text(d_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#FAFAFA", relief="solid", borderwidth=1)
            dsb = ttk.Scrollbar(d_tab, orient="vertical", command=self.txt_local_detail.yview)
            self.txt_local_detail.configure(yscrollcommand=dsb.set)
            self.txt_local_detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            dsb.pack(side=tk.RIGHT, fill=tk.Y)

            l_tab = ttk.Frame(nb, padding=6)
            self.txt_local_log = tk.Text(l_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#1E1E1E", fg="#E0E0E0", relief="solid", borderwidth=1)
            lsb = ttk.Scrollbar(l_tab, orient="vertical", command=self.txt_local_log.yview)
            self.txt_local_log.configure(yscrollcommand=lsb.set)
            self.txt_local_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            lsb.pack(side=tk.RIGHT, fill=tk.Y)

            self.local_notebook = nb
            nb.add(d_tab, text=tr("local_subtab_detail"))
            nb.add(l_tab, text=tr("local_subtab_log"))
            paned.add(nb, weight=2)

            act = ttk.Frame(parent, padding=(6, 4))
            act.pack(fill=tk.X)

            ttk.Checkbutton(act, text=tr("local_chk_backup"), variable=self.var_opt_backup, command=self._save_current_config).pack(side=tk.LEFT, padx=(0, 12))
            self.btn_local_install = ttk.Button(act, text=tr("local_btn_install"), style="Accent.TButton", command=self._on_local_install_clicked)
            self.btn_local_install.pack(side=tk.RIGHT, padx=(6, 0))
            self.btn_local_uninstall = ttk.Button(act, text=tr("local_btn_uninstall"), command=self._on_local_uninstall_clicked)
            self.btn_local_uninstall.pack(side=tk.RIGHT, padx=(6, 0))
            self.btn_local_convert = ttk.Button(act, text=tr("local_btn_convert"), command=self._on_local_convert_clicked)
            self.btn_local_convert.pack(side=tk.RIGHT, padx=(6, 0))
            ttk.Button(act, text=tr("btn_open_backup"), command=self._open_backup_dir).pack(side=tk.RIGHT, padx=(6, 0))

        # ==================== Tab 3: Git Repository Manager ====================

        def _build_git_tab(self, parent: ttk.Frame) -> None:
            clone_frame = ttk.LabelFrame(parent, text=tr("git_clone_frame"), padding=(8, 6))
            clone_frame.pack(fill=tk.X, padx=6, pady=(6, 4))

            row1 = ttk.Frame(clone_frame)
            row1.pack(fill=tk.X)
            ttk.Label(row1, text=tr("git_url_lbl")).pack(side=tk.LEFT)
            ent_url = ttk.Entry(row1, textvariable=self.var_git_url)
            ent_url.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(4, 8))
            ent_url.bind("<Return>", lambda _e: self._on_git_clone_clicked())

            self.btn_git_clone = ttk.Button(row1, text=tr("git_btn_clone"), style="Accent.TButton", command=self._on_git_clone_clicked)
            self.btn_git_clone.pack(side=tk.RIGHT)

            row2 = ttk.Frame(clone_frame)
            row2.pack(fill=tk.X, pady=(4, 0))
            ttk.Checkbutton(row2, text=tr("git_chk_autolink"), variable=self.var_git_autolink).pack(side=tk.LEFT, padx=(0, 16))
            ttk.Checkbutton(row2, text=tr("git_chk_shallow"), variable=self.var_git_shallow).pack(side=tk.LEFT, padx=(0, 16))
            ttk.Label(row2, text=tr("git_clone_hint"), foreground="#666666").pack(side=tk.RIGHT)

            tool_bar = ttk.Frame(parent, padding=(6, 2))
            tool_bar.pack(fill=tk.X)

            self.btn_git_pull_all = ttk.Button(tool_bar, text=tr("git_btn_pull_all"), style="Accent.TButton", command=lambda: self._on_git_pull_clicked(pull_all=True))
            self.btn_git_pull_all.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_git_check = ttk.Button(tool_bar, text=tr("git_btn_check"), command=self._on_git_check_clicked)
            self.btn_git_check.pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(tool_bar, text=tr("btn_select_all"), command=self._select_all_git).pack(side=tk.LEFT, padx=(6, 4))
            ttk.Button(tool_bar, text=tr("btn_clear_checks"), command=self._clear_git_selection).pack(side=tk.LEFT, padx=(0, 10))

            self.lbl_git_checked = ttk.Label(tool_bar, text=tr("checked_repos_count", count=0), foreground="#1565C0")
            self.lbl_git_checked.pack(side=tk.LEFT)
            ttk.Label(tool_bar, text=tr("git_hint"), foreground="#2E7D32").pack(side=tk.RIGHT)

            paned = ttk.PanedWindow(parent, orient=tk.VERTICAL)
            paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)

            tree_frame = ttk.Frame(paned)
            cols = ("check", "status", "name", "branch", "commit", "mods_cnt", "inst_cnt", "remote")
            self.git_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="extended")

            specs = [
                ("check",    tr("col_check"),      42,  "center", False),
                ("status",   tr("col_status"),     125, "center", False),
                ("name",     tr("col_git_name"),   260, "w",      True),
                ("branch",   tr("col_git_branch"), 85,  "center", False),
                ("commit",   tr("col_git_commit"), 175, "center", False),
                ("mods_cnt", tr("col_git_mods"),   95,  "center", False),
                ("inst_cnt", tr("col_git_inst"),   100, "center", False),
                ("remote",   tr("col_git_remote"), 340, "w",      True),
            ]
            for cid, head, w, anc, stretch in specs:
                self.git_col_headings[cid] = head
                self.git_tree.heading(cid, text=head, command=lambda c=cid: self._on_git_heading_click(c))
                self.git_tree.column(cid, width=w, anchor=anc, stretch=stretch)
            self._update_heading_arrows(self.git_tree, self.git_col_headings, self.git_sort_col, self.git_sort_rev)

            for st_key, (_, _, fg, bg) in core.GIT_STATUS_META.items():
                self.git_tree.tag_configure(st_key, foreground=fg, background=bg)

            vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.git_tree.yview)
            hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.git_tree.xview)
            self.git_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
            self.git_tree.grid(row=0, column=0, sticky="nsew")
            vsb.grid(row=0, column=1, sticky="ns")
            hsb.grid(row=1, column=0, sticky="ew")
            tree_frame.rowconfigure(0, weight=1)
            tree_frame.columnconfigure(0, weight=1)

            self.git_tree.bind("<Button-1>", self._on_git_tree_click)
            self.git_tree.bind("<space>", self._on_git_tree_space)
            self.git_tree.bind("<<TreeviewSelect>>", self._on_git_tree_select)
            self._bind_tree_context_menu(self.git_tree, self._ctx_resolve_git)
            paned.add(tree_frame, weight=3)

            nb = ttk.Notebook(paned)
            d_tab = ttk.Frame(nb, padding=6)
            d_bar = ttk.Frame(d_tab)
            d_bar.pack(fill=tk.X, pady=(0, 4))

            self.btn_git_open_web = ttk.Button(d_bar, text=tr("git_btn_open_web"), state="disabled", command=self._open_git_web)
            self.btn_git_open_web.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_git_open_dir = ttk.Button(d_bar, text=tr("git_btn_open_dir"), state="disabled", command=self._open_git_dir)
            self.btn_git_open_dir.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_git_exclude = ttk.Button(d_bar, text=tr("git_btn_exclude"), state="disabled", command=self._on_git_exclude_clicked)
            self.btn_git_exclude.pack(side=tk.LEFT, padx=(0, 6))

            self.txt_git_detail = tk.Text(d_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#FAFAFA", relief="solid", borderwidth=1)
            dsb = ttk.Scrollbar(d_tab, orient="vertical", command=self.txt_git_detail.yview)
            self.txt_git_detail.configure(yscrollcommand=dsb.set)
            self.txt_git_detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            dsb.pack(side=tk.RIGHT, fill=tk.Y)

            l_tab = ttk.Frame(nb, padding=6)
            self.txt_git_log = tk.Text(l_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#1E1E1E", fg="#E0E0E0", relief="solid", borderwidth=1)
            lsb = ttk.Scrollbar(l_tab, orient="vertical", command=self.txt_git_log.yview)
            self.txt_git_log.configure(yscrollcommand=lsb.set)
            self.txt_git_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            lsb.pack(side=tk.RIGHT, fill=tk.Y)

            self.git_notebook = nb
            nb.add(d_tab, text=tr("git_subtab_detail"))
            nb.add(l_tab, text=tr("git_subtab_log"))
            paned.add(nb, weight=2)

            act = ttk.Frame(parent, padding=(6, 4))
            act.pack(fill=tk.X)

            self.btn_git_pull_sel = ttk.Button(act, text=tr("git_btn_pull_sel"), command=lambda: self._on_git_pull_clicked(pull_all=False))
            self.btn_git_pull_sel.pack(side=tk.RIGHT, padx=(6, 0))
            self.btn_git_delete = ttk.Button(act, text=tr("git_btn_delete"), command=self._on_git_delete_clicked)
            self.btn_git_delete.pack(side=tk.RIGHT, padx=(6, 0))

        # ==================== Tab 4: Third-Party Mod Diff ====================

        def _build_modpack_tab(self, parent: ttk.Frame) -> None:
            flt_bar = ttk.Frame(parent, padding=(6, 6, 6, 2))
            flt_bar.pack(fill=tk.X)

            self.mp_filter_buttons: Dict[str, ttk.Radiobutton] = {}
            flts = [
                ("all", tr("bn_flt_all")),
                (core.STATUS_INSTALLED_UPDATE, core.get_status_label(core.STATUS_INSTALLED_UPDATE)),
                (core.STATUS_REPO_UPDATE, core.get_status_label(core.STATUS_REPO_UPDATE)),
                (core.STATUS_NEW_MOD, core.get_status_label(core.STATUS_NEW_MOD)),
                (core.STATUS_GIT_MANAGED, core.get_status_label(core.STATUS_GIT_MANAGED)),
                (core.STATUS_UP_TO_DATE, core.get_status_label(core.STATUS_UP_TO_DATE)),
            ]
            for key, label in flts:
                rb = ttk.Radiobutton(flt_bar, text=label, value=key, variable=self.mp_filter, command=self._refresh_mp_tree)
                rb.pack(side=tk.LEFT, padx=(0, 10))
                self.mp_filter_buttons[key] = rb

            ttk.Entry(flt_bar, textvariable=self.mp_search_var, width=24).pack(side=tk.RIGHT)
            ttk.Label(flt_bar, text=tr("mp_search_lbl")).pack(side=tk.RIGHT, padx=(10, 4))

            sel_bar = ttk.Frame(parent, padding=(6, 2))
            sel_bar.pack(fill=tk.X)

            ttk.Button(sel_bar, text=tr("mp_btn_sel_inst"), command=lambda: self._select_mp_by_status({core.STATUS_INSTALLED_UPDATE})).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("mp_btn_sel_all_upd"), command=lambda: self._select_mp_by_status({core.STATUS_INSTALLED_UPDATE, core.STATUS_REPO_UPDATE})).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("mp_btn_sel_new"), command=lambda: self._select_mp_by_status({core.STATUS_NEW_MOD}, additive=True)).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("btn_clear_checks"), command=self._clear_mp_selection).pack(side=tk.LEFT, padx=(0, 12))

            self.lbl_mp_checked = ttk.Label(sel_bar, text=tr("checked_count", count=0), foreground="#1565C0")
            self.lbl_mp_checked.pack(side=tk.LEFT)

            paned = ttk.PanedWindow(parent, orient=tk.VERTICAL)
            paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)

            tree_frame = ttk.Frame(paned)
            cols = ("check", "status", "name", "mod_id", "install_mode", "ver_cmp", "date_cmp", "diff_summary", "detail_note")
            self.mp_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="extended")

            specs = [
                ("check",        tr("col_check"),        42,  "center", False),
                ("status",       tr("col_status"),       115, "center", False),
                ("name",         tr("col_name"),         230, "w",      True),
                ("mod_id",       tr("col_mod_id"),       165, "w",      True),
                ("install_mode", tr("col_install_mode"), 135, "center", False),
                ("ver_cmp",      tr("col_ver_cmp_mp"),   145, "center", False),
                ("date_cmp",     tr("col_date_cmp_mp"),  165, "center", False),
                ("diff_summary", tr("col_diff"),         95,  "center", False),
                ("detail_note",  tr("col_detail"),       260, "w",      True),
            ]
            for cid, head, w, anc, stretch in specs:
                self.mp_col_headings[cid] = head
                self.mp_tree.heading(cid, text=head, command=lambda c=cid: self._on_mp_heading_click(c))
                self.mp_tree.column(cid, width=w, anchor=anc, stretch=stretch)
            self._update_heading_arrows(self.mp_tree, self.mp_col_headings, self.mp_sort_col, self.mp_sort_rev)

            for st_key, (_, _, fg, bg) in core.STATUS_META.items():
                self.mp_tree.tag_configure(st_key, foreground=fg, background=bg)

            vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.mp_tree.yview)
            hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.mp_tree.xview)
            self.mp_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
            self.mp_tree.grid(row=0, column=0, sticky="nsew")
            vsb.grid(row=0, column=1, sticky="ns")
            hsb.grid(row=1, column=0, sticky="ew")
            tree_frame.rowconfigure(0, weight=1)
            tree_frame.columnconfigure(0, weight=1)

            self.mp_tree.bind("<Button-1>", self._on_mp_tree_click)
            self.mp_tree.bind("<space>", self._on_mp_tree_space)
            self.mp_tree.bind("<<TreeviewSelect>>", self._on_mp_tree_select)
            self._bind_tree_context_menu(self.mp_tree, self._ctx_resolve_mp)
            paned.add(tree_frame, weight=3)

            nb = ttk.Notebook(paned)
            d_tab = ttk.Frame(nb, padding=6)
            d_bar = ttk.Frame(d_tab)
            d_bar.pack(fill=tk.X, pady=(0, 4))

            self.btn_open_mp = ttk.Button(d_bar, text=tr("mp_btn_open_mp"), state="disabled", command=self._open_selected_mp)
            self.btn_open_mp.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_open_repo = ttk.Button(d_bar, text=tr("mp_btn_open_repo"), state="disabled", command=self._open_selected_repo)
            self.btn_open_repo.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_open_ud = ttk.Button(d_bar, text=tr("mp_btn_open_ud"), state="disabled", command=self._open_selected_ud)
            self.btn_open_ud.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_open_mp_stock = ttk.Button(d_bar, text=tr("mp_btn_open_stock"), state="disabled", command=self._open_selected_mp_stock)
            self.btn_open_mp_stock.pack(side=tk.LEFT, padx=(0, 6))

            self.txt_mp_detail = tk.Text(d_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#FAFAFA", relief="solid", borderwidth=1)
            dsb = ttk.Scrollbar(d_tab, orient="vertical", command=self.txt_mp_detail.yview)
            self.txt_mp_detail.configure(yscrollcommand=dsb.set)
            self.txt_mp_detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            dsb.pack(side=tk.RIGHT, fill=tk.Y)

            l_tab = ttk.Frame(nb, padding=6)
            self.txt_mp_log = tk.Text(l_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#1E1E1E", fg="#E0E0E0", relief="solid", borderwidth=1)
            lsb = ttk.Scrollbar(l_tab, orient="vertical", command=self.txt_mp_log.yview)
            self.txt_mp_log.configure(yscrollcommand=lsb.set)
            self.txt_mp_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            lsb.pack(side=tk.RIGHT, fill=tk.Y)

            self.mp_notebook = nb
            nb.add(d_tab, text=tr("mp_subtab_detail"))
            nb.add(l_tab, text=tr("mp_subtab_log"))
            paned.add(nb, weight=2)

            act = ttk.Frame(parent, padding=(6, 4))
            act.pack(fill=tk.X)

            ttk.Checkbutton(act, text=tr("mp_chk_repo"), variable=self.var_opt_repo, command=self._save_current_config).pack(side=tk.LEFT, padx=(0, 12))
            ttk.Checkbutton(act, text=tr("mp_chk_ud"), variable=self.var_opt_ud, command=self._save_current_config).pack(side=tk.LEFT, padx=(0, 12))
            ttk.Checkbutton(act, text=tr("mp_chk_backup"), variable=self.var_opt_backup, command=self._save_current_config).pack(side=tk.LEFT, padx=(0, 12))

            self.btn_execute_mp = ttk.Button(act, text=tr("mp_btn_exec"), style="Accent.TButton", command=self._on_mp_execute_clicked)
            self.btn_execute_mp.pack(side=tk.RIGHT, padx=(6, 0))
            ttk.Button(act, text=tr("btn_open_backup"), command=self._open_backup_dir).pack(side=tk.RIGHT, padx=(6, 0))

        # ==================== Tab 5: Built-in Overlap ====================

        def _build_builtin_tab(self, parent: ttk.Frame) -> None:
            flt_bar = ttk.Frame(parent, padding=(6, 6, 6, 2))
            flt_bar.pack(fill=tk.X)

            self.builtin_filter_buttons: Dict[str, ttk.Radiobutton] = {}
            b_flts = [
                ("all", tr("bi_flt_all")),
                (core.SRC_USERDATA, core.get_builtin_src_label(core.SRC_USERDATA)),
                (core.SRC_MOD_REPO, core.get_builtin_src_label(core.SRC_MOD_REPO)),
                (core.SRC_MOD_REPO_GIT, core.get_builtin_src_label(core.SRC_MOD_REPO_GIT)),
                (core.SRC_MODPACK, core.get_builtin_src_label(core.SRC_MODPACK)),
            ]
            for key, label in b_flts:
                rb = ttk.Radiobutton(flt_bar, text=label, value=key, variable=self.builtin_filter, command=self._refresh_builtin_tree)
                rb.pack(side=tk.LEFT, padx=(0, 10))
                self.builtin_filter_buttons[key] = rb

            ttk.Entry(flt_bar, textvariable=self.builtin_search_var, width=24).pack(side=tk.RIGHT)
            ttk.Label(flt_bar, text=tr("mp_search_lbl")).pack(side=tk.RIGHT, padx=(10, 4))

            sel_bar = ttk.Frame(parent, padding=(6, 2))
            sel_bar.pack(fill=tk.X)

            ttk.Button(sel_bar, text=tr("bi_btn_sel_ud"), command=self._select_builtin_userdata).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("bi_btn_sel_safe"), command=self._select_builtin_all_safe).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(sel_bar, text=tr("btn_clear_checks"), command=self._clear_builtin_selection).pack(side=tk.LEFT, padx=(0, 12))

            self.lbl_builtin_checked = ttk.Label(sel_bar, text=tr("checked_count", count=0), foreground="#C62828")
            self.lbl_builtin_checked.pack(side=tk.LEFT)

            paned = ttk.PanedWindow(parent, orient=tk.VERTICAL)
            paned.pack(fill=tk.BOTH, expand=True, padx=6, pady=4)

            tree_frame = ttk.Frame(paned)
            cols = ("check", "source", "kind", "stock_state", "name", "mod_id", "ver_cmp", "date_cmp", "diff_summary", "note")
            self.builtin_tree = ttk.Treeview(tree_frame, columns=cols, show="headings", selectmode="extended")

            specs = [
                ("check",        tr("col_check"),          42,  "center", False),
                ("source",       tr("col_source"),         135, "center", False),
                ("kind",         tr("col_kind"),           145, "center", False),
                ("stock_state",  tr("col_stock_state"),    115, "center", False),
                ("name",         tr("col_name"),           200, "w",      True),
                ("mod_id",       tr("col_mod_id"),         150, "w",      True),
                ("ver_cmp",      tr("col_ver_cmp_stock"),  145, "center", False),
                ("date_cmp",     tr("col_date_cmp_stock"), 165, "center", False),
                ("diff_summary", tr("col_ext_vs_stock"),   95,  "center", False),
                ("note",         tr("col_advice"),         250, "w",      True),
            ]
            for cid, head, w, anc, stretch in specs:
                self.builtin_col_headings[cid] = head
                self.builtin_tree.heading(cid, text=head, command=lambda c=cid: self._on_builtin_heading_click(c))
                self.builtin_tree.column(cid, width=w, anchor=anc, stretch=stretch)
            self._update_heading_arrows(self.builtin_tree, self.builtin_col_headings, self.builtin_sort_col, self.builtin_sort_rev)

            for tag_key, (fg, bg) in core.BUILTIN_TAG_STYLES.items():
                self.builtin_tree.tag_configure(tag_key, foreground=fg, background=bg)

            vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.builtin_tree.yview)
            hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.builtin_tree.xview)
            self.builtin_tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
            self.builtin_tree.grid(row=0, column=0, sticky="nsew")
            vsb.grid(row=0, column=1, sticky="ns")
            hsb.grid(row=1, column=0, sticky="ew")
            tree_frame.rowconfigure(0, weight=1)
            tree_frame.columnconfigure(0, weight=1)

            self.builtin_tree.bind("<Button-1>", self._on_builtin_tree_click)
            self.builtin_tree.bind("<space>", self._on_builtin_tree_space)
            self.builtin_tree.bind("<<TreeviewSelect>>", self._on_builtin_tree_select)
            self._bind_tree_context_menu(self.builtin_tree, self._ctx_resolve_builtin)
            paned.add(tree_frame, weight=3)

            nb = ttk.Notebook(paned)
            d_tab = ttk.Frame(nb, padding=6)
            d_bar = ttk.Frame(d_tab)
            d_bar.pack(fill=tk.X, pady=(0, 4))

            self.btn_open_b_ext = ttk.Button(d_bar, text=tr("bi_btn_open_ext"), state="disabled", command=self._open_selected_b_ext)
            self.btn_open_b_ext.pack(side=tk.LEFT, padx=(0, 6))
            self.btn_open_b_stock = ttk.Button(d_bar, text=tr("bi_btn_open_stock"), state="disabled", command=self._open_selected_b_stock)
            self.btn_open_b_stock.pack(side=tk.LEFT, padx=(0, 6))

            self.txt_builtin_detail = tk.Text(d_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#FAFAFA", relief="solid", borderwidth=1)
            dsb = ttk.Scrollbar(d_tab, orient="vertical", command=self.txt_builtin_detail.yview)
            self.txt_builtin_detail.configure(yscrollcommand=dsb.set)
            self.txt_builtin_detail.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            dsb.pack(side=tk.RIGHT, fill=tk.Y)

            l_tab = ttk.Frame(nb, padding=6)
            self.txt_builtin_log = tk.Text(l_tab, height=8, wrap=tk.WORD, font=("Consolas", 9), state="disabled", bg="#1E1E1E", fg="#E0E0E0", relief="solid", borderwidth=1)
            lsb = ttk.Scrollbar(l_tab, orient="vertical", command=self.txt_builtin_log.yview)
            self.txt_builtin_log.configure(yscrollcommand=lsb.set)
            self.txt_builtin_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            lsb.pack(side=tk.RIGHT, fill=tk.Y)

            self.builtin_notebook = nb
            nb.add(d_tab, text=tr("bi_subtab_detail"))
            nb.add(l_tab, text=tr("bi_subtab_log"))
            paned.add(nb, weight=2)

            act = ttk.Frame(parent, padding=(6, 4))
            act.pack(fill=tk.X)

            ttk.Checkbutton(act, text=tr("bi_chk_backup"), variable=self.var_opt_backup, command=self._save_current_config).pack(side=tk.LEFT, padx=(0, 12))
            self.btn_cleanup = ttk.Button(act, text=tr("bi_btn_clean"), style="Accent.TButton", command=self._on_cleanup_clicked)
            self.btn_cleanup.pack(side=tk.RIGHT, padx=(6, 0))
            ttk.Button(act, text=tr("btn_open_backup"), command=self._open_backup_dir).pack(side=tk.RIGHT, padx=(6, 0))

        # ==================== Tab 6: Settings ====================

        def _build_settings_tab(self, parent: ttk.Frame) -> None:
            container = ttk.Frame(parent, padding=(18, 12))
            container.pack(fill=tk.BOTH, expand=True)

            lbl_w = 28 if i18n.get_language() == "en" else 24

            # 1. Core Directories
            core_frame = ttk.LabelFrame(container, text=tr("set_frame_core"), padding=(12, 10))
            core_frame.pack(fill=tk.X, pady=(0, 10))
            core_frame.columnconfigure(1, weight=1)

            ttk.Label(core_frame, text=tr("set_lbl_repo"), width=lbl_w, anchor="e").grid(row=0, column=0, sticky="e", pady=4)
            ttk.Entry(core_frame, textvariable=self.var_repo).grid(row=0, column=1, sticky="ew", padx=(4, 6), pady=4)
            ttk.Button(core_frame, text=tr("btn_browse"), width=11, command=lambda: self._browse_dir(self.var_repo, tr("set_dlg_repo"))).grid(row=0, column=2, pady=4)
            ttk.Button(core_frame, text=tr("btn_clear"), width=6, command=lambda: self._clear_dir(self.var_repo)).grid(row=0, column=3, padx=(4, 0), pady=4)
            ttk.Button(core_frame, text=tr("btn_open"), width=6, command=lambda: self._open_path_if_exists(self.var_repo.get())).grid(row=0, column=4, padx=(4, 0), pady=4)
            ttk.Label(core_frame, text=tr("set_desc_repo"), foreground="#666666").grid(row=1, column=1, columnspan=4, sticky="w", padx=(4, 0), pady=(0, 6))

            ttk.Label(core_frame, text=tr("set_lbl_ud"), width=lbl_w, anchor="e").grid(row=2, column=0, sticky="e", pady=4)
            ttk.Entry(core_frame, textvariable=self.var_userdata).grid(row=2, column=1, sticky="ew", padx=(4, 6), pady=4)
            ttk.Button(core_frame, text=tr("btn_browse"), width=11, command=lambda: self._browse_dir(self.var_userdata, tr("set_dlg_ud"))).grid(row=2, column=2, pady=4)
            ttk.Button(core_frame, text=tr("btn_clear"), width=6, command=lambda: self._clear_dir(self.var_userdata)).grid(row=2, column=3, padx=(4, 0), pady=4)
            ttk.Button(core_frame, text=tr("btn_open"), width=6, command=lambda: self._open_path_if_exists(self.var_userdata.get())).grid(row=2, column=4, padx=(4, 0), pady=4)
            ttk.Label(core_frame, text=tr("set_desc_ud"), foreground="#666666").grid(row=3, column=1, columnspan=4, sticky="w", padx=(4, 0), pady=(0, 6))

            ttk.Label(core_frame, text=tr("set_lbl_game"), width=lbl_w, anchor="e").grid(row=4, column=0, sticky="e", pady=4)
            ttk.Entry(core_frame, textvariable=self.var_game_dir).grid(row=4, column=1, sticky="ew", padx=(4, 6), pady=4)
            ttk.Button(core_frame, text=tr("set_btn_game_exe"), width=11, command=self._browse_game_exe).grid(row=4, column=2, pady=4)
            ttk.Button(core_frame, text=tr("btn_clear"), width=6, command=lambda: self._clear_dir(self.var_game_dir)).grid(row=4, column=3, padx=(4, 0), pady=4)
            ttk.Button(core_frame, text=tr("btn_open"), width=6, command=lambda: self._open_path_if_exists(self.var_game_dir.get())).grid(row=4, column=4, padx=(4, 0), pady=4)
            self.lbl_stock_preview = ttk.Label(core_frame, text=tr("set_desc_game_empty"), foreground="#666666")
            self.lbl_stock_preview.grid(row=5, column=1, columnspan=4, sticky="w", padx=(4, 0), pady=(0, 6))

            ttk.Label(core_frame, text=tr("set_lbl_mp"), width=lbl_w, anchor="e").grid(row=6, column=0, sticky="e", pady=4)
            ttk.Entry(core_frame, textvariable=self.var_modpack).grid(row=6, column=1, sticky="ew", padx=(4, 6), pady=4)
            ttk.Button(core_frame, text=tr("btn_browse"), width=11, command=lambda: self._browse_dir(self.var_modpack, tr("set_dlg_mp"))).grid(row=6, column=2, pady=4)
            ttk.Button(core_frame, text=tr("btn_clear"), width=6, command=lambda: self._clear_dir(self.var_modpack)).grid(row=6, column=3, padx=(4, 0), pady=4)
            ttk.Button(core_frame, text=tr("btn_open"), width=6, command=lambda: self._open_path_if_exists(self.var_modpack.get())).grid(row=6, column=4, padx=(4, 0), pady=4)
            ttk.Label(core_frame, text=tr("set_desc_mp"), foreground="#666666").grid(row=7, column=1, columnspan=4, sticky="w", padx=(4, 0), pady=(0, 6))

            ttk.Label(core_frame, text=tr("set_lbl_excluded"), width=lbl_w, anchor="e").grid(row=8, column=0, sticky="e", pady=4)
            self.lbl_excluded_preview = ttk.Label(core_frame, text="", foreground="#666666")
            self.lbl_excluded_preview.grid(row=8, column=1, sticky="w", padx=(4, 6), pady=4)
            self.btn_manage_excluded = ttk.Button(core_frame, text=tr("set_btn_excluded"), command=self._open_global_exclude_dialog)
            self.btn_manage_excluded.grid(row=8, column=2, columnspan=3, sticky="e", pady=4)

            # 2. Backup, Cache, Proxy & Language
            misc_frame = ttk.LabelFrame(container, text=tr("set_frame_misc"), padding=(12, 10))
            misc_frame.pack(fill=tk.X, pady=(0, 10))
            misc_frame.columnconfigure(1, weight=1)

            ttk.Label(misc_frame, text=tr("set_lbl_backup"), width=lbl_w, anchor="e").grid(row=0, column=0, sticky="e", pady=4)
            ttk.Entry(misc_frame, textvariable=self.var_backup).grid(row=0, column=1, sticky="ew", padx=(4, 6), pady=4)
            ttk.Button(misc_frame, text=tr("btn_browse"), width=11, command=lambda: self._browse_dir(self.var_backup, tr("set_dlg_backup"))).grid(row=0, column=2, pady=4)
            ttk.Button(misc_frame, text=tr("btn_clear"), width=6, command=lambda: self._clear_dir(self.var_backup)).grid(row=0, column=3, padx=(4, 0), pady=4)
            ttk.Button(misc_frame, text=tr("btn_open"), width=6, command=self._open_backup_dir).grid(row=0, column=4, padx=(4, 0), pady=4)
            self.lbl_backup_preview = ttk.Label(misc_frame, text="", foreground="#666666")
            self.lbl_backup_preview.grid(row=1, column=1, columnspan=4, sticky="w", padx=(4, 0), pady=(0, 6))

            ttk.Label(misc_frame, text=tr("set_lbl_cache"), width=lbl_w, anchor="e").grid(row=2, column=0, sticky="e", pady=4)
            ttk.Entry(misc_frame, textvariable=self.var_cache).grid(row=2, column=1, sticky="ew", padx=(4, 6), pady=4)
            ttk.Button(misc_frame, text=tr("btn_browse"), width=11, command=lambda: self._browse_dir(self.var_cache, tr("set_dlg_cache"))).grid(row=2, column=2, pady=4)
            ttk.Button(misc_frame, text=tr("btn_clear"), width=6, command=lambda: self._clear_dir(self.var_cache)).grid(row=2, column=3, padx=(4, 0), pady=4)
            ttk.Button(misc_frame, text=tr("btn_open"), width=6, command=self._open_cache_dir).grid(row=2, column=4, padx=(4, 0), pady=4)
            self.btn_clear_cache = ttk.Button(misc_frame, text=tr("set_btn_clear_cache"), width=13, command=self._on_clear_cache_clicked)
            self.btn_clear_cache.grid(row=2, column=5, padx=(6, 0), pady=4)
            self.lbl_cache_preview = ttk.Label(misc_frame, text="", foreground="#666666")
            self.lbl_cache_preview.grid(row=3, column=1, columnspan=5, sticky="w", padx=(4, 0), pady=(0, 6))

            ttk.Label(misc_frame, text=tr("set_lbl_proxy"), width=lbl_w, anchor="e").grid(row=4, column=0, sticky="e", pady=4)
            ttk.Entry(misc_frame, textvariable=self.var_proxy).grid(row=4, column=1, sticky="ew", padx=(4, 6), pady=4)
            ttk.Button(misc_frame, text=tr("btn_clear"), width=6, command=lambda: self._clear_dir(self.var_proxy)).grid(row=4, column=3, padx=(4, 0), pady=4)
            ttk.Label(misc_frame, text=tr("set_desc_proxy"), foreground="#666666").grid(row=5, column=1, columnspan=5, sticky="w", padx=(4, 0), pady=(0, 2))

            # 3. Preferences & Save
            pref_frame = ttk.LabelFrame(container, text=tr("set_frame_pref"), padding=(12, 8))
            pref_frame.pack(fill=tk.X, pady=(0, 10))

            ttk.Checkbutton(pref_frame, text=tr("set_pref_backup"), variable=self.var_opt_backup, command=self._save_current_config).pack(anchor="w", pady=2)
            ttk.Checkbutton(pref_frame, text=tr("set_pref_repo"), variable=self.var_opt_repo, command=self._save_current_config).pack(anchor="w", pady=2)
            ttk.Checkbutton(pref_frame, text=tr("set_pref_ud"), variable=self.var_opt_ud, command=self._save_current_config).pack(anchor="w", pady=2)

            btn_bar = ttk.Frame(container)
            btn_bar.pack(fill=tk.X, pady=(4, 0))
            self.btn_save_and_scan = ttk.Button(btn_bar, text=tr("set_btn_save_scan"), style="Accent.TButton", command=self._on_save_settings_and_scan)
            self.btn_save_and_scan.pack(side=tk.LEFT, padx=(0, 10))
            ttk.Label(btn_bar, text=tr("set_cfg_note"), foreground="#666666").pack(side=tk.LEFT)

        # ==================== Common Helpers ====================

        def _bind_tree_context_menu(self, tree: ttk.Treeview, resolver) -> None:
            handler = lambda e, t=tree, r=resolver: self._show_tree_context_menu(e, t, r)
            tree.bind("<Button-3>", handler)
            if sys.platform == "darwin":
                tree.bind("<Button-2>", handler)
                tree.bind("<Control-Button-1>", handler)

        def _first_existing_path(self, *paths: Optional[str]) -> str:
            for p in paths:
                if p and os.path.exists(p):
                    return p
            return ""

        def _resolve_bn_reg_for_mod_id(
            self, mod_id: str, registry_id: Optional[str] = None
        ) -> Optional[core.BNRegistryMod]:
            if registry_id:
                it = self.bn_by_id.get(registry_id)
                if it:
                    return it.reg
                for r in self.reg_mods:
                    if r.reg_id == registry_id:
                        return r
            nk = core.normalize_id_key(mod_id)
            if not nk:
                return None
            for it in self.bn_items:
                if core.normalize_id_key(it.reg.reg_id) == nk:
                    return it.reg
                if it.repo_entry and core.normalize_id_key(it.repo_entry.mod_id) == nk:
                    return it.reg
                if it.userdata_entry and core.normalize_id_key(it.userdata_entry.mod_id) == nk:
                    return it.reg
                for ge in it.repo_git_entries:
                    if core.normalize_id_key(ge.mod_id) == nk:
                        return it.reg
            for r in self.reg_mods:
                if core.normalize_id_key(r.reg_id) == nk:
                    return r
            return None

        def _resolve_git_web_url_for_entry(self, entry: Optional[core.ModEntry]) -> str:
            if not entry:
                return ""
            if entry.git_root:
                g = self.git_by_path.get(core.norm_path(entry.git_root))
                if g:
                    url = core.extract_github_url(g.web_url, g.remote_url)
                    if url:
                        return url
            target = entry.resolved_path or entry.path
            if target:
                for g in self.git_items:
                    if core.is_subpath(target, g.path):
                        url = core.extract_github_url(g.web_url, g.remote_url)
                        if url:
                            return url
            return ""

        def _ctx_resolve_bn(self, iid: str) -> Tuple[str, str, str]:
            it = self.bn_by_id.get(iid)
            if not it:
                return "", "", ""
            mod_site_url = core.get_bn_mod_page_url(it.reg.reg_id)
            github_url = core.extract_github_url(it.reg.homepage, it.reg.download_url)
            if not github_url:
                for ge in it.repo_git_entries:
                    github_url = self._resolve_git_web_url_for_entry(ge)
                    if github_url:
                        break
            local_path = self._first_existing_path(
                it.repo_entry.path if it.repo_entry else None,
                it.repo_git_entries[0].path if it.repo_git_entries else None,
                it.userdata_entry.path if it.userdata_entry else None,
                it.stock_entry.path if it.stock_entry else None,
            )
            return mod_site_url, github_url, local_path

        def _ctx_resolve_local(self, iid: str) -> Tuple[str, str, str]:
            it = self.local_by_uid.get(iid)
            if not it:
                return "", "", ""
            reg = self._resolve_bn_reg_for_mod_id(it.mod_id, it.registry_id)
            mod_site_url = core.get_bn_mod_page_url(reg.reg_id) if reg else ""
            github_url = (
                self._resolve_git_web_url_for_entry(it.repo_entry)
                or self._resolve_git_web_url_for_entry(it.userdata_entry)
                or (core.extract_github_url(reg.homepage, reg.download_url) if reg else "")
            )
            local_path = self._first_existing_path(
                it.repo_entry.path if it.repo_entry else None,
                it.userdata_entry.path if it.userdata_entry else None,
            )
            return mod_site_url, github_url, local_path

        def _ctx_resolve_git(self, iid: str) -> Tuple[str, str, str]:
            it = self.git_by_path.get(iid)
            if not it:
                return "", "", ""
            mod_site_url = ""
            if len(it.mods_in_repo) == 1:
                reg = self._resolve_bn_reg_for_mod_id(it.mods_in_repo[0].mod_id)
                if reg:
                    mod_site_url = core.get_bn_mod_page_url(reg.reg_id)
            github_url = core.extract_github_url(it.web_url, it.remote_url)
            local_path = self._first_existing_path(it.path)
            return mod_site_url, github_url, local_path

        def _ctx_resolve_mp(self, iid: str) -> Tuple[str, str, str]:
            it = self.mp_by_id.get(iid)
            if not it:
                return "", "", ""
            reg = self._resolve_bn_reg_for_mod_id(it.mod_id)
            mod_site_url = core.get_bn_mod_page_url(reg.reg_id) if reg else ""
            github_url = ""
            for ge in it.repo_git_entries:
                github_url = self._resolve_git_web_url_for_entry(ge)
                if github_url:
                    break
            if not github_url and reg:
                github_url = core.extract_github_url(reg.homepage, reg.download_url)
            local_path = self._first_existing_path(
                it.modpack.path if it.modpack else None,
                it.repo_entry.path if it.repo_entry else None,
                it.userdata_entry.path if it.userdata_entry else None,
            )
            return mod_site_url, github_url, local_path

        def _ctx_resolve_builtin(self, iid: str) -> Tuple[str, str, str]:
            it = self.builtin_by_uid.get(iid)
            if not it:
                return "", "", ""
            reg = self._resolve_bn_reg_for_mod_id(it.mod_id)
            mod_site_url = core.get_bn_mod_page_url(reg.reg_id) if reg else ""
            github_url = (
                self._resolve_git_web_url_for_entry(it.external)
                or (core.extract_github_url(reg.homepage, reg.download_url) if reg else "")
            )
            local_path = self._first_existing_path(
                it.external.path if it.external else None,
                it.stock.path if it.stock else None,
            )
            return mod_site_url, github_url, local_path

        def _show_tree_context_menu(self, event, tree: ttk.Treeview, resolver) -> None:
            iid = tree.identify_row(event.y)
            if not iid:
                return
            tree.selection_set(iid)
            tree.focus(iid)

            mod_site_url, github_url, local_path = resolver(iid)
            menu = tk.Menu(self, tearoff=0)
            menu.add_command(
                label=tr("ctx_open_bn_page"),
                state="normal" if mod_site_url else "disabled",
                command=lambda u=mod_site_url: core.open_url(u),
            )
            menu.add_command(
                label=tr("ctx_open_github"),
                state="normal" if github_url else "disabled",
                command=lambda u=github_url: core.open_url(u),
            )
            menu.add_separator()
            menu.add_command(
                label=tr("ctx_open_explorer"),
                state="normal" if local_path else "disabled",
                command=lambda p=local_path: core.open_in_explorer(p),
            )
            if tree is self.git_tree:
                git_item = self.git_by_path.get(iid)
                if git_item:
                    menu.add_separator()
                    menu.add_command(
                        label=tr("ctx_git_exclude"),
                        state="disabled" if self._busy else "normal",
                        command=lambda r=git_item: self._open_git_exclude_dialog(r),
                    )
            elif tree is self.local_tree:
                local_item = self.local_by_uid.get(iid)
                repo_dir = self.var_repo.get().strip()
                if local_item and local_item.repo_entry and repo_dir:
                    parent_rel = core.get_parent_repo_relpath_if_nested(local_item.repo_entry.path, repo_dir)
                    if parent_rel:
                        menu.add_separator()
                        menu.add_command(
                            label=tr("ctx_exclude_parent", folder=parent_rel),
                            state="disabled" if self._busy else "normal",
                            command=lambda rel=parent_rel: self._confirm_and_exclude_relpath(rel),
                        )
            try:
                menu.tk_popup(event.x_root, event.y_root)
            finally:
                menu.grab_release()

        def _update_heading_arrows(self, tree: ttk.Treeview, headings: Dict[str, str], active_col: str, rev: bool) -> None:
            arrow = " ▼" if rev else " ▲"
            for cid, base_text in headings.items():
                tree.heading(cid, text=f"{base_text}{arrow}" if cid == active_col else base_text)

        def _browse_dir(self, var: tk.StringVar, title: str) -> None:
            initial = var.get() if os.path.isdir(var.get()) else None
            chosen = filedialog.askdirectory(title=title, initialdir=initial)
            if chosen:
                var.set(os.path.normpath(chosen))
                self._save_current_config()
                self._update_top_summary()

        def _browse_game_exe(self) -> None:
            cur = self.var_game_dir.get().strip()
            initial = cur if os.path.isdir(cur) else None
            chosen = filedialog.askopenfilename(
                title=tr("set_dlg_game_exe"),
                initialdir=initial,
                filetypes=[("Cataclysm Executable", "cataclysm*.exe;*.exe"), ("All Files", "*.*")],
            )
            if chosen:
                self.var_game_dir.set(core.resolve_game_dir(chosen))
                self._save_current_config()
                self._update_settings_previews()
                self._update_top_summary()

        def _clear_dir(self, var: tk.StringVar) -> None:
            var.set("")
            self._save_current_config()
            self._update_settings_previews()
            self._update_top_summary()

        def _open_path_if_exists(self, path_val: str) -> None:
            p = (path_val or "").strip()
            if p and os.path.exists(p):
                core.open_in_explorer(p)
            else:
                messagebox.showinfo(tr("dlg_tip"), tr("msg_path_not_exist"))

        def _update_settings_previews(self) -> None:
            if not hasattr(self, "lbl_stock_preview"):
                return
            gd = self.var_game_dir.get().strip()
            if not gd:
                self.lbl_stock_preview.configure(text=tr("set_desc_game_empty"), foreground="#666666")
            else:
                stock_path = core.resolve_stock_mods_dir(gd)
                if stock_path and os.path.isdir(stock_path):
                    self.lbl_stock_preview.configure(text=tr("set_desc_game_ok", path=stock_path), foreground="#2E7D32")
                else:
                    self.lbl_stock_preview.configure(text=tr("set_desc_game_err", path=stock_path), foreground="#C62828")

            tmp_cfg = {"backup_root_dir": self.var_backup.get().strip(), "cache_dir": self.var_cache.get().strip()}
            self.lbl_backup_preview.configure(text=tr("set_prev_backup", path=core.resolve_backup_dir(tmp_cfg)))
            self.lbl_cache_preview.configure(text=tr("set_prev_cache", path=core.resolve_cache_dir(tmp_cfg)))

            if hasattr(self, "lbl_excluded_preview"):
                excl = core.dedupe_excluded_entries(
                    self.cfg.get("excluded_repo_dirs", []),
                    repo_dir=self.var_repo.get().strip(),
                )
                if not excl:
                    self.lbl_excluded_preview.configure(text=tr("set_excl_none"), foreground="#666666")
                else:
                    preview = ", ".join(excl[:3]) + (f" ... (+{len(excl) - 3})" if len(excl) > 3 else "")
                    self.lbl_excluded_preview.configure(
                        text=tr("set_excl_summary", count=len(excl), preview=preview),
                        foreground="#1565C0",
                    )

        def _update_top_summary(self) -> None:
            repo_ok = bool(self.var_repo.get().strip() and os.path.isdir(self.var_repo.get().strip()))
            ud_ok = bool(self.var_userdata.get().strip() and os.path.isdir(self.var_userdata.get().strip()))
            stock_dir = core.resolve_stock_mods_dir(self.var_game_dir.get().strip())
            stock_ok = bool(stock_dir and os.path.isdir(stock_dir))
            mp_ok = bool(self.var_modpack.get().strip() and os.path.isdir(self.var_modpack.get().strip()))

            parts = [
                f"{tr('top_repo')}: {tr('top_ok') if repo_ok else tr('top_unset_warn')}",
                f"{tr('top_install')}: {tr('top_ok') if ud_ok else tr('top_unset_warn')}",
                f"{tr('top_game')}: {tr('top_ok') if stock_ok else tr('top_unset')}",
                f"{tr('top_thirdparty')}: {tr('top_ok') if mp_ok else tr('top_empty')}",
            ]
            color = "#2E7D32" if (repo_ok and ud_ok) else "#E65100"
            self.lbl_top_summary.configure(text="   |   ".join(parts), foreground=color)

        def _save_current_config(self) -> None:
            self.cfg["modpack_dir"] = self.var_modpack.get().strip()
            self.cfg["mod_repo_dir"] = self.var_repo.get().strip()
            self.cfg["userdata_mods_dir"] = self.var_userdata.get().strip()
            self.cfg["game_dir"] = core.resolve_game_dir(self.var_game_dir.get().strip())
            self.cfg["backup_root_dir"] = self.var_backup.get().strip()
            self.cfg["cache_dir"] = self.var_cache.get().strip()
            self.cfg["proxy_url"] = self.var_proxy.get().strip()
            self.cfg["language"] = i18n.get_language()
            self.cfg["update_mod_repo"] = self.var_opt_repo.get()
            self.cfg["update_userdata_copies"] = self.var_opt_ud.get()
            self.cfg["create_backup"] = self.var_opt_backup.get()
            self.cfg["excluded_repo_dirs"] = core.dedupe_excluded_entries(
                self.cfg.get("excluded_repo_dirs", []),
                repo_dir=self.cfg["mod_repo_dir"],
            )
            core.save_config(self.cfg)

        def _on_save_settings_and_scan(self) -> None:
            self._save_current_config()
            self._update_settings_previews()
            self._update_top_summary()
            self.start_scan()

        def _open_backup_dir(self) -> None:
            self._save_current_config()
            bkp = core.resolve_backup_dir(self.cfg)
            os.makedirs(bkp, exist_ok=True)
            core.open_in_explorer(bkp)

        def _open_cache_dir(self) -> None:
            self._save_current_config()
            cdir = core.resolve_cache_dir(self.cfg)
            os.makedirs(cdir, exist_ok=True)
            core.open_in_explorer(cdir)

        def _on_clear_cache_clicked(self) -> None:
            if self._busy:
                return
            self._save_current_config()
            cdir = core.resolve_cache_dir(self.cfg)
            if not messagebox.askyesno(tr("set_confirm_cache_title"), tr("set_confirm_cache_msg", path=cdir)):
                return
            removed, freed = core.clear_cache_dir(cdir)
            self.lbl_bn_cache.configure(text=tr("bn_cache_cleared"))
            messagebox.showinfo(tr("set_cache_done_title"), tr("set_cache_done_msg", count=removed, mb=freed / (1024 * 1024)))

        def _append_text(self, widget: tk.Text, text: str) -> None:
            widget.configure(state="normal")
            widget.insert(tk.END, text + "\n")
            widget.see(tk.END)
            widget.configure(state="disabled")

        def _set_text(self, widget: tk.Text, lines: List[str]) -> None:
            widget.configure(state="normal")
            widget.delete("1.0", tk.END)
            widget.insert(tk.END, "\n".join(lines))
            widget.configure(state="disabled")

        def _set_busy(self, busy: bool, msg: str = "") -> None:
            self._busy = busy
            st = "disabled" if busy else "normal"
            for btn in (
                self.btn_scan, self.btn_bn_install, self.btn_bn_repo_only,
                self.btn_local_install, self.btn_local_uninstall, self.btn_local_convert,
                self.btn_git_clone, self.btn_git_pull_all, self.btn_git_pull_sel,
                self.btn_git_check, self.btn_git_delete,
                self.btn_execute_mp, self.btn_cleanup,
                self.btn_save_and_scan, self.btn_clear_cache, self.btn_manage_excluded,
            ):
                btn.configure(state=st)
            if hasattr(self, "cmb_lang"):
                self.cmb_lang.configure(state="disabled" if busy else "readonly")
            if msg:
                self.lbl_status.configure(text=msg)
            if busy:
                self.progress.start(12)
            else:
                self.progress.stop()

        # ==================== Global Scan & Registry Fetch ====================

        def start_scan(self, on_done=None) -> None:
            if self._busy:
                return
            self._save_current_config()
            self._update_settings_previews()
            self._update_top_summary()

            stock_resolved = core.resolve_stock_mods_dir(self.cfg.get("game_dir", ""))
            raw_dirs = [
                (tr("top_thirdparty"), self.cfg["modpack_dir"]),
                (tr("top_repo"), self.cfg["mod_repo_dir"]),
                (tr("top_install"), self.cfg["userdata_mods_dir"]),
                (tr("top_game"), stock_resolved),
            ]
            resolved: List[str] = []
            skipped: List[str] = []
            for label, val in raw_dirs:
                if val and os.path.isdir(val):
                    resolved.append(val)
                else:
                    resolved.append("")
                    skipped.append(f"{label}({tr('skip_unset') if not val else tr('skip_missing')})")

            mp, mr, ud, st = resolved
            self._skipped_dirs = skipped
            self._set_busy(True, tr("prog_scanning_local"))
            excluded_dirs = list(self.cfg.get("excluded_repo_dirs", []))

            def worker() -> None:
                try:
                    snap = core.scan_workspace(
                        mp, mr, ud, st,
                        progress_cb=lambda m: self.after(0, lambda t=m: self.lbl_status.configure(text=t)),
                        excluded_repo_dirs=excluded_dirs,
                    )
                    git_infos = core.inspect_git_repos(snap, self.git_behind_map)
                    self.after(0, lambda: self._on_scan_done(snap, git_infos, on_done))
                except Exception as exc:
                    self.after(0, lambda e=exc: self._on_scan_error(e))

            threading.Thread(target=worker, daemon=True).start()

        def _on_scan_error(self, exc: Exception) -> None:
            self._set_busy(False, f"{tr('dlg_scan_error')}: {exc}")
            messagebox.showerror(tr("dlg_scan_error"), str(exc))

        def _on_scan_done(self, snap: core.WorkspaceSnapshot, git_infos: List[core.GitRepoInfo], on_done=None) -> None:
            self.snapshot = snap

            # Tab 3: Git
            self.git_items = git_infos
            self.git_by_path = {core.norm_path(g.path): g for g in git_infos}
            self.git_checked_paths = {p for p in self.git_checked_paths if p in self.git_by_path}
            behind_repos = sum(1 for g in git_infos if g.behind_count > 0)
            git_title = tr("tab_git_update", count=behind_repos) if behind_repos else tr("tab_git_count", count=len(git_infos))
            self.main_notebook.tab(self.tab_git, text=git_title)

            # Tab 4: Third-party diff
            self.mp_items = snap.comparison_items
            self.mp_by_id = {i.mod_id: i for i in self.mp_items}
            self.mp_checked_ids = {i.mod_id for i in self.mp_items if i.status == core.STATUS_INSTALLED_UPDATE}
            stats = snap.comparison_stats
            mp_labels = {
                "all": f"{tr('bn_flt_all')} ({stats.get('total', 0)})",
                core.STATUS_INSTALLED_UPDATE: f"{core.get_status_label(core.STATUS_INSTALLED_UPDATE)} ({stats.get(core.STATUS_INSTALLED_UPDATE, 0)})",
                core.STATUS_REPO_UPDATE: f"{core.get_status_label(core.STATUS_REPO_UPDATE)} ({stats.get(core.STATUS_REPO_UPDATE, 0)})",
                core.STATUS_NEW_MOD: f"{core.get_status_label(core.STATUS_NEW_MOD)} ({stats.get(core.STATUS_NEW_MOD, 0)})",
                core.STATUS_GIT_MANAGED: f"{core.get_status_label(core.STATUS_GIT_MANAGED)} ({stats.get(core.STATUS_GIT_MANAGED, 0)})",
                core.STATUS_UP_TO_DATE: f"{core.get_status_label(core.STATUS_UP_TO_DATE)} ({stats.get(core.STATUS_UP_TO_DATE, 0)})",
            }
            for k, txt in mp_labels.items():
                if k in self.mp_filter_buttons:
                    self.mp_filter_buttons[k].configure(text=txt)

            # Tab 5: Built-in overlap
            self.builtin_items = snap.builtin_overlaps
            self.builtin_by_uid = {o.uid: o for o in self.builtin_items}
            self.builtin_checked_uids = {
                o.uid for o in self.builtin_items
                if o.source_type == core.SRC_USERDATA and o.can_delete and not o.is_stock_obsolete
            }
            self.main_notebook.tab(self.tab_builtin, text=tr("tab_builtin_count", count=len(self.builtin_items)))
            b_counts = defaultdict(int)
            for o in self.builtin_items:
                b_counts[o.source_type] += 1
            b_labels = {
                "all": f"{tr('bi_flt_all')} ({len(self.builtin_items)})",
                core.SRC_USERDATA: f"{core.get_builtin_src_label(core.SRC_USERDATA)} ({b_counts[core.SRC_USERDATA]})",
                core.SRC_MOD_REPO: f"{core.get_builtin_src_label(core.SRC_MOD_REPO)} ({b_counts[core.SRC_MOD_REPO]})",
                core.SRC_MOD_REPO_GIT: f"{core.get_builtin_src_label(core.SRC_MOD_REPO_GIT)} ({b_counts[core.SRC_MOD_REPO_GIT]})",
                core.SRC_MODPACK: f"{core.get_builtin_src_label(core.SRC_MODPACK)} ({b_counts[core.SRC_MODPACK]})",
            }
            for k, txt in b_labels.items():
                if k in self.builtin_filter_buttons:
                    self.builtin_filter_buttons[k].configure(text=txt)

            # Tab 2: Local Symlink Manager
            self.local_items = snap.local_mod_items
            self.local_by_uid = {i.uid: i for i in self.local_items}
            self.local_checked_uids = {u for u in self.local_checked_uids if u in self.local_by_uid}
            l_counts = defaultdict(int)
            for li in self.local_items:
                l_counts[li.status] += 1
            inst_total = l_counts[core.LOCAL_ST_SYMLINK] + l_counts[core.LOCAL_ST_COPY]
            l_labels = {
                "all": f"{tr('bn_flt_all')} ({len(self.local_items)})",
                "installed": f"{tr('local_flt_installed')} ({inst_total})",
                core.LOCAL_ST_SYMLINK: f"{core.get_local_status_label(core.LOCAL_ST_SYMLINK)} ({l_counts[core.LOCAL_ST_SYMLINK]})",
                core.LOCAL_ST_COPY: f"{core.get_local_status_label(core.LOCAL_ST_COPY)} ({l_counts[core.LOCAL_ST_COPY]})",
                core.LOCAL_ST_REPO_ONLY: f"{core.get_local_status_label(core.LOCAL_ST_REPO_ONLY)} ({l_counts[core.LOCAL_ST_REPO_ONLY]})",
                core.LOCAL_ST_BROKEN: f"{core.get_local_status_label(core.LOCAL_ST_BROKEN)} ({l_counts[core.LOCAL_ST_BROKEN]})",
            }
            for k, txt in l_labels.items():
                if k in self.local_filter_buttons:
                    self.local_filter_buttons[k].configure(text=txt)

            # Tab 1: BN Registry
            self._rebuild_bn_view()

            self._refresh_bn_tree()
            self._refresh_local_tree()
            self._refresh_git_tree()
            self._refresh_mp_tree()
            self._refresh_builtin_tree()

            skip_note = tr("scan_skipped_suffix", items=", ".join(self._skipped_dirs)) if self._skipped_dirs else ""
            self._set_busy(
                False,
                tr(
                    "scan_done_summary",
                    inst=inst_total,
                    sym=l_counts[core.LOCAL_ST_SYMLINK],
                    cpy=l_counts[core.LOCAL_ST_COPY],
                    brk=l_counts[core.LOCAL_ST_BROKEN],
                    stock=len(snap.stock_mods),
                    ov=len(self.builtin_items),
                    skip=skip_note,
                ),
            )

            if on_done:
                on_done()

        def start_fetch_bn_registry(self, silent: bool = False) -> None:
            if self._registry_busy:
                return
            self._save_current_config()
            self._registry_busy = True
            self.btn_fetch_bn.configure(state="disabled")
            self.lbl_status.configure(text=tr("bn_fetching_status"))
            self.progress.start(12)
            proxy = self.cfg.get("proxy_url", "")
            cache_dir = core.resolve_cache_dir(self.cfg)

            def worker() -> None:
                try:
                    mods, fetched_at = core.fetch_bn_registry(proxy_url=proxy, cache_dir=cache_dir)
                    self.after(0, lambda: self._on_fetch_bn_done(mods, fetched_at))
                except Exception as exc:
                    self.after(0, lambda e=exc: self._on_fetch_bn_error(e, silent))

            threading.Thread(target=worker, daemon=True).start()

        def _on_fetch_bn_done(self, mods: List[core.BNRegistryMod], fetched_at: str) -> None:
            self._registry_busy = False
            self.btn_fetch_bn.configure(state="normal")
            if not self._busy:
                self.progress.stop()
            self.reg_mods = mods
            self.reg_fetched_at = fetched_at
            self.lbl_bn_cache.configure(text=tr("bn_refreshed_at", time=fetched_at, count=len(mods)))
            self._rebuild_bn_view()
            self._refresh_bn_tree()
            upd_cnt = sum(1 for i in self.bn_items if i.status == core.BN_ST_UPDATE)
            self.lbl_status.configure(text=tr("bn_fetch_done_status", total=len(mods), upd=upd_cnt))

        def _on_fetch_bn_error(self, exc: Exception, silent: bool) -> None:
            self._registry_busy = False
            self.btn_fetch_bn.configure(state="normal")
            if not self._busy:
                self.progress.stop()
            self.lbl_status.configure(text=f"{tr('bn_fetch_err_title')}: {exc}")
            if not silent:
                messagebox.showerror(tr("bn_fetch_err_title"), tr("bn_fetch_err_msg", url=core.BN_REGISTRY_URL, err=exc))

        def _rebuild_bn_view(self) -> None:
            reg_state = core.load_registry_state()
            self.bn_items = core.build_bn_registry_view(self.reg_mods, self.snapshot, reg_state)
            self.bn_by_id = {i.reg.reg_id: i for i in self.bn_items}
            self.bn_checked_ids = {mid for mid in self.bn_checked_ids if mid in self.bn_by_id and not self.bn_by_id[mid].is_protected_git}
            counts = defaultdict(int)
            for item in self.bn_items:
                counts[item.status] += 1
            upd_cnt = counts[core.BN_ST_UPDATE]
            tab_title = tr("tab_bn_update", count=upd_cnt) if upd_cnt else tr("tab_bn_count", count=len(self.bn_items))
            self.main_notebook.tab(self.tab_bn, text=tab_title)

            bn_labels = {
                "all": f"{tr('bn_flt_all')} ({len(self.bn_items)})",
                core.BN_ST_UPDATE: f"{core.get_bn_status_label(core.BN_ST_UPDATE)} ({counts[core.BN_ST_UPDATE]})",
                core.BN_ST_INSTALLED_OK: f"{core.get_bn_status_label(core.BN_ST_INSTALLED_OK)} ({counts[core.BN_ST_INSTALLED_OK]})",
                core.BN_ST_REPO_OK: f"{core.get_bn_status_label(core.BN_ST_REPO_OK)} ({counts[core.BN_ST_REPO_OK]})",
                core.BN_ST_UNTRACKED: f"{core.get_bn_status_label(core.BN_ST_UNTRACKED)} ({counts[core.BN_ST_UNTRACKED]})",
                core.BN_ST_AVAILABLE: f"{core.get_bn_status_label(core.BN_ST_AVAILABLE)} ({counts[core.BN_ST_AVAILABLE]})",
                core.BN_ST_BUILTIN: f"{core.get_bn_status_label(core.BN_ST_BUILTIN)} ({counts[core.BN_ST_BUILTIN]})",
                core.BN_ST_GIT: f"{core.get_bn_status_label(core.BN_ST_GIT)} ({counts[core.BN_ST_GIT]})",
            }
            for k, txt in bn_labels.items():
                if k in self.bn_filter_buttons:
                    self.bn_filter_buttons[k].configure(text=txt)

        # ==================== Tab 1 Interactions ====================

        def _on_bn_heading_click(self, col_id: str) -> None:
            if self.bn_sort_col == col_id:
                self.bn_sort_rev = not self.bn_sort_rev
            else:
                self.bn_sort_col = col_id
                self.bn_sort_rev = False
            self._update_heading_arrows(self.bn_tree, self.bn_col_headings, self.bn_sort_col, self.bn_sort_rev)
            self._refresh_bn_tree()

        def _bn_sort_key(self, item: core.BNRegistryViewItem, col_id: str):
            nk = core.natural_sort_key(item.reg.display_name)
            if col_id == "check":
                rank = 2 if item.is_protected_git else (0 if item.reg.reg_id in self.bn_checked_ids else 1)
                return (rank, core.BN_STATUS_META[item.status][1], nk)
            if col_id == "status":
                return (core.BN_STATUS_META[item.status][1], nk)
            if col_id == "game_state":
                return (core.natural_sort_key(item.game_state), nk)
            if col_id == "name":
                return (nk, core.natural_sort_key(item.reg.reg_id))
            if col_id == "mod_id":
                return (core.natural_sort_key(item.reg.reg_id), nk)
            if col_id == "category":
                return (core.natural_sort_key(item.reg.categories[0] if item.reg.categories else ""), nk)
            if col_id == "version":
                return (core.natural_sort_key(item.reg.version), nk)
            if col_id == "updated":
                return (core.parse_iso_timestamp(item.reg.last_updated), nk)
            if col_id == "detail":
                return (core.natural_sort_key(item.status_detail), nk)
            return (nk,)

        def _refresh_bn_tree(self) -> None:
            prev = set(self.bn_tree.selection())
            self.bn_tree.delete(*self.bn_tree.get_children())
            flt = self.bn_filter.get()
            kw = self.bn_search_var.get().strip().lower()

            vis = []
            for it in self.bn_items:
                if flt != "all" and it.status != flt:
                    continue
                if kw:
                    hay = (
                        f"{it.reg.display_name} {it.reg.reg_id} {' '.join(it.reg.categories)} "
                        f"{' '.join(it.reg.tags)} {' '.join(it.reg.authors)} {it.reg.short_description}"
                    ).lower()
                    if kw not in hay:
                        continue
                vis.append(it)
            vis.sort(key=lambda x: self._bn_sort_key(x, self.bn_sort_col), reverse=self.bn_sort_rev)

            for it in vis:
                rid = it.reg.reg_id
                chk = "🔒" if it.is_protected_git else ("☑" if rid in self.bn_checked_ids else "☐")
                cat = it.reg.categories[0] if it.reg.categories else "-"
                self.bn_tree.insert(
                    "", tk.END, iid=rid,
                    values=(
                        chk, core.get_bn_status_label(it.status), it.game_state,
                        it.reg.display_name, rid, cat, it.reg.version or "-",
                        core.format_iso_date(it.reg.last_updated), it.status_detail,
                    ),
                    tags=(it.status,),
                )
            restored = [r for r in prev if self.bn_tree.exists(r)]
            if restored:
                self.bn_tree.selection_set(restored)
            self._update_bn_checked_summary()

        def _toggle_bn_check(self, rid: str) -> None:
            it = self.bn_by_id.get(rid)
            if not it or it.is_protected_git:
                return
            if rid in self.bn_checked_ids:
                self.bn_checked_ids.remove(rid)
                chk = "☐"
            else:
                self.bn_checked_ids.add(rid)
                chk = "☑"
            if self.bn_tree.exists(rid):
                self.bn_tree.set(rid, "check", chk)
            self._update_bn_checked_summary()

        def _on_bn_tree_click(self, event) -> None:
            if self.bn_tree.identify_column(event.x) == "#1":
                row = self.bn_tree.identify_row(event.y)
                if row:
                    self._toggle_bn_check(row)

        def _on_bn_tree_space(self, _event) -> None:
            sel = [r for r in self.bn_tree.selection() if r in self.bn_by_id and not self.bn_by_id[r].is_protected_git]
            if not sel:
                return
            any_un = any(r not in self.bn_checked_ids for r in sel)
            for r in sel:
                if any_un:
                    self.bn_checked_ids.add(r)
                    self.bn_tree.set(r, "check", "☑")
                else:
                    self.bn_checked_ids.discard(r)
                    self.bn_tree.set(r, "check", "☐")
            self._update_bn_checked_summary()

        def _select_bn_by_status(self, statuses: Set[str], additive: bool = False) -> None:
            if not additive:
                self.bn_checked_ids.clear()
            for it in self.bn_items:
                if it.status in statuses and not it.is_protected_git:
                    self.bn_checked_ids.add(it.reg.reg_id)
            self._refresh_bn_tree()

        def _clear_bn_selection(self) -> None:
            self.bn_checked_ids.clear()
            self._refresh_bn_tree()

        def _update_bn_checked_summary(self) -> None:
            self.lbl_bn_checked.configure(text=tr("checked_count", count=len(self.bn_checked_ids)))

        def _get_selected_bn(self) -> Optional[core.BNRegistryViewItem]:
            sel = self.bn_tree.selection()
            return self.bn_by_id.get(sel[0]) if sel else None

        def _on_bn_tree_select(self, _event) -> None:
            it = self._get_selected_bn()
            if not it:
                self.btn_bn_open_home.configure(state="disabled")
                self.btn_bn_open_repo.configure(state="disabled")
                return
            self.btn_bn_open_home.configure(state="normal" if it.reg.homepage else "disabled")
            self.btn_bn_open_repo.configure(state="normal" if (it.repo_entry or it.repo_git_entries) else "disabled")

            r = it.reg
            en = (i18n.get_language() == "en")
            deps = ", ".join(f"{k} ({v})" for k, v in r.dependencies.items()) or tr("none")
            confs = ", ".join(r.conflicts) or tr("none")
            if en:
                lines = [
                    f"Mod Name     : {r.display_name}",
                    f"Registry ID  : {r.reg_id}",
                    f"Status       : [{core.get_bn_status_label(it.status)}] {it.status_detail}",
                    f"Authors/Cat  : {', '.join(r.authors) or '-'}  |  Categories: {', '.join(r.categories) or '-'}  |  Uses Lua: {'Yes' if r.uses_lua else 'No'}",
                    f"Deps/Conflict: Deps=[{deps}]  |  Conflicts=[{confs}]",
                    f"Online Ver   : {r.version or '-'}  |  Updated: {r.last_updated or '-'}  |  SHA: {r.commit_sha[:12] if r.commit_sha else '-'}",
                    f"Download URL : {r.download_url}" + (f"  (Subdir: {r.extract_path})" if r.extract_path else ""),
                    f"Homepage     : {r.homepage or '-'}",
                    "",
                    f"Description: {r.description or '-'}",
                    "",
                ]
            else:
                lines = [
                    f"Mod 名称   : {r.display_name}",
                    f"官方站 ID  : {r.reg_id}",
                    f"当前状态   : [{core.get_bn_status_label(it.status)}] {it.status_detail}",
                    f"作者 / 分类: {', '.join(r.authors) or '-'}  |  分类: {', '.join(r.categories) or '-'}  |  使用 Lua: {'是' if r.uses_lua else '否'}",
                    f"依赖 / 冲突: 依赖=[{deps}]  |  冲突=[{confs}]",
                    f"在线版本   : {r.version or '-'}  |  最后更新: {r.last_updated or '-'}  |  SHA: {r.commit_sha[:12] if r.commit_sha else '-'}",
                    f"下载地址   : {r.download_url}" + (f"  (子目录: {r.extract_path})" if r.extract_path else ""),
                    f"主页链接   : {r.homepage or '-'}",
                    "",
                    f"简介：{r.description or '-'}",
                    "",
                ]
            if it.tracked_state:
                ts = it.tracked_state
                lines.append(f"[Tracked] Ver={ts.get('version') or '-'} | SHA={(ts.get('commit_sha') or '')[:12] or '-'} | Downloaded={ts.get('downloaded_at') or '-'}")
            if it.repo_entry:
                lines.append(f"[{tr('top_repo')}] {it.repo_entry.path}")
            for ge in it.repo_git_entries:
                lines.append(f"[Git] {ge.path}")
            if it.userdata_entry:
                lines.append(f"[{tr('top_install')}] {it.game_state} | {it.userdata_entry.path}")
            if it.stock_entry:
                lines.append(f"[{tr('top_game')}] {tr('stock_obsolete_badge') if it.stock_entry.is_obsolete else tr('stock_builtin_badge')} | {it.stock_entry.path}")
            self._set_text(self.txt_bn_detail, lines)

        def _open_bn_homepage(self) -> None:
            it = self._get_selected_bn()
            if it and it.reg.homepage:
                core.open_url(it.reg.homepage)

        def _open_bn_repo(self) -> None:
            it = self._get_selected_bn()
            if not it:
                return
            if it.repo_entry:
                core.open_in_explorer(it.repo_entry.path)
            elif it.repo_git_entries:
                core.open_in_explorer(it.repo_git_entries[0].path)

        def _on_bn_download_clicked(self, also_link: bool) -> None:
            if self._busy:
                return
            selected = [self.bn_by_id[r] for r in self.bn_checked_ids if r in self.bn_by_id and not self.bn_by_id[r].is_protected_git]
            if not selected:
                messagebox.showinfo(tr("dlg_tip"), tr("bn_msg_no_sel"))
                return

            repo_dir = self.var_repo.get().strip()
            ud_dir = self.var_userdata.get().strip()
            if not repo_dir or not os.path.isdir(repo_dir):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("bn_err_no_repo"))
                return
            if also_link and (not ud_dir or not os.path.isdir(ud_dir)):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("bn_err_no_ud"))
                return

            builtin_warn = sum(1 for i in selected if i.stock_entry is not None and not i.stock_entry.is_obsolete)
            warn_txt = tr("bn_builtin_warn", count=builtin_warn) if builtin_warn else ""
            mode_desc = tr("bn_mode_link") if also_link else tr("bn_mode_repo")
            if not messagebox.askyesno(
                tr("bn_confirm_title"),
                tr("bn_confirm_msg", count=len(selected), mode=mode_desc, bkp=tr("msg_yes") if self.var_opt_backup.get() else tr("msg_no"), warn=warn_txt),
            ):
                return

            self._save_current_config()
            self.bn_notebook.select(1)
            self._append_text(self.txt_bn_log, "=" * 64)
            self._append_text(self.txt_bn_log, f"BN Registry ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("bn_busy_dl"))

            git_roots = self.snapshot.repo_git_roots if self.snapshot else []
            do_bkp = self.var_opt_backup.get()
            proxy = self.cfg.get("proxy_url", "")
            bkp_root = core.resolve_backup_dir(self.cfg)
            cache_dir = core.resolve_cache_dir(self.cfg)

            def worker() -> None:
                ok, err, bkp = core.download_and_install_bn_mods(
                    selected_items=selected,
                    mod_repo_dir=repo_dir,
                    userdata_mods_dir=ud_dir,
                    backup_root_dir=bkp_root,
                    git_roots=git_roots,
                    also_symlink_to_game=also_link,
                    do_backup=do_bkp,
                    proxy_url=proxy,
                    log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_bn_log, t)),
                    cache_dir=cache_dir,
                )
                self.after(0, lambda: self._on_bn_download_done(ok, err, bkp))

            threading.Thread(target=worker, daemon=True).start()

        def _on_bn_download_done(self, ok: int, err: int, bkp: Optional[str]) -> None:
            self._append_text(self.txt_bn_log, f"Done: OK={ok}, ERR={err}")
            if bkp:
                self._append_text(self.txt_bn_log, f"Backup: {bkp}")
            self._set_busy(False, f"{tr('dlg_done')}: OK={ok}, ERR={err}")
            self.bn_checked_ids.clear()
            msg = tr("bn_done_msg", ok=ok, err=err) + (tr("bn_done_bkp", path=bkp) if bkp else "")
            (messagebox.showwarning if err else messagebox.showinfo)(tr("dlg_done"), msg)
            self.start_scan()

        # ==================== Tab 2 Interactions ====================

        def _on_local_heading_click(self, col_id: str) -> None:
            if self.local_sort_col == col_id:
                self.local_sort_rev = not self.local_sort_rev
            else:
                self.local_sort_col = col_id
                self.local_sort_rev = False
            self._update_heading_arrows(self.local_tree, self.local_col_headings, self.local_sort_col, self.local_sort_rev)
            self._refresh_local_tree()

        def _local_sort_key(self, item: core.LocalModItem, col_id: str):
            nk = core.natural_sort_key(item.name)
            if col_id == "check":
                return (0 if item.uid in self.local_checked_uids else 1, core.LOCAL_STATUS_META[item.status][1], nk)
            if col_id == "status":
                return (core.LOCAL_STATUS_META[item.status][1], nk)
            if col_id == "name":
                return (nk, core.natural_sort_key(item.mod_id))
            if col_id == "mod_id":
                return (core.natural_sort_key(item.mod_id), nk)
            if col_id == "origin":
                return (core.natural_sort_key(item.origin_label), nk)
            if col_id == "install_mode":
                return (core.natural_sort_key(item.install_mode), nk)
            if col_id == "version":
                return (core.natural_sort_key(item.version), nk)
            if col_id == "category":
                return (core.natural_sort_key(item.category), nk)
            if col_id == "note":
                return (core.natural_sort_key(item.note), nk)
            return (nk,)

        def _refresh_local_tree(self) -> None:
            prev = set(self.local_tree.selection())
            self.local_tree.delete(*self.local_tree.get_children())
            flt = self.local_filter.get()
            kw = self.local_search_var.get().strip().lower()

            vis = []
            for it in self.local_items:
                if flt == "installed":
                    if it.status not in (core.LOCAL_ST_SYMLINK, core.LOCAL_ST_COPY):
                        continue
                elif flt != "all" and it.status != flt:
                    continue
                if kw:
                    fn = it.repo_entry.folder_name if it.repo_entry else (it.userdata_entry.folder_name if it.userdata_entry else "")
                    if kw not in f"{it.name} {it.mod_id} {it.origin_label} {it.install_mode} {fn} {it.note}".lower():
                        continue
                vis.append(it)
            vis.sort(key=lambda x: self._local_sort_key(x, self.local_sort_col), reverse=self.local_sort_rev)

            for it in vis:
                chk = "☑" if it.uid in self.local_checked_uids else "☐"
                self.local_tree.insert(
                    "", tk.END, iid=it.uid,
                    values=(
                        chk, core.get_local_status_label(it.status), it.name, it.mod_id,
                        it.origin_label, it.install_mode, it.version, it.category, it.note,
                    ),
                    tags=(it.status,),
                )
            restored = [u for u in prev if self.local_tree.exists(u)]
            if restored:
                self.local_tree.selection_set(restored)
            self._update_local_checked_summary()

        def _toggle_local_check(self, uid: str) -> None:
            if uid not in self.local_by_uid:
                return
            if uid in self.local_checked_uids:
                self.local_checked_uids.remove(uid)
                chk = "☐"
            else:
                self.local_checked_uids.add(uid)
                chk = "☑"
            if self.local_tree.exists(uid):
                self.local_tree.set(uid, "check", chk)
            self._update_local_checked_summary()

        def _on_local_tree_click(self, event) -> None:
            if self.local_tree.identify_column(event.x) == "#1":
                row = self.local_tree.identify_row(event.y)
                if row:
                    self._toggle_local_check(row)

        def _on_local_tree_space(self, _event) -> None:
            sel = [u for u in self.local_tree.selection() if u in self.local_by_uid]
            if not sel:
                return
            any_un = any(u not in self.local_checked_uids for u in sel)
            for u in sel:
                if any_un:
                    self.local_checked_uids.add(u)
                    self.local_tree.set(u, "check", "☑")
                else:
                    self.local_checked_uids.discard(u)
                    self.local_tree.set(u, "check", "☐")
            self._update_local_checked_summary()

        def _select_local_by_status(self, statuses: Set[str]) -> None:
            self.local_checked_uids = {i.uid for i in self.local_items if i.status in statuses}
            self._refresh_local_tree()

        def _clear_local_selection(self) -> None:
            self.local_checked_uids.clear()
            self._refresh_local_tree()

        def _update_local_checked_summary(self) -> None:
            self.lbl_local_checked.configure(text=tr("checked_count", count=len(self.local_checked_uids)))

        def _get_selected_local(self) -> Optional[core.LocalModItem]:
            sel = self.local_tree.selection()
            return self.local_by_uid.get(sel[0]) if sel else None

        def _on_local_tree_select(self, _event) -> None:
            it = self._get_selected_local()
            if not it:
                self.btn_local_open_repo.configure(state="disabled")
                self.btn_local_open_ud.configure(state="disabled")
                return
            self.btn_local_open_repo.configure(state="normal" if it.repo_entry else "disabled")
            self.btn_local_open_ud.configure(state="normal" if it.userdata_entry else "disabled")

            lines = [
                f"{tr('col_name'):<12}: {it.name}",
                f"{tr('col_mod_id'):<12}: {it.mod_id}",
                f"{tr('col_status'):<12}: [{core.get_local_status_label(it.status)}] {it.note}",
                f"{tr('col_origin'):<12}: {it.origin_label}  |  {tr('col_version')}: {it.version}  |  {tr('col_category')}: {it.category}",
                "",
            ]
            if it.repo_entry:
                lines.append(f"[{tr('top_repo')}] {it.repo_entry.path}")
                if it.repo_entry.description:
                    lines.append(f"  {it.repo_entry.description}")
            if it.userdata_entry:
                ud = it.userdata_entry
                lk = f" -> {ud.symlink_target}" if ud.is_symlink else ""
                lines.append(f"[{tr('top_install')}] {it.install_mode} | {ud.path}{lk}")
            if it.broken_link:
                lines.append(f"[{tr('local_st_broken')}] {it.broken_link.path} -> {it.broken_link.symlink_target}")
            if it.stock_entry:
                lines.append(f"[{tr('top_game')}] {tr('stock_obsolete_badge') if it.stock_entry.is_obsolete else tr('stock_builtin_badge')} | {it.stock_entry.path}")
            self._set_text(self.txt_local_detail, lines)

        def _open_local_repo(self) -> None:
            it = self._get_selected_local()
            if it and it.repo_entry:
                core.open_in_explorer(it.repo_entry.path)

        def _open_local_ud(self) -> None:
            it = self._get_selected_local()
            if it and it.userdata_entry:
                core.open_in_explorer(it.userdata_entry.path)

        def _on_local_install_clicked(self) -> None:
            if self._busy:
                return
            ud_dir = self.var_userdata.get().strip()
            if not ud_dir or not os.path.isdir(ud_dir):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("bn_err_no_ud"))
                return
            selected = [self.local_by_uid[u] for u in self.local_checked_uids if u in self.local_by_uid and self.local_by_uid[u].status == core.LOCAL_ST_REPO_ONLY]
            if not selected:
                messagebox.showinfo(tr("dlg_tip"), tr("local_msg_no_install"))
                return
            if not messagebox.askyesno(tr("local_confirm_install_title"), tr("local_confirm_install_msg", count=len(selected))):
                return

            self.local_notebook.select(1)
            self._append_text(self.txt_local_log, "=" * 64)
            self._append_text(self.txt_local_log, f"{tr('local_op_install')} ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("local_busy_install"))

            def worker() -> None:
                ok, err = core.install_local_mods_as_symlink(
                    selected, ud_dir,
                    log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_local_log, t)),
                )
                self.after(0, lambda: self._on_local_op_done(tr("local_op_install"), ok, err, None))

            threading.Thread(target=worker, daemon=True).start()

        def _on_local_uninstall_clicked(self) -> None:
            if self._busy:
                return
            selected = [
                self.local_by_uid[u] for u in self.local_checked_uids
                if u in self.local_by_uid and self.local_by_uid[u].status in (core.LOCAL_ST_SYMLINK, core.LOCAL_ST_COPY, core.LOCAL_ST_BROKEN)
            ]
            if not selected:
                messagebox.showinfo(tr("dlg_tip"), tr("local_msg_no_uninst"))
                return
            sym_cnt = sum(1 for i in selected if i.status in (core.LOCAL_ST_SYMLINK, core.LOCAL_ST_BROKEN))
            cpy_cnt = sum(1 for i in selected if i.status == core.LOCAL_ST_COPY)
            if not messagebox.askyesno(
                tr("local_confirm_uninst_title"),
                tr("local_confirm_uninst_msg", count=len(selected), sym=sym_cnt, cpy=cpy_cnt, bkp=tr("msg_yes") if self.var_opt_backup.get() else tr("msg_no")),
            ):
                return

            self.local_notebook.select(1)
            self._append_text(self.txt_local_log, "=" * 64)
            self._append_text(self.txt_local_log, f"{tr('local_op_uninst')} ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("local_busy_uninst"))
            git_roots = self.snapshot.repo_git_roots if self.snapshot else []
            bkp_root = core.resolve_backup_dir(self.cfg)

            def worker() -> None:
                ok, err, bkp = core.uninstall_game_mods_safely(
                    selected, bkp_root, git_roots, self.var_opt_backup.get(),
                    log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_local_log, t)),
                )
                self.after(0, lambda: self._on_local_op_done(tr("local_op_uninst"), ok, err, bkp))

            threading.Thread(target=worker, daemon=True).start()

        def _on_local_convert_clicked(self) -> None:
            if self._busy:
                return
            selected = [self.local_by_uid[u] for u in self.local_checked_uids if u in self.local_by_uid and self.local_by_uid[u].status == core.LOCAL_ST_COPY]
            if not selected:
                messagebox.showinfo(tr("dlg_tip"), tr("local_msg_no_conv"))
                return
            repo_dir = self.var_repo.get().strip()
            if not repo_dir or not os.path.isdir(repo_dir):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("bn_err_no_repo"))
                return
            if not messagebox.askyesno(tr("local_confirm_conv_title"), tr("local_confirm_conv_msg", count=len(selected))):
                return

            self.local_notebook.select(1)
            self._append_text(self.txt_local_log, "=" * 64)
            self._append_text(self.txt_local_log, f"{tr('local_op_conv')} ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("local_busy_conv"))
            git_roots = self.snapshot.repo_git_roots if self.snapshot else []
            bkp_root = core.resolve_backup_dir(self.cfg)

            def worker() -> None:
                ok, err, bkp = core.convert_copies_to_symlinks(
                    selected, repo_dir, bkp_root, git_roots, self.var_opt_backup.get(),
                    log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_local_log, t)),
                )
                self.after(0, lambda: self._on_local_op_done(tr("local_op_conv"), ok, err, bkp))

            threading.Thread(target=worker, daemon=True).start()

        def _on_local_op_done(self, title: str, ok: int, err: int, bkp: Optional[str]) -> None:
            self._append_text(self.txt_local_log, f"{title}: OK={ok}, ERR={err}")
            if bkp:
                self._append_text(self.txt_local_log, f"Backup: {bkp}")
            self._set_busy(False, f"{title}: OK={ok}, ERR={err}")
            self.local_checked_uids.clear()
            msg = tr("local_op_done_msg", title=title, ok=ok, err=err) + (tr("bn_done_bkp", path=bkp) if bkp else "")
            (messagebox.showwarning if err else messagebox.showinfo)(title, msg)
            self.start_scan()

        # ==================== Tab 3 Interactions (Git) ====================

        def _on_git_heading_click(self, col_id: str) -> None:
            if self.git_sort_col == col_id:
                self.git_sort_rev = not self.git_sort_rev
            else:
                self.git_sort_col = col_id
                self.git_sort_rev = False
            self._update_heading_arrows(self.git_tree, self.git_col_headings, self.git_sort_col, self.git_sort_rev)
            self._refresh_git_tree()

        def _git_sort_key(self, item: core.GitRepoInfo, col_id: str):
            nk = core.natural_sort_key(item.name)
            np = core.norm_path(item.path)
            if col_id == "check":
                return (0 if np in self.git_checked_paths else 1, core.GIT_STATUS_META[item.status_key][1], nk)
            if col_id == "status":
                return (core.GIT_STATUS_META[item.status_key][1], -item.behind_count, nk)
            if col_id == "name":
                return (nk,)
            if col_id == "branch":
                return (core.natural_sort_key(item.branch), nk)
            if col_id == "commit":
                return (item.commit_date, nk)
            if col_id == "mods_cnt":
                return (len(item.mods_in_repo), nk)
            if col_id == "inst_cnt":
                return (len(item.installed_mods), nk)
            if col_id == "remote":
                return (core.natural_sort_key(item.remote_url), nk)
            return (nk,)

        def _refresh_git_tree(self) -> None:
            prev = set(self.git_tree.selection())
            self.git_tree.delete(*self.git_tree.get_children())
            vis = sorted(self.git_items, key=lambda x: self._git_sort_key(x, self.git_sort_col), reverse=self.git_sort_rev)

            for it in vis:
                np = core.norm_path(it.path)
                chk = "☑" if np in self.git_checked_paths else "☐"
                commit_txt = f"{it.commit_hash} ({it.commit_date})" if it.commit_hash != "-" else "-"
                if it.excluded_subdirs:
                    mods_txt = tr("git_mods_cnt_excl", count=len(it.mods_in_repo), excl=len(it.excluded_subdirs))
                else:
                    mods_txt = tr("git_mods_cnt", count=len(it.mods_in_repo)) if it.mods_in_repo else tr("git_mods_none")
                inst_txt = tr("git_mods_cnt", count=len(it.installed_mods)) if it.installed_mods else "0"
                self.git_tree.insert(
                    "", tk.END, iid=np,
                    values=(chk, it.status_text, it.name, it.branch, commit_txt, mods_txt, inst_txt, it.remote_url or "-"),
                    tags=(it.status_key,),
                )
            restored = [p for p in prev if self.git_tree.exists(p)]
            if restored:
                self.git_tree.selection_set(restored)
            self._update_git_checked_summary()

        def _toggle_git_check(self, np: str) -> None:
            if np not in self.git_by_path:
                return
            if np in self.git_checked_paths:
                self.git_checked_paths.remove(np)
                chk = "☐"
            else:
                self.git_checked_paths.add(np)
                chk = "☑"
            if self.git_tree.exists(np):
                self.git_tree.set(np, "check", chk)
            self._update_git_checked_summary()

        def _on_git_tree_click(self, event) -> None:
            if self.git_tree.identify_column(event.x) == "#1":
                row = self.git_tree.identify_row(event.y)
                if row:
                    self._toggle_git_check(row)

        def _on_git_tree_space(self, _event) -> None:
            sel = [p for p in self.git_tree.selection() if p in self.git_by_path]
            if not sel:
                return
            any_un = any(p not in self.git_checked_paths for p in sel)
            for p in sel:
                if any_un:
                    self.git_checked_paths.add(p)
                    self.git_tree.set(p, "check", "☑")
                else:
                    self.git_checked_paths.discard(p)
                    self.git_tree.set(p, "check", "☐")
            self._update_git_checked_summary()

        def _select_all_git(self) -> None:
            self.git_checked_paths = set(self.git_by_path.keys())
            self._refresh_git_tree()

        def _clear_git_selection(self) -> None:
            self.git_checked_paths.clear()
            self._refresh_git_tree()

        def _update_git_checked_summary(self) -> None:
            self.lbl_git_checked.configure(text=tr("checked_repos_count", count=len(self.git_checked_paths)))

        def _get_selected_git(self) -> Optional[core.GitRepoInfo]:
            sel = self.git_tree.selection()
            return self.git_by_path.get(sel[0]) if sel else None

        def _on_git_tree_select(self, _event) -> None:
            it = self._get_selected_git()
            if not it:
                self.btn_git_open_web.configure(state="disabled")
                self.btn_git_open_dir.configure(state="disabled")
                self.btn_git_exclude.configure(state="disabled")
                return
            self.btn_git_open_web.configure(state="normal" if it.web_url else "disabled")
            self.btn_git_open_dir.configure(state="normal")
            self.btn_git_exclude.configure(state="normal")

            en = (i18n.get_language() == "en")
            lines = [
                f"{'Repo Name' if en else '仓库名称'} : {it.name}",
                f"{'Local Path' if en else '本地路径'} : {it.path}",
                f"{'Remote URL' if en else '远端地址'} : {it.remote_url or '-'}",
                f"{'Branch' if en else '当前分支'} : {it.branch}  |  {tr('col_status')}: {it.status_text}",
                f"{'Commit' if en else '最新提交'} : {it.commit_hash} ({it.commit_date}) {it.commit_subject}",
                f"{'Mods' if en else 'Mod 统计'} : {len(it.mods_in_repo)} total, {len(it.installed_mods)} linked" if en else f"Mod 统计 : 仓库共包含 {len(it.mods_in_repo)} 个 Mod，其中 {len(it.installed_mods)} 个已软连进游戏",
            ]
            if it.excluded_subdirs:
                lines.append(f"{tr('git_detail_excluded')} : {', '.join(it.excluded_subdirs)}")
            if it.installed_mods:
                lines.append("")
                lines.append("--- Linked Sub-Mods Active in Game ---" if en else "--- 游戏中正在使用的本仓库子 Mod ---")
                for m in it.installed_mods:
                    lines.append(f"  • {m.name}  [{m.mod_id}]  ({m.folder_name})")
            if it.dirty_files:
                lines.append("")
                lines.append("--- Uncommitted Changes ---" if en else "--- 工作区未提交变动 ---")
                for df in it.dirty_files[:30]:
                    lines.append(f"  {df}")
            self._set_text(self.txt_git_detail, lines)

        def _open_git_web(self) -> None:
            it = self._get_selected_git()
            if it and it.web_url:
                core.open_url(it.web_url)

        def _open_git_dir(self) -> None:
            it = self._get_selected_git()
            if it:
                core.open_in_explorer(it.path)

        def _on_git_exclude_clicked(self) -> None:
            if self._busy:
                return
            it = self._get_selected_git()
            if it:
                self._open_git_exclude_dialog(it)

        def _confirm_and_exclude_relpath(self, rel_path: str) -> None:
            if self._busy:
                return
            repo_dir = self.var_repo.get().strip()
            normed = core.normalize_excluded_entry(rel_path, repo_dir=repo_dir)
            if not normed:
                return
            if not messagebox.askyesno(tr("excl_confirm_title"), tr("excl_confirm_msg", folder=normed)):
                return
            cur = list(self.cfg.get("excluded_repo_dirs", []))
            cur.append(normed)
            self.cfg["excluded_repo_dirs"] = core.dedupe_excluded_entries(cur, repo_dir=repo_dir)
            self._save_current_config()
            self._update_settings_previews()
            self.start_scan()

        def _center_dialog(self, dlg: tk.Toplevel, w: int, h: int) -> None:
            self.update_idletasks()
            x = self.winfo_rootx() + max((self.winfo_width() - w) // 2, 20)
            y = self.winfo_rooty() + max((self.winfo_height() - h) // 2, 20)
            dlg.geometry(f"{w}x{h}+{x}+{y}")

        def _open_git_exclude_dialog(self, repo: core.GitRepoInfo) -> None:
            if self._busy:
                return
            repo_dir = self.var_repo.get().strip()
            if not repo_dir or not os.path.isdir(repo_dir) or not os.path.isdir(repo.path):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("err_repo_invalid"))
                return

            subdirs = core.list_subdirs_with_mod_counts(repo.path)
            existing_all = core.dedupe_excluded_entries(self.cfg.get("excluded_repo_dirs", []), repo_dir=repo_dir)
            existing_in_repo_map: Dict[str, str] = {}
            other_entries: List[str] = []
            for entry in existing_all:
                abs_p = os.path.abspath(os.path.join(repo_dir, entry.replace("/", os.sep)))
                if core.is_subpath(abs_p, repo.path) and core.norm_path(abs_p) != core.norm_path(repo.path):
                    existing_in_repo_map[core.norm_path(abs_p)] = entry
                else:
                    other_entries.append(entry)

            dlg = tk.Toplevel(self)
            dlg.title(tr("excl_repo_dlg_title", name=repo.name))
            dlg.transient(self)
            dlg.grab_set()
            dlg.minsize(480, 340)
            self._center_dialog(dlg, 560, 420)

            body = ttk.Frame(dlg, padding=12)
            body.pack(fill=tk.BOTH, expand=True)

            ttk.Label(body, text=tr("excl_repo_dlg_hint"), wraplength=520, justify="left").pack(anchor="w", pady=(0, 8))

            list_outer = ttk.Frame(body)
            list_outer.pack(fill=tk.BOTH, expand=True)

            canvas = tk.Canvas(list_outer, highlightthickness=1, highlightbackground="#CCCCCC", bg="#FAFAFA")
            vsb = ttk.Scrollbar(list_outer, orient="vertical", command=canvas.yview)
            inner = ttk.Frame(canvas, padding=8)
            inner_id = canvas.create_window((0, 0), window=inner, anchor="nw")
            canvas.configure(yscrollcommand=vsb.set)
            canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            vsb.pack(side=tk.RIGHT, fill=tk.Y)

            inner.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
            canvas.bind("<Configure>", lambda e: canvas.itemconfigure(inner_id, width=e.width))

            check_vars: Dict[str, tk.BooleanVar] = {}  # repo_rel_path -> BooleanVar
            direct_abs_keys: Set[str] = set()

            if subdirs:
                for sub_name, sub_abs, mod_cnt in subdirs:
                    rel_to_modrepo = core.normalize_excluded_entry(sub_abs, repo_dir=repo_dir)
                    if not rel_to_modrepo:
                        continue
                    nk = core.norm_path(sub_abs)
                    direct_abs_keys.add(nk)
                    var = tk.BooleanVar(value=(nk in existing_in_repo_map))
                    check_vars[rel_to_modrepo] = var
                    lbl = f"{sub_name}   {tr('excl_repo_dlg_mod_cnt', count=mod_cnt)}"
                    ttk.Checkbutton(inner, text=lbl, variable=var).pack(anchor="w", pady=2)
            else:
                ttk.Label(inner, text=tr("excl_repo_dlg_empty"), foreground="#666666", wraplength=480).pack(anchor="w", pady=4)

            extra_container = ttk.Frame(inner)
            extra_header_shown = [False]

            def add_extra_row(rel_to_modrepo: str, checked: bool = True) -> None:
                if rel_to_modrepo in check_vars:
                    check_vars[rel_to_modrepo].set(checked)
                    return
                if not extra_header_shown[0]:
                    ttk.Separator(inner, orient="horizontal").pack(fill=tk.X, pady=(8, 6))
                    ttk.Label(inner, text=tr("excl_repo_dlg_extra"), foreground="#555555").pack(anchor="w", pady=(0, 4))
                    extra_container.pack(fill=tk.X, anchor="w")
                    extra_header_shown[0] = True
                var = tk.BooleanVar(value=checked)
                check_vars[rel_to_modrepo] = var
                abs_p = os.path.abspath(os.path.join(repo_dir, rel_to_modrepo.replace("/", os.sep)))
                disp = os.path.relpath(abs_p, repo.path).replace("\\", "/") if core.is_subpath(abs_p, repo.path) else rel_to_modrepo
                ttk.Checkbutton(extra_container, text=disp, variable=var).pack(anchor="w", pady=2)

            for nk, entry in existing_in_repo_map.items():
                if nk not in direct_abs_keys:
                    add_extra_row(entry, checked=True)

            def on_browse_subdir() -> None:
                chosen = filedialog.askdirectory(title=tr("excl_browse_title"), initialdir=repo.path, parent=dlg)
                if not chosen:
                    return
                if not core.is_subpath(chosen, repo.path) or core.norm_path(chosen) == core.norm_path(repo.path):
                    messagebox.showwarning(tr("dlg_tip"), tr("excl_err_outside_repo"), parent=dlg)
                    return
                rel_to_modrepo = core.normalize_excluded_entry(chosen, repo_dir=repo_dir)
                if not rel_to_modrepo:
                    messagebox.showwarning(tr("dlg_tip"), tr("excl_err_outside_repo"), parent=dlg)
                    return
                add_extra_row(rel_to_modrepo, checked=True)

            def on_save() -> None:
                chosen_for_repo = [rel for rel, var in check_vars.items() if var.get()]
                merged = core.dedupe_excluded_entries(other_entries + chosen_for_repo, repo_dir=repo_dir)
                self.cfg["excluded_repo_dirs"] = merged
                self._save_current_config()
                self._update_settings_previews()
                dlg.destroy()
                self.start_scan()

            btn_bar = ttk.Frame(body)
            btn_bar.pack(fill=tk.X, pady=(10, 0))
            ttk.Button(btn_bar, text=tr("excl_repo_dlg_browse"), command=on_browse_subdir).pack(side=tk.LEFT)
            ttk.Button(btn_bar, text=tr("excl_dlg_save"), style="Accent.TButton", command=on_save).pack(side=tk.RIGHT, padx=(6, 0))
            ttk.Button(btn_bar, text=tr("excl_dlg_cancel"), command=dlg.destroy).pack(side=tk.RIGHT)

        def _open_global_exclude_dialog(self) -> None:
            if self._busy:
                return
            repo_dir = self.var_repo.get().strip()
            if not repo_dir or not os.path.isdir(repo_dir):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("err_repo_invalid"))
                return

            entries: List[str] = core.dedupe_excluded_entries(
                self.cfg.get("excluded_repo_dirs", []),
                repo_dir=repo_dir,
            )

            dlg = tk.Toplevel(self)
            dlg.title(tr("excl_global_dlg_title"))
            dlg.transient(self)
            dlg.grab_set()
            dlg.minsize(520, 340)
            self._center_dialog(dlg, 600, 400)

            body = ttk.Frame(dlg, padding=12)
            body.pack(fill=tk.BOTH, expand=True)

            ttk.Label(body, text=tr("excl_global_dlg_hint"), wraplength=560, justify="left").pack(anchor="w", pady=(0, 8))

            lb_frame = ttk.Frame(body)
            lb_frame.pack(fill=tk.BOTH, expand=True)
            lb = tk.Listbox(lb_frame, selectmode=tk.EXTENDED, font=("Consolas", 10))
            vsb = ttk.Scrollbar(lb_frame, orient="vertical", command=lb.yview)
            lb.configure(yscrollcommand=vsb.set)
            lb.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
            vsb.pack(side=tk.RIGHT, fill=tk.Y)

            def reload_lb() -> None:
                lb.delete(0, tk.END)
                for e in entries:
                    lb.insert(tk.END, e)

            reload_lb()

            def on_add() -> None:
                chosen = filedialog.askdirectory(title=tr("excl_browse_title"), initialdir=repo_dir, parent=dlg)
                if not chosen:
                    return
                rel = core.normalize_excluded_entry(chosen, repo_dir=repo_dir)
                if not rel:
                    messagebox.showwarning(tr("dlg_tip"), tr("excl_err_outside_modrepo"), parent=dlg)
                    return
                entries[:] = core.dedupe_excluded_entries(entries + [rel], repo_dir=repo_dir)
                reload_lb()

            def on_remove() -> None:
                sel = list(lb.curselection())
                if not sel:
                    return
                for idx in reversed(sel):
                    if 0 <= idx < len(entries):
                        entries.pop(idx)
                reload_lb()

            def on_clear() -> None:
                entries.clear()
                reload_lb()

            def on_save() -> None:
                self.cfg["excluded_repo_dirs"] = core.dedupe_excluded_entries(entries, repo_dir=repo_dir)
                self._save_current_config()
                self._update_settings_previews()
                dlg.destroy()
                self.start_scan()

            mid_bar = ttk.Frame(body)
            mid_bar.pack(fill=tk.X, pady=(8, 0))
            ttk.Button(mid_bar, text=tr("excl_global_btn_add"), command=on_add).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(mid_bar, text=tr("excl_global_btn_remove"), command=on_remove).pack(side=tk.LEFT, padx=(0, 6))
            ttk.Button(mid_bar, text=tr("excl_global_btn_clear"), command=on_clear).pack(side=tk.LEFT)

            btn_bar = ttk.Frame(body)
            btn_bar.pack(fill=tk.X, pady=(12, 0))
            ttk.Button(btn_bar, text=tr("excl_dlg_save"), style="Accent.TButton", command=on_save).pack(side=tk.RIGHT, padx=(6, 0))
            ttk.Button(btn_bar, text=tr("excl_dlg_cancel"), command=dlg.destroy).pack(side=tk.RIGHT)

        def _on_git_clone_clicked(self) -> None:
            if self._busy:
                return
            raw_url = self.var_git_url.get().strip()
            if not raw_url:
                messagebox.showinfo(tr("dlg_tip"), tr("git_msg_no_url"))
                return
            repo_dir = self.var_repo.get().strip()
            if not repo_dir or not os.path.isdir(repo_dir):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("bn_err_no_repo"))
                return
            try:
                clone_url, folder_name = core.normalize_github_url(raw_url)
            except Exception as exc:
                messagebox.showerror(tr("git_err_url_title"), str(exc))
                return

            self._save_current_config()
            self.git_notebook.select(1)
            self._append_text(self.txt_git_log, "=" * 64)
            self._append_text(self.txt_git_log, f"Git Clone ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("git_busy_clone", name=folder_name))

            ud_dir = self.var_userdata.get().strip()
            shallow = self.var_git_shallow.get()
            autolink = self.var_git_autolink.get()
            proxy = self.cfg.get("proxy_url", "")

            def worker() -> None:
                try:
                    dst, mod_cnt, linked = core.clone_git_repo(
                        clone_url, repo_dir, ud_dir, shallow, autolink, proxy,
                        log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_git_log, t)),
                    )
                    self.after(0, lambda: self._on_git_clone_done(dst, mod_cnt, linked))
                except Exception as exc:
                    self.after(0, lambda e=exc: self._on_git_clone_error(e))

            threading.Thread(target=worker, daemon=True).start()

        def _on_git_clone_done(self, dst: str, mod_cnt: int, linked: bool) -> None:
            self.var_git_url.set("")
            self._set_busy(False, f"{tr('git_clone_done_title')}: {os.path.basename(dst)} ({mod_cnt})")
            if linked:
                extra = tr("git_clone_done_single_linked")
            elif mod_cnt > 1:
                extra = tr("git_clone_done_multi", count=mod_cnt)
            elif mod_cnt == 1:
                extra = tr("git_clone_done_single")
            else:
                extra = tr("git_clone_done_nomod")
            messagebox.showinfo(tr("git_clone_done_title"), tr("git_clone_done_msg", dst=dst, extra=extra))
            self.start_scan()

        def _on_git_clone_error(self, exc: Exception) -> None:
            self._append_text(self.txt_git_log, f"[ERROR] {exc}")
            self._set_busy(False, f"{tr('git_clone_err_title')}: {exc}")
            messagebox.showerror(tr("git_clone_err_title"), str(exc))

        def _on_git_check_clicked(self) -> None:
            if self._busy:
                return
            if not self.git_items:
                messagebox.showinfo(tr("dlg_tip"), tr("git_msg_no_repos"))
                return
            self._save_current_config()
            self.git_notebook.select(1)
            self._append_text(self.txt_git_log, "=" * 64)
            self._append_text(self.txt_git_log, f"Git Fetch ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("git_busy_check"))
            repos = list(self.git_items)
            proxy = self.cfg.get("proxy_url", "")

            def worker() -> None:
                try:
                    bmap, upd_cnt, err_cnt = core.check_git_repos_updates(
                        repos, proxy,
                        log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_git_log, t)),
                    )
                    self.after(0, lambda: self._on_git_check_done(bmap, upd_cnt, err_cnt))
                except Exception as exc:
                    self.after(0, lambda e=exc: self._on_git_op_error("Git Fetch", e))

            threading.Thread(target=worker, daemon=True).start()

        def _on_git_check_done(self, bmap: Dict[str, int], upd_cnt: int, err_cnt: int) -> None:
            self.git_behind_map.update(bmap)
            for it in self.git_items:
                np = core.norm_path(it.path)
                if np in bmap:
                    it.behind_count = bmap[np]
            behind_repos = sum(1 for g in self.git_items if g.behind_count > 0)
            git_title = tr("tab_git_update", count=behind_repos) if behind_repos else tr("tab_git_count", count=len(self.git_items))
            self.main_notebook.tab(self.tab_git, text=git_title)
            self._refresh_git_tree()
            self._set_busy(False, tr("git_check_done", upd=upd_cnt, err=err_cnt))

        def _on_git_pull_clicked(self, pull_all: bool) -> None:
            if self._busy:
                return
            targets = list(self.git_items) if pull_all else [self.git_by_path[p] for p in self.git_checked_paths if p in self.git_by_path]
            if not targets:
                messagebox.showinfo(tr("dlg_tip"), tr("git_msg_no_repos") if pull_all else tr("git_msg_no_pull_sel"))
                return

            self._save_current_config()
            self.git_notebook.select(1)
            self._append_text(self.txt_git_log, "=" * 64)
            self._append_text(self.txt_git_log, f"Git Pull ({len(targets)}) ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("git_busy_pull", count=len(targets)))
            proxy = self.cfg.get("proxy_url", "")

            def worker() -> None:
                try:
                    upd, same, err = core.pull_git_repos(
                        targets, proxy,
                        log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_git_log, t)),
                    )
                    self.after(0, lambda: self._on_git_pull_done(targets, upd, same, err))
                except Exception as exc:
                    self.after(0, lambda e=exc: self._on_git_op_error("Git Pull", e))

            threading.Thread(target=worker, daemon=True).start()

        def _on_git_pull_done(self, targets: List[core.GitRepoInfo], upd: int, same: int, err: int) -> None:
            for r in targets:
                self.git_behind_map[core.norm_path(r.path)] = 0
            self._append_text(self.txt_git_log, f"Pull finished: updated={upd}, up-to-date={same}, failed={err}")
            self._set_busy(False, f"{tr('git_pull_done_title')}: +{upd} / ={same} / !{err}")
            (messagebox.showwarning if err else messagebox.showinfo)(tr("git_pull_done_title"), tr("git_pull_done_msg", upd=upd, same=same, err=err))
            self.start_scan()

        def _on_git_delete_clicked(self) -> None:
            if self._busy:
                return
            targets = [self.git_by_path[p] for p in self.git_checked_paths if p in self.git_by_path]
            if not targets:
                messagebox.showinfo(tr("dlg_tip"), tr("git_msg_no_del_sel"))
                return

            affected_mods = [m.name for r in targets for m in r.installed_mods]
            warn = ""
            if affected_mods:
                preview = ", ".join(affected_mods[:8]) + (" ..." if len(affected_mods) > 8 else "")
                warn = tr("git_del_warn", count=len(affected_mods), names=preview)
            if not messagebox.askyesno(
                tr("git_del_confirm_title"),
                tr("git_del_confirm_msg", count=len(targets), names=", ".join(r.name for r in targets), warn=warn),
            ):
                return

            self.git_notebook.select(1)
            self._append_text(self.txt_git_log, "=" * 64)
            self._append_text(self.txt_git_log, f"Delete Git Repo ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("git_busy_del"))

            def worker() -> None:
                ok, err = core.delete_git_repos_safely(
                    targets, unlink_game_mods=True,
                    log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_git_log, t)),
                )
                self.after(0, lambda: self._on_git_delete_done(ok, err))

            threading.Thread(target=worker, daemon=True).start()

        def _on_git_delete_done(self, ok: int, err: int) -> None:
            self.git_checked_paths.clear()
            self._set_busy(False, f"{tr('dlg_done')}: OK={ok}, ERR={err}")
            (messagebox.showwarning if err else messagebox.showinfo)(tr("dlg_done"), tr("git_del_done_msg", ok=ok, err=err))
            self.start_scan()

        def _on_git_op_error(self, title: str, exc: Exception) -> None:
            self._append_text(self.txt_git_log, f"[ERROR] {exc}")
            self._set_busy(False, f"{title}: {exc}")
            messagebox.showerror(tr("git_op_failed", title=title), str(exc))

        # ==================== Tab 4 Interactions (Third-party Diff) ====================

        def _on_mp_heading_click(self, col_id: str) -> None:
            if self.mp_sort_col == col_id:
                self.mp_sort_rev = not self.mp_sort_rev
            else:
                self.mp_sort_col = col_id
                self.mp_sort_rev = False
            self._update_heading_arrows(self.mp_tree, self.mp_col_headings, self.mp_sort_col, self.mp_sort_rev)
            self._refresh_mp_tree()

        def _mp_sort_key(self, item: core.ComparisonItem, col_id: str):
            nk = core.natural_sort_key(item.modpack.name)
            if col_id == "check":
                rank = 2 if item.is_protected_git else (0 if item.mod_id in self.mp_checked_ids else 1)
                return (rank, core.STATUS_META[item.status][1], nk)
            if col_id == "status":
                return (core.STATUS_META[item.status][1], nk)
            if col_id == "name":
                return (nk, core.natural_sort_key(item.mod_id))
            if col_id == "mod_id":
                return (core.natural_sort_key(item.mod_id), nk)
            if col_id == "install_mode":
                return (core.natural_sort_key(item.install_mode), nk)
            if col_id == "ver_cmp":
                return (core.natural_sort_key(item.modpack.version), core.natural_sort_key(item.local_version_display), nk)
            if col_id == "date_cmp":
                return (item.modpack.max_mtime, item.local_mtime, nk)
            if col_id == "diff_summary":
                d = item.primary_diff
                cnt = (len(d.added) + len(d.modified) + len(d.removed)) if d else (item.modpack.file_count if item.status == core.STATUS_NEW_MOD else 0)
                return (cnt, nk)
            if col_id == "detail_note":
                return (core.natural_sort_key(item.status_detail), nk)
            return (nk,)

        def _refresh_mp_tree(self) -> None:
            prev = set(self.mp_tree.selection())
            self.mp_tree.delete(*self.mp_tree.get_children())
            flt = self.mp_filter.get()
            kw = self.mp_search_var.get().strip().lower()

            vis = []
            for it in self.mp_items:
                if flt != "all" and it.status != flt:
                    continue
                if kw and kw not in f"{it.modpack.name} {it.mod_id} {it.modpack.folder_name} {it.status_detail}".lower():
                    continue
                vis.append(it)
            vis.sort(key=lambda x: self._mp_sort_key(x, self.mp_sort_col), reverse=self.mp_sort_rev)

            for it in vis:
                chk = "🔒" if it.is_protected_git else ("☑" if it.mod_id in self.mp_checked_ids else "☐")
                ver_cmp = f"{it.local_version_display} → {it.modpack.version or '-'}"
                date_cmp = f"{core.format_mtime(it.local_mtime)} → {core.format_mtime(it.modpack.max_mtime)}"
                diff_txt = it.primary_diff.summary if it.primary_diff else (
                    tr("diff_new_files", count=it.modpack.file_count) if it.status == core.STATUS_NEW_MOD else "-"
                )
                self.mp_tree.insert(
                    "", tk.END, iid=it.mod_id,
                    values=(
                        chk, core.get_status_label(it.status), it.modpack.name, it.mod_id,
                        it.install_mode, ver_cmp, date_cmp, diff_txt, it.status_detail,
                    ),
                    tags=(it.status,),
                )
            restored = [m for m in prev if self.mp_tree.exists(m)]
            if restored:
                self.mp_tree.selection_set(restored)
            self._update_mp_checked_summary()

        def _toggle_mp_check(self, mid: str) -> None:
            it = self.mp_by_id.get(mid)
            if not it or it.is_protected_git:
                return
            if mid in self.mp_checked_ids:
                self.mp_checked_ids.remove(mid)
                chk = "☐"
            else:
                self.mp_checked_ids.add(mid)
                chk = "☑"
            if self.mp_tree.exists(mid):
                self.mp_tree.set(mid, "check", chk)
            self._update_mp_checked_summary()

        def _on_mp_tree_click(self, event) -> None:
            if self.mp_tree.identify_column(event.x) == "#1":
                row = self.mp_tree.identify_row(event.y)
                if row:
                    self._toggle_mp_check(row)

        def _on_mp_tree_space(self, _event) -> None:
            sel = [m for m in self.mp_tree.selection() if m in self.mp_by_id and not self.mp_by_id[m].is_protected_git]
            if not sel:
                return
            any_un = any(m not in self.mp_checked_ids for m in sel)
            for m in sel:
                if any_un:
                    self.mp_checked_ids.add(m)
                    self.mp_tree.set(m, "check", "☑")
                else:
                    self.mp_checked_ids.discard(m)
                    self.mp_tree.set(m, "check", "☐")
            self._update_mp_checked_summary()

        def _select_mp_by_status(self, statuses: Set[str], additive: bool = False) -> None:
            if not additive:
                self.mp_checked_ids.clear()
            for it in self.mp_items:
                if it.status in statuses and not it.is_protected_git:
                    self.mp_checked_ids.add(it.mod_id)
            self._refresh_mp_tree()

        def _clear_mp_selection(self) -> None:
            self.mp_checked_ids.clear()
            self._refresh_mp_tree()

        def _update_mp_checked_summary(self) -> None:
            self.lbl_mp_checked.configure(text=tr("checked_count", count=len(self.mp_checked_ids)))

        def _get_selected_mp(self) -> Optional[core.ComparisonItem]:
            sel = self.mp_tree.selection()
            return self.mp_by_id.get(sel[0]) if sel else None

        def _on_mp_tree_select(self, _event) -> None:
            it = self._get_selected_mp()
            if not it:
                for b in (self.btn_open_mp, self.btn_open_repo, self.btn_open_ud, self.btn_open_mp_stock):
                    b.configure(state="disabled")
                return
            self.btn_open_mp.configure(state="normal")
            self.btn_open_repo.configure(state="normal" if (it.repo_entry or it.repo_git_entries) else "disabled")
            self.btn_open_ud.configure(state="normal" if it.userdata_entry else "disabled")
            self.btn_open_mp_stock.configure(state="normal" if it.stock_entry else "disabled")

            en = (i18n.get_language() == "en")
            lines = [
                f"{tr('col_name'):<10}: {it.modpack.name}",
                f"{tr('col_mod_id'):<10}: {it.mod_id}",
                f"{tr('col_status'):<10}: [{core.get_status_label(it.status)}] {it.status_detail}",
                f"{'Authors' if en else '作者/分类'}: {', '.join(it.modpack.authors) or '-'}  |  {tr('col_category')}: {it.modpack.category or '-'}",
                f"{'Desc' if en else '简介'}     : {it.modpack.description or '-'}",
                "",
                f"[{tr('top_thirdparty')}] Ver={it.modpack.version or '-'} | Files={it.modpack.file_count} | Mod={core.format_mtime_full(it.modpack.max_mtime)}",
                f"  {it.modpack.path}",
            ]
            if it.stock_entry:
                lines.append(f"[{tr('top_game')}] {tr('stock_obsolete_badge') if it.stock_entry.is_obsolete else tr('stock_builtin_badge')} | {it.stock_entry.path}")
            if it.repo_entry:
                lines.append(f"[{tr('top_repo')}] Ver={it.repo_entry.version or '-'} | Mod={core.format_mtime_full(it.repo_entry.max_mtime)} | {it.repo_entry.path}")
            for ge in it.repo_git_entries:
                lines.append(f"[Git] Ver={ge.version or '-'} | Mod={core.format_mtime_full(ge.max_mtime)} | {ge.path}")
            if it.userdata_entry:
                ud = it.userdata_entry
                lk = f" -> {ud.symlink_target}" if ud.is_symlink else ""
                lines.append(f"[{tr('top_install')}] {it.install_mode}{lk} | {ud.path}")
            if it.diff_vs_repo is not None:
                lbl = f"{tr('top_thirdparty')} vs {tr('top_repo') if it.repo_entry else 'Git'}"
                lines.extend(core.format_diff_lines(lbl, it.diff_vs_repo))
            if it.diff_vs_userdata is not None and it.diff_vs_userdata is not it.diff_vs_repo:
                lines.extend(core.format_diff_lines(f"{tr('top_thirdparty')} vs {tr('top_install')}", it.diff_vs_userdata))
            self._set_text(self.txt_mp_detail, lines)

        def _open_selected_mp(self) -> None:
            it = self._get_selected_mp()
            if it:
                core.open_in_explorer(it.modpack.path)

        def _open_selected_repo(self) -> None:
            it = self._get_selected_mp()
            if not it:
                return
            if it.repo_entry:
                core.open_in_explorer(it.repo_entry.path)
            elif it.repo_git_entries:
                core.open_in_explorer(it.repo_git_entries[0].path)

        def _open_selected_ud(self) -> None:
            it = self._get_selected_mp()
            if it and it.userdata_entry:
                core.open_in_explorer(it.userdata_entry.path)

        def _open_selected_mp_stock(self) -> None:
            it = self._get_selected_mp()
            if it and it.stock_entry:
                core.open_in_explorer(it.stock_entry.path)

        def _on_mp_execute_clicked(self) -> None:
            if self._busy:
                return
            selected = [self.mp_by_id[m] for m in self.mp_checked_ids if m in self.mp_by_id and not self.mp_by_id[m].is_protected_git]
            if not selected:
                messagebox.showinfo(tr("dlg_tip"), tr("mp_msg_no_sel"))
                return
            do_repo = self.var_opt_repo.get()
            do_ud = self.var_opt_ud.get()
            do_bkp = self.var_opt_backup.get()
            if not do_repo and not do_ud:
                messagebox.showwarning(tr("dlg_tip"), tr("mp_msg_no_target"))
                return
            if do_repo and not os.path.isdir(self.var_repo.get().strip()):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("mp_err_repo"))
                return
            if do_ud and not os.path.isdir(self.var_userdata.get().strip()):
                messagebox.showerror(tr("dlg_dir_invalid"), tr("mp_err_ud"))
                return
            if not messagebox.askyesno(tr("mp_confirm_title"), tr("mp_confirm_msg", count=len(selected))):
                return

            self._save_current_config()
            self.mp_notebook.select(1)
            self._append_text(self.txt_mp_log, "=" * 64)
            self._append_text(self.txt_mp_log, f"Update ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("mp_busy"))
            git_roots = self.snapshot.repo_git_roots if self.snapshot else []
            bkp_root = core.resolve_backup_dir(self.cfg)

            def worker() -> None:
                ok, err, bkp = core.execute_updates(
                    selected, self.cfg["mod_repo_dir"], self.cfg["userdata_mods_dir"],
                    bkp_root, git_roots, do_repo, do_ud, do_bkp,
                    log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_mp_log, t)),
                )
                self.after(0, lambda: self._on_mp_execute_done(ok, err, bkp))

            threading.Thread(target=worker, daemon=True).start()

        def _on_mp_execute_done(self, ok: int, err: int, bkp: Optional[str]) -> None:
            self._append_text(self.txt_mp_log, f"Done: OK={ok}, ERR={err}")
            self._set_busy(False, f"{tr('dlg_done')}: OK={ok}, ERR={err}")
            msg = tr("mp_done_msg", ok=ok, err=err) + (tr("bn_done_bkp", path=bkp) if bkp else "")
            (messagebox.showwarning if err else messagebox.showinfo)(tr("dlg_done"), msg)
            self.start_scan()

        # ==================== Tab 5 Interactions (Built-in Overlap) ====================

        def _on_builtin_heading_click(self, col_id: str) -> None:
            if self.builtin_sort_col == col_id:
                self.builtin_sort_rev = not self.builtin_sort_rev
            else:
                self.builtin_sort_col = col_id
                self.builtin_sort_rev = False
            self._update_heading_arrows(self.builtin_tree, self.builtin_col_headings, self.builtin_sort_col, self.builtin_sort_rev)
            self._refresh_builtin_tree()

        def _builtin_sort_key(self, item: core.BuiltinOverlapItem, col_id: str):
            nk = core.natural_sort_key(item.external.name)
            if col_id == "check":
                rank = 2 if not item.can_delete else (0 if item.uid in self.builtin_checked_uids else 1)
                return (rank, core.BUILTIN_SRC_META[item.source_type][1], nk)
            if col_id == "source":
                return (core.BUILTIN_SRC_META[item.source_type][1], 1 if item.is_stock_obsolete else 0, nk)
            if col_id == "kind":
                return (core.natural_sort_key(item.kind_label), nk)
            if col_id == "stock_state":
                return (1 if item.is_stock_obsolete else 0, nk)
            if col_id == "name":
                return (nk, core.natural_sort_key(item.mod_id))
            if col_id == "mod_id":
                return (core.natural_sort_key(item.mod_id), nk)
            if col_id == "ver_cmp":
                return (core.natural_sort_key(item.external.version), core.natural_sort_key(item.stock.version), nk)
            if col_id == "date_cmp":
                return (item.external.max_mtime, item.stock.max_mtime, nk)
            if col_id == "diff_summary":
                d = item.diff_vs_stock
                return ((len(d.added) + len(d.modified) + len(d.removed)) if d else 0, nk)
            if col_id == "note":
                return (core.natural_sort_key(item.note), nk)
            return (nk,)

        def _refresh_builtin_tree(self) -> None:
            prev = set(self.builtin_tree.selection())
            self.builtin_tree.delete(*self.builtin_tree.get_children())
            flt = self.builtin_filter.get()
            kw = self.builtin_search_var.get().strip().lower()

            vis = []
            for it in self.builtin_items:
                if flt != "all" and it.source_type != flt:
                    continue
                if kw and kw not in f"{it.external.name} {it.mod_id} {it.external.folder_name} {it.stock.folder_name} {it.note}".lower():
                    continue
                vis.append(it)
            vis.sort(key=lambda x: self._builtin_sort_key(x, self.builtin_sort_col), reverse=self.builtin_sort_rev)

            for it in vis:
                chk = "🔒" if not it.can_delete else ("☑" if it.uid in self.builtin_checked_uids else "☐")
                st_txt = tr("stock_obsolete_badge") if it.is_stock_obsolete else tr("stock_builtin_badge")
                ver_cmp = f"{it.external.version or '-'} → {it.stock.version or '-'}"
                date_cmp = f"{core.format_mtime(it.external.max_mtime)} → {core.format_mtime(it.stock.max_mtime)}"
                diff_txt = it.diff_vs_stock.summary if it.diff_vs_stock else "-"
                self.builtin_tree.insert(
                    "", tk.END, iid=it.uid,
                    values=(
                        chk, it.source_label, it.kind_label, st_txt, it.external.name,
                        it.mod_id, ver_cmp, date_cmp, diff_txt, it.note,
                    ),
                    tags=(it.row_tag,),
                )
            restored = [u for u in prev if self.builtin_tree.exists(u)]
            if restored:
                self.builtin_tree.selection_set(restored)
            self._update_builtin_checked_summary()

        def _toggle_builtin_check(self, uid: str) -> None:
            it = self.builtin_by_uid.get(uid)
            if not it or not it.can_delete:
                return
            if uid in self.builtin_checked_uids:
                self.builtin_checked_uids.remove(uid)
                chk = "☐"
            else:
                self.builtin_checked_uids.add(uid)
                chk = "☑"
            if self.builtin_tree.exists(uid):
                self.builtin_tree.set(uid, "check", chk)
            self._update_builtin_checked_summary()

        def _on_builtin_tree_click(self, event) -> None:
            if self.builtin_tree.identify_column(event.x) == "#1":
                row = self.builtin_tree.identify_row(event.y)
                if row:
                    self._toggle_builtin_check(row)

        def _on_builtin_tree_space(self, _event) -> None:
            sel = [u for u in self.builtin_tree.selection() if u in self.builtin_by_uid and self.builtin_by_uid[u].can_delete]
            if not sel:
                return
            any_un = any(u not in self.builtin_checked_uids for u in sel)
            for u in sel:
                if any_un:
                    self.builtin_checked_uids.add(u)
                    self.builtin_tree.set(u, "check", "☑")
                else:
                    self.builtin_checked_uids.discard(u)
                    self.builtin_tree.set(u, "check", "☐")
            self._update_builtin_checked_summary()

        def _select_builtin_userdata(self) -> None:
            self.builtin_checked_uids = {
                o.uid for o in self.builtin_items
                if o.source_type == core.SRC_USERDATA and o.can_delete and not o.is_stock_obsolete
            }
            self._refresh_builtin_tree()

        def _select_builtin_all_safe(self) -> None:
            self.builtin_checked_uids = {
                o.uid for o in self.builtin_items
                if o.source_type in (core.SRC_USERDATA, core.SRC_MOD_REPO) and o.can_delete and not o.is_stock_obsolete
            }
            self._refresh_builtin_tree()

        def _clear_builtin_selection(self) -> None:
            self.builtin_checked_uids.clear()
            self._refresh_builtin_tree()

        def _update_builtin_checked_summary(self) -> None:
            self.lbl_builtin_checked.configure(text=tr("checked_count", count=len(self.builtin_checked_uids)))

        def _get_selected_builtin(self) -> Optional[core.BuiltinOverlapItem]:
            sel = self.builtin_tree.selection()
            return self.builtin_by_uid.get(sel[0]) if sel else None

        def _on_builtin_tree_select(self, _event) -> None:
            it = self._get_selected_builtin()
            if not it:
                self.btn_open_b_ext.configure(state="disabled")
                self.btn_open_b_stock.configure(state="disabled")
                return
            self.btn_open_b_ext.configure(state="normal")
            self.btn_open_b_stock.configure(state="normal")
            ext, stk = it.external, it.stock
            lk = f" -> {ext.symlink_target}" if ext.is_symlink else ""
            lines = [
                f"{tr('col_name'):<12}: {ext.name}",
                f"{tr('col_mod_id'):<12}: {it.mod_id} (Stock ID: {it.matched_stock_id})",
                f"{tr('col_stock_state'):<12}: {tr('stock_obsolete_badge') if it.is_stock_obsolete else tr('stock_builtin_badge')}",
                f"{tr('col_source'):<12}: {it.source_label} | {it.kind_label}",
                f"{tr('col_advice'):<12}: {it.note}",
                "",
                f"[External] Ver={ext.version or '-'} | Mod={core.format_mtime_full(ext.max_mtime)} | {ext.path}{lk}",
                f"[Built-in] Ver={stk.version or '-'} | Mod={core.format_mtime_full(stk.max_mtime)} | {stk.path}",
            ]
            lines.extend(core.format_diff_lines("External vs Built-in", it.diff_vs_stock))
            self._set_text(self.txt_builtin_detail, lines)

        def _open_selected_b_ext(self) -> None:
            it = self._get_selected_builtin()
            if it:
                core.open_in_explorer(it.external.path)

        def _open_selected_b_stock(self) -> None:
            it = self._get_selected_builtin()
            if it:
                core.open_in_explorer(it.stock.path)

        def _on_cleanup_clicked(self) -> None:
            if self._busy:
                return
            selected = [self.builtin_by_uid[u] for u in self.builtin_checked_uids if u in self.builtin_by_uid and self.builtin_by_uid[u].can_delete]
            if not selected:
                messagebox.showinfo(tr("dlg_tip"), tr("bi_msg_no_sel"))
                return
            if not messagebox.askyesno(tr("bi_confirm_title"), tr("bi_confirm_msg", count=len(selected))):
                return
            self._save_current_config()
            self.builtin_notebook.select(1)
            self._append_text(self.txt_builtin_log, "=" * 64)
            self._append_text(self.txt_builtin_log, f"Cleanup ({datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')})")
            self._set_busy(True, tr("bi_busy"))
            git_roots = self.snapshot.repo_git_roots if self.snapshot else []
            bkp_root = core.resolve_backup_dir(self.cfg)

            def worker() -> None:
                ok, err, bkp = core.execute_builtin_cleanup(
                    selected, bkp_root, git_roots, self.var_opt_backup.get(),
                    log_cb=lambda m: self.after(0, lambda t=m: self._append_text(self.txt_builtin_log, t)),
                )
                self.after(0, lambda: self._on_cleanup_done(ok, err, bkp))

            threading.Thread(target=worker, daemon=True).start()

        def _on_cleanup_done(self, ok: int, err: int, bkp: Optional[str]) -> None:
            self._append_text(self.txt_builtin_log, f"Cleanup done: OK={ok}, ERR={err}")
            self._set_busy(False, f"{tr('dlg_done')}: OK={ok}, ERR={err}")
            msg = tr("bi_done_msg", ok=ok, err=err) + (tr("bn_done_bkp", path=bkp) if bkp else "")
            (messagebox.showwarning if err else messagebox.showinfo)(tr("dlg_done"), msg)
            self.start_scan()

    app = ModManagerApp()
    app.mainloop()


def run_cli_report(lang: Optional[str] = None) -> None:
    cfg = core.load_config()
    i18n.set_language(lang or cfg.get("language", ""))
    stock_dir = core.resolve_stock_mods_dir(cfg.get("game_dir", ""))
    snap = core.scan_workspace(
        cfg.get("modpack_dir", ""),
        cfg.get("mod_repo_dir", ""),
        cfg.get("userdata_mods_dir", ""),
        stock_dir,
        excluded_repo_dirs=cfg.get("excluded_repo_dirs", []),
    )
    print(f"=== Workspace ({i18n.get_language()}) ===")
    excl_note = f", {len(snap.excluded_repo_dirs)} excluded" if snap.excluded_repo_dirs else ""
    print(f"  {tr('top_repo')}: {sum(len(v) for v in snap.repo_by_id.values())} mods ({len(snap.repo_git_roots)} Git repos{excl_note})")
    print(f"  {tr('top_install')}: {len(snap.ud_mods)} valid | {len(snap.ud_broken_links)} broken")
    print(f"  {tr('top_game')}: {len(snap.stock_mods)} built-in ({stock_dir or 'unset'}) | {len(snap.builtin_overlaps)} overlaps")

    mods, fetched_at = core.fetch_bn_registry(cfg.get("proxy_url", ""), cache_dir=core.resolve_cache_dir(cfg))
    bn_view = core.build_bn_registry_view(mods, snap, core.load_registry_state())
    by_st = defaultdict(int)
    for it in bn_view:
        by_st[it.status] += 1
    print(f"\n=== BN Registry ({fetched_at}, {len(bn_view)} active mods) ===")
    for k in core.BN_STATUS_META:
        print(f"  {core.get_bn_status_label(k)}: {by_st[k]}")


def main() -> None:
    parser = argparse.ArgumentParser(description=tr("app_title"))
    parser.add_argument("--cli", action="store_true", help="Run read-only diagnostic summary")
    parser.add_argument("--lang", choices=["zh", "en"], default=None, help="Override display language (zh/en)")
    args = parser.parse_args()
    if args.cli:
        run_cli_report(args.lang)
    else:
        if args.lang:
            i18n.set_language(args.lang)
        launch_gui()


if __name__ == "__main__":
    main()
