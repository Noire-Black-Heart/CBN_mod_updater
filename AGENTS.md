# CBN Mod Manager — Project Architecture & Developer Context

This file preserves the architectural decisions, safety invariants, and platform-specific lessons learned for **Cataclysm: Bright Nights Mod Manager (`CBN_mod_updater`)**, so any new development session or contributor can continue seamlessly.

## 1. Project Scope & Core Principles

- **Target Game:** Exclusively **Cataclysm: Bright Nights (CBN)** (`mods.cataclysmbn.org` registry, `<BN Game Dir>/data/mods` layout). Do not assume CDDA mainline compatibility.
- **Zero Hard Dependencies:** Pure Python **3.10+** standard library + `tkinter` (`ttk`). Never add mandatory third-party packages requiring `pip install`. (`certifi` is an optional opportunistic import with graceful fallback.)
- **Core Workflow:** Central **Local Mod Repo** (`mod_repo`) + **Directory Symlink / Junction** installation into **Mod Install Dir** (`userdata/mods` or `<game>/mods`).
- **Open-Source Privacy Hygiene:** Never hardcode personal filesystem paths, usernames, or local modpack names in tracked files. All user-specific state (`config.json`, `registry_state.json`, `bn_registry_cache.json`, `_cache/`, `_tmp/`, `_backups/`) is excluded via `.gitignore`.

## 2. Module Layout

| File | Responsibility |
| :--- | :--- |
| `mod_updater.py` | Tkinter GUI (6 tabs + top toolbar + right-click context menu on all 5 treeviews) and `--cli` / `--lang` entry point. |
| `mod_core.py` | Core engine: config & path resolvers, workspace scanner, SHA-256 content diffing, BN Official Registry client & smart ZIP extractor, symlink/junction manager, Git repo manager (`clone`/`fetch`/`pull`/safe delete), built-in overlap detector, backup & cache helpers. |
| `mod_i18n.py` | Bilingual (`zh` / `en`) translation dictionary (`TRANSLATIONS`), OS language auto-detection (`detect_system_language`), and `tr(key, **kwargs)`. |
| `启动Mod更新工具.bat` | Windows silent launcher (`pythonw` with `python` fallback). |

## 3. Non-Negotiable Safety Invariants & Windows Lessons

1. **Symlink-Safe Uninstallation (`safe_remove_reparse_point`):**
   - Never recursively delete a symlink or junction (`shutil.rmtree` on Windows can destroy target source files—the exact hazard present in some launchers). Always verify `is_reparse_point()` and remove only the link stub via `os.unlink` / `os.rmdir`.
2. **Admin-Free Windows Links (`create_dir_link`):**
   - Attempt relative `os.symlink(..., target_is_directory=True)` first. On Windows `WinError 1314` (no Developer Mode / Admin), seamlessly fall back to `cmd /c mklink /J` with `CREATE_NO_WINDOW`.
   - **Encoding Pitfall:** Do **not** pass `text=True` to `subprocess.run` for Windows `cmd` / `mklink`; decode raw `bytes` using `gb18030` (`errors="replace"`) to prevent `UnicodeDecodeError` on Chinese Windows locales.
3. **Git Repository Write Protection:**
   - Third-party modpack updates and built-in overlap cleanups must **never** overwrite or delete files inside a `.git` repository (`match_git_root`).
   - Deleting a local Git repo in Tab 3 must first unlink any game symlinks pointing inside that repo so no broken links remain.
4. **Backup Before Replace & Clean Swaps:**
   - Updating real directories backs up the previous version first (configurable) and performs a clean remove-and-copy rather than dirty file-merge overwrites.
5. **Graceful Empty / Missing Directories:**
   - All 4 configured directories (`mod_repo_dir`, `userdata_mods_dir`, `game_dir`, `modpack_dir`) may be blank or non-existent without blocking startup scans or raising modal errors.
6. **BN Official Registry & Smart Partial Extraction:**
   - Source: `https://mods.cataclysmbn.org/generated/mods.json` (filter out `"yanked" in entry` and `package_type != "mod"`).
   - Individual mod web page: `https://mods.cataclysmbn.org/mods/{reg_id}/`.
   - `_extract_zip_smart()` extracts only members matching `extract_path` to avoid unpacking 500MB+ unrelated monorepo assets (e.g., soundpacks).
   - **SSL Pitfall:** Windows Python SSL can fail on `codeload.github.com` (`unable to get issuer certificate`). `_build_ssl_context()` combines `certifi.where()` (if available) + `load_default_certs()`, and `_http_get_bytes()` falls back to Windows `curl.exe -fsSL` (Schannel) while honoring `proxy_url`.
7. **Mod Metadata Parsing:**
   - Strip Cataclysm `<color_...>` tags (`strip_tags()`) from `name`, `description`, **and `version`** fields in `modinfo.json`.
   - Deep-scan nested sub-mods inside multi-modpack Git repos (e.g., Kenan, Rogall) while respecting `IGNORED_DIRS`.

## 4. UI & i18n Conventions

- **Hot Language Switching:** The language selector (`🌐`) lives in the top-right toolbar left of the Settings button. Changing language rebuilds widgets in-place without restarting, saves `config.json`, and preserves the active notebook tab.
- **Translation Parity:** Every new user-facing string must be added to **both** `TRANSLATIONS["zh"]` and `TRANSLATIONS["en"]` in `mod_i18n.py` with identical key names and `{placeholder}` variables.
- **Terminology:** Keep top-bar label as `Mod Install Dir` / `Mod安装目录` (never bare `Install Dir`) so it is never confused with `BN Game`.
- **Context Menu:** All 5 Treeviews (`bn_tree`, `local_tree`, `git_tree`, `mp_tree`, `builtin_tree`) share `_show_tree_context_menu` with 3 actions: Open BN Mod Page, Open GitHub Page, and Open in File Explorer (unavailable actions are disabled/grayed out). `extract_github_url()` ensures `.zip` archive URLs normalize to browsable GitHub repo pages.

## 5. Quick Verification Commands

```powershell
# 1. Syntax check
python -m py_compile mod_i18n.py mod_core.py mod_updater.py

# 2. CLI smoke test in both languages
python mod_updater.py --cli --lang en
python mod_updater.py --cli --lang zh
```
