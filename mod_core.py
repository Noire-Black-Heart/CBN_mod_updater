#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CDDA / CBN Mod 管家核心引擎（纯 Python 标准库，无第三方依赖）。

包含：
1. 本地扫描与三方整合包比对引擎（新整合包 vs mod_repo vs userdata/mods）。
2. 本体内置 data/mods 重合检测与安全清理引擎。
3. Bright Nights 官方在线 Mod 站（https://mods.cataclysmbn.org/generated/mods.json）
   拉取、版本/SHA 在线更新检测、ZIP 下载（支持同仓库复用与 extract_path 精准解压）与入库。
4. 本地 Mod 软连接管家：一键符号链接安装（优先相对 Symlink，权限不足自动无感回退 Junction）、
   安全卸载（绝不删除源文件）、实体副本转软连接、断链清理。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import re
import shutil
import ssl
import stat
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Set, Tuple

import mod_i18n as i18n
from mod_i18n import tr

# ---------------------------------------------------------------------------
# 常量与默认配置
# ---------------------------------------------------------------------------

BN_REGISTRY_URL = "https://mods.cataclysmbn.org/generated/mods.json"
BN_MODS_WEB_URL = "https://mods.cataclysmbn.org/mods/"

CONFIG_FILENAME = "config.json"
REGISTRY_CACHE_FILENAME = "bn_registry_cache.json"
REGISTRY_STATE_FILENAME = "registry_state.json"

DEFAULT_CONFIG = {
    "mod_repo_dir": "",
    "userdata_mods_dir": "",
    "game_dir": "",
    "modpack_dir": "",
    "backup_root_dir": "",
    "cache_dir": "",
    "proxy_url": "",
    "language": "",
    "update_mod_repo": True,
    "update_userdata_copies": True,
    "create_backup": True,
    "excluded_repo_dirs": [],
}

IGNORED_DIRS = {".git", "__pycache__", ".svn", ".hg"}
IGNORED_FILES = {"thumbs.db", ".ds_store", "desktop.ini"}

# Tab: 整合包比对状态
STATUS_INSTALLED_UPDATE = "installed_update"
STATUS_REPO_UPDATE = "repo_update"
STATUS_NEW_MOD = "new_mod"
STATUS_GIT_MANAGED = "git_managed"
STATUS_UP_TO_DATE = "up_to_date"

STATUS_META = {
    STATUS_INSTALLED_UPDATE: ("st_installed_update", 0, "#C62828", "#FFEBEE"),
    STATUS_REPO_UPDATE:      ("st_repo_update",      1, "#E65100", "#FFF3E0"),
    STATUS_NEW_MOD:          ("st_new_mod",          2, "#1565C0", "#E3F2FD"),
    STATUS_GIT_MANAGED:      ("st_git_managed",      3, "#6A1B9A", "#F3E5F5"),
    STATUS_UP_TO_DATE:       ("st_up_to_date",       4, "#2E7D32", "#F1F8E9"),
}

# Tab: BN 官方站状态
BN_ST_UPDATE = "bn_update"
BN_ST_UNTRACKED = "bn_untracked"
BN_ST_INSTALLED_OK = "bn_installed_ok"
BN_ST_REPO_OK = "bn_repo_ok"
BN_ST_BUILTIN = "bn_builtin"
BN_ST_GIT = "bn_git"
BN_ST_AVAILABLE = "bn_available"

BN_STATUS_META = {
    BN_ST_UPDATE:       ("bn_st_update",       0, "#C62828", "#FFEBEE"),
    BN_ST_UNTRACKED:    ("bn_st_untracked",    1, "#E65100", "#FFF3E0"),
    BN_ST_INSTALLED_OK: ("bn_st_installed_ok", 2, "#2E7D32", "#F1F8E9"),
    BN_ST_REPO_OK:      ("bn_st_repo_ok",      3, "#00695C", "#E0F2F1"),
    BN_ST_BUILTIN:      ("bn_st_builtin",      4, "#5D4037", "#EFEBE9"),
    BN_ST_GIT:          ("bn_st_git",          5, "#6A1B9A", "#F3E5F5"),
    BN_ST_AVAILABLE:    ("bn_st_available",    6, "#1565C0", "#FFFFFF"),
}

# Tab: 本地 Mod 软连接管家状态
LOCAL_ST_BROKEN = "local_broken"
LOCAL_ST_SYMLINK = "local_symlink"
LOCAL_ST_COPY = "local_copy"
LOCAL_ST_REPO_ONLY = "local_repo_only"

LOCAL_STATUS_META = {
    LOCAL_ST_BROKEN:    ("local_st_broken",    0, "#C62828", "#FFEBEE"),
    LOCAL_ST_SYMLINK:   ("local_st_symlink",   1, "#2E7D32", "#F1F8E9"),
    LOCAL_ST_COPY:      ("local_st_copy",      2, "#E65100", "#FFF3E0"),
    LOCAL_ST_REPO_ONLY: ("local_st_repo_only", 3, "#455A64", "#FFFFFF"),
}

# Tab: 本体内置重合来源
SRC_USERDATA = "userdata"
SRC_MOD_REPO = "mod_repo"
SRC_MOD_REPO_GIT = "mod_repo_git"
SRC_MODPACK = "modpack"

BUILTIN_SRC_META = {
    SRC_USERDATA:     ("src_userdata",     0),
    SRC_MOD_REPO:     ("src_mod_repo",     1),
    SRC_MODPACK:      ("src_modpack",      2),
    SRC_MOD_REPO_GIT: ("src_mod_repo_git", 3),
}


def get_status_label(key: str) -> str:
    return tr(STATUS_META[key][0])


def get_bn_status_label(key: str) -> str:
    return tr(BN_STATUS_META[key][0])


def get_local_status_label(key: str) -> str:
    return tr(LOCAL_STATUS_META[key][0])


def get_builtin_src_label(key: str) -> str:
    return tr(BUILTIN_SRC_META[key][0])

BUILTIN_TAG_STYLES = {
    "builtin_userdata": ("#C62828", "#FFEBEE"),
    "builtin_local":    ("#E65100", "#FFF3E0"),
    "builtin_obsolete": ("#1565C0", "#E3F2FD"),
    "builtin_git":      ("#6A1B9A", "#F3E5F5"),
}

HTML_TAG_RE = re.compile(r"<[^<>]+>")
NATURAL_SPLIT_RE = re.compile(r"(\d+)")
INVALID_FS_CHARS_RE = re.compile(r'[<>:"/\\|?*]+')


# ---------------------------------------------------------------------------
# 数据结构
# ---------------------------------------------------------------------------

@dataclass
class ModEntry:
    mod_id: str
    name: str
    raw_name: str
    version: str
    description: str
    authors: List[str]
    category: str
    path: str
    folder_name: str
    is_obsolete: bool = False
    is_git: bool = False
    git_root: Optional[str] = None
    is_symlink: bool = False
    symlink_target: Optional[str] = None
    resolved_path: str = ""
    file_hashes: Dict[str, Tuple[str, int, float]] = field(default_factory=dict)
    max_mtime: float = 0.0
    file_count: int = 0
    total_size: int = 0
    hashes_computed: bool = False


@dataclass
class BrokenLinkEntry:
    path: str
    folder_name: str
    symlink_target: Optional[str]


@dataclass
class DiffResult:
    identical: bool
    added: List[str] = field(default_factory=list)
    modified: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)

    @property
    def summary(self) -> str:
        if self.identical:
            return tr("diff_identical")
        parts = []
        if self.added:
            parts.append(f"+{len(self.added)}")
        if self.modified:
            parts.append(f"~{len(self.modified)}")
        if self.removed:
            parts.append(f"-{len(self.removed)}")
        return " ".join(parts) if parts else tr("diff_changed")


@dataclass
class ComparisonItem:
    mod_id: str
    modpack: ModEntry
    status: str
    status_detail: str
    repo_entry: Optional[ModEntry] = None
    repo_git_entries: List[ModEntry] = field(default_factory=list)
    userdata_entry: Optional[ModEntry] = None
    stock_entry: Optional[ModEntry] = None
    install_mode: str = ""
    diff_vs_repo: Optional[DiffResult] = None
    diff_vs_userdata: Optional[DiffResult] = None
    needs_repo_update: bool = False
    needs_userdata_update: bool = False
    is_protected_git: bool = False

    @property
    def primary_diff(self) -> Optional[DiffResult]:
        if self.diff_vs_userdata is not None and not self.diff_vs_userdata.identical:
            return self.diff_vs_userdata
        if self.diff_vs_repo is not None:
            return self.diff_vs_repo
        return self.diff_vs_userdata

    @property
    def local_version_display(self) -> str:
        vers = []
        if self.userdata_entry and self.userdata_entry.version:
            vers.append(f"{tr('ver_game_prefix')}{self.userdata_entry.version}")
        if self.repo_entry and self.repo_entry.version:
            if not (self.userdata_entry and self.userdata_entry.version == self.repo_entry.version):
                vers.append(f"{tr('ver_repo_prefix')}{self.repo_entry.version}")
        elif self.repo_git_entries and self.repo_git_entries[0].version:
            if not (self.userdata_entry and self.userdata_entry.version == self.repo_git_entries[0].version):
                vers.append(f"Git:{self.repo_git_entries[0].version}")
        if not vers:
            if self.userdata_entry or self.repo_entry or self.repo_git_entries:
                return "-"
            return tr("ver_none")
        if len(vers) == 1:
            return vers[0].split(":", 1)[1]
        return " / ".join(vers)

    @property
    def local_mtime(self) -> float:
        if self.userdata_entry and self.userdata_entry.max_mtime > 0:
            return self.userdata_entry.max_mtime
        if self.repo_entry and self.repo_entry.max_mtime > 0:
            return self.repo_entry.max_mtime
        if self.repo_git_entries and self.repo_git_entries[0].max_mtime > 0:
            return self.repo_git_entries[0].max_mtime
        return 0.0


@dataclass
class BuiltinOverlapItem:
    uid: str
    mod_id: str
    matched_stock_id: str
    source_type: str
    source_label: str
    kind_label: str
    external: ModEntry
    stock: ModEntry
    is_stock_obsolete: bool
    diff_vs_stock: Optional[DiffResult]
    can_delete: bool
    note: str
    row_tag: str


@dataclass
class BNRegistryMod:
    reg_id: str
    display_name: str
    short_description: str
    description: str
    authors: List[str]
    categories: List[str]
    tags: List[str]
    homepage: str
    version: str
    last_updated: str
    source_type: str
    download_url: str
    commit_sha: str
    extract_path: str
    uses_lua: bool
    dependencies: Dict[str, str]
    conflicts: List[str]
    license_name: str


@dataclass
class BNRegistryViewItem:
    reg: BNRegistryMod
    status: str
    status_detail: str
    game_state: str
    repo_entry: Optional[ModEntry] = None
    repo_git_entries: List[ModEntry] = field(default_factory=list)
    userdata_entry: Optional[ModEntry] = None
    stock_entry: Optional[ModEntry] = None
    tracked_state: Optional[dict] = None
    is_protected_git: bool = False
    has_update: bool = False


@dataclass
class LocalModItem:
    uid: str
    mod_id: str
    name: str
    version: str
    category: str
    status: str
    origin_label: str
    install_mode: str
    repo_entry: Optional[ModEntry] = None
    userdata_entry: Optional[ModEntry] = None
    broken_link: Optional[BrokenLinkEntry] = None
    stock_entry: Optional[ModEntry] = None
    registry_id: Optional[str] = None
    note: str = ""


# ---------------------------------------------------------------------------
# 通用工具函数
# ---------------------------------------------------------------------------

def get_app_dir() -> str:
    return os.path.dirname(os.path.abspath(__file__))


def strip_tags(text: str) -> str:
    if not isinstance(text, str):
        return str(text)
    return HTML_TAG_RE.sub("", text).strip()


def normalize_id_key(mod_id: str) -> str:
    """用于跨源模糊匹配（忽略大小写、空格/横线/下划线差异）。"""
    return re.sub(r"[\s\-_]+", "", (mod_id or "").strip().lower())


def sanitize_folder_name(name: str) -> str:
    cleaned = INVALID_FS_CHARS_RE.sub("_", (name or "").strip()).strip(". ")
    return cleaned or "unnamed_mod"


def natural_sort_key(text: str) -> Tuple[Tuple[int, int, str], ...]:
    parts = NATURAL_SPLIT_RE.split((text or "").strip().lower())
    key: List[Tuple[int, int, str]] = []
    for part in parts:
        if not part:
            continue
        if part.isdigit():
            key.append((0, int(part), ""))
        else:
            key.append((1, 0, part))
    return tuple(key)


def clean_win_prefix(path: str) -> str:
    if path.startswith("\\\\?\\"):
        return path[4:]
    return path


def norm_path(path: str) -> str:
    return os.path.normcase(os.path.abspath(clean_win_prefix(path)))


def is_subpath(child: str, parent: str) -> bool:
    if not child or not parent:
        return False
    nc = norm_path(child)
    np = norm_path(parent)
    return nc == np or nc.startswith(np + os.sep)


def normalize_excluded_entry(path_or_rel: str, repo_dir: str = "") -> str:
    """
    将用户配置或选择的屏蔽子目录规整为相对于 mod_repo_dir 的 POSIX 相对路径（如 'Cata-Rogall-Modpack/DDA'）。
    若传入路径就是 repo_dir 本身、或不在 repo_dir 内部的绝对路径，则返回空字符串以防误屏蔽整个仓库。
    """
    raw = (path_or_rel or "").strip().strip('"')
    if not raw:
        return ""

    if os.path.isabs(raw):
        if repo_dir:
            if not is_subpath(raw, repo_dir) or norm_path(raw) == norm_path(repo_dir):
                return ""
            rel = os.path.relpath(clean_win_prefix(os.path.abspath(raw)), clean_win_prefix(os.path.abspath(repo_dir)))
        else:
            return clean_win_prefix(os.path.normpath(raw)).replace("\\", "/")
    else:
        rel = raw

    parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
    if not parts or any(p == ".." for p in parts):
        return ""
    return "/".join(parts)


def dedupe_excluded_entries(entries: Optional[List[str]], repo_dir: str = "") -> List[str]:
    if not isinstance(entries, list):
        return []
    seen: Set[str] = set()
    out: List[str] = []
    for item in entries:
        if not isinstance(item, str):
            continue
        normed = normalize_excluded_entry(item, repo_dir=repo_dir)
        if not normed:
            continue
        key = normed.lower()
        if key not in seen:
            seen.add(key)
            out.append(normed)
    out.sort(key=natural_sort_key)
    return out


def resolve_excluded_dir_paths(repo_dir: str, excluded_entries: Optional[List[str]]) -> List[str]:
    """将配置中的屏蔽相对路径解析为规范化的绝对路径列表（用于 os.walk 剪枝）。"""
    if not repo_dir or not excluded_entries:
        return []
    abs_repo = clean_win_prefix(os.path.abspath(repo_dir))
    resolved: List[str] = []
    seen: Set[str] = set()
    for raw in excluded_entries:
        if not isinstance(raw, str) or not raw.strip():
            continue
        s = raw.strip()
        if os.path.isabs(s):
            cand = clean_win_prefix(os.path.abspath(s))
        else:
            cand = clean_win_prefix(os.path.abspath(os.path.join(abs_repo, s.replace("/", os.sep))))
        if not is_subpath(cand, abs_repo) or norm_path(cand) == norm_path(abs_repo):
            continue
        nk = norm_path(cand)
        if nk not in seen:
            seen.add(nk)
            resolved.append(cand)
    return resolved


def is_path_excluded(path: str, excluded_abs_paths: List[str]) -> bool:
    if not excluded_abs_paths or not path:
        return False
    for ex in excluded_abs_paths:
        if is_subpath(path, ex):
            return True
    return False


def list_subdirs_with_mod_counts(base_dir: str) -> List[Tuple[str, str, int]]:
    """
    列出指定目录下的直接非隐藏子目录，并统计各自包含的有效 Mod 数量（modinfo.json）。
    返回: [(subdir_name, abs_path, mod_count), ...]
    """
    result: List[Tuple[str, str, int]] = []
    if not base_dir or not os.path.isdir(base_dir):
        return result

    try:
        entries = list(os.scandir(base_dir))
    except OSError:
        return result

    for sc in entries:
        if not sc.is_dir(follow_symlinks=False):
            continue
        name = sc.name
        if name.lower() in IGNORED_DIRS or name.startswith("."):
            continue
        cnt = 0
        for root, dirs, files in os.walk(sc.path, followlinks=False):
            dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRS]
            if "modinfo.json" in files:
                if load_modinfo(os.path.join(root, "modinfo.json")) is not None:
                    cnt += 1
                dirs.clear()
        result.append((name, sc.path, cnt))

    result.sort(key=lambda x: natural_sort_key(x[0]))
    return result


def get_parent_repo_relpath_if_nested(mod_path: str, repo_dir: str) -> Optional[str]:
    """
    如果 mod_path 位于 mod_repo_dir 的多层子目录中（例如 RepoPack/DDA/SomeMod，相对路径段数 >= 3），
    返回其直接父目录相对于 mod_repo_dir 的 POSIX 路径（如 'RepoPack/DDA'）；否则返回 None。
    """
    if not mod_path or not repo_dir:
        return None
    if not is_subpath(mod_path, repo_dir) or norm_path(mod_path) == norm_path(repo_dir):
        return None
    rel = os.path.relpath(clean_win_prefix(os.path.abspath(mod_path)), clean_win_prefix(os.path.abspath(repo_dir)))
    parts = [p for p in rel.replace("\\", "/").split("/") if p and p != "."]
    if len(parts) < 3:
        return None
    return "/".join(parts[:-1])


def format_mtime(ts: float) -> str:
    if not ts or ts <= 0:
        return "-"
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


def format_mtime_full(ts: float) -> str:
    if not ts or ts <= 0:
        return "-"
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")


def format_iso_date(iso_str: str) -> str:
    if not iso_str:
        return "-"
    s = iso_str.strip()
    if "T" in s:
        return s.split("T", 1)[0]
    if " " in s:
        return s.split(" ", 1)[0]
    return s[:10]


def parse_iso_timestamp(iso_str: str) -> float:
    if not iso_str:
        return 0.0
    s = iso_str.strip()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def is_reparse_point(path: str) -> bool:
    if os.path.islink(path):
        return True
    try:
        st = os.lstat(path)
        attrs = getattr(st, "st_file_attributes", 0)
        return bool(attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return False


def safe_readlink(path: str) -> Optional[str]:
    try:
        raw = os.readlink(path)
        return clean_win_prefix(raw)
    except OSError:
        return None


def safe_remove_reparse_point(path: str) -> None:
    """安全移除软连接/目录联接壳子本身，绝不递归删除目标目录内容。"""
    if not is_reparse_point(path):
        raise ValueError(tr("err_not_symlink", path=path))
    try:
        os.unlink(path)
    except (PermissionError, IsADirectoryError, OSError):
        os.rmdir(path)


def create_dir_link(target_dir: str, link_path: str) -> str:
    """
    在 link_path 创建指向 target_dir 的目录符号链接。
    - 优先尝试创建相对路径 Symlink（需要开发者模式或管理员权限）。
    - Windows 下权限不足（WinError 1314）时，自动无感回退为目录联接（Junction），无需管理员权限。
    返回创建的链接类型描述：'symlink' 或 'junction'。
    """
    abs_target = os.path.abspath(target_dir)
    abs_link = os.path.abspath(link_path)
    if not os.path.isdir(abs_target):
        raise FileNotFoundError(tr("err_target_missing", path=abs_target))
    if os.path.lexists(abs_link):
        raise FileExistsError(tr("err_link_exists", path=abs_link))

    os.makedirs(os.path.dirname(abs_link), exist_ok=True)

    # 1. 优先尝试相对路径符号链接（同盘符）
    try:
        same_drive = os.path.splitdrive(abs_target)[0].lower() == os.path.splitdrive(abs_link)[0].lower()
        link_target = os.path.relpath(abs_target, os.path.dirname(abs_link)) if same_drive else abs_target
        os.symlink(link_target, abs_link, target_is_directory=True)
        return "symlink"
    except OSError:
        if sys.platform != "win32":
            raise

    # 2. Windows 回退为目录联接（Junction），免管理员权限且不弹黑框
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        ["cmd", "/c", "mklink", "/J", abs_link, abs_target],
        capture_output=True,
        creationflags=creation_flags,
    )
    if proc.returncode != 0 or not is_reparse_point(abs_link):
        raw_err = proc.stderr or proc.stdout or b""
        err_msg = raw_err.decode("gb18030", errors="replace").strip()
        raise OSError(tr("err_junction_fail", msg=err_msg))
    return "junction"


def open_in_explorer(path: str) -> None:
    if not path or not os.path.exists(path):
        return
    if sys.platform == "win32":
        os.startfile(path)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", path])
    else:
        subprocess.Popen(["xdg-open", path])


def open_url(url: str) -> None:
    if not url:
        return
    import webbrowser
    webbrowser.open(url)


def get_bn_mod_page_url(reg_id: str) -> str:
    rid = (reg_id or "").strip()
    if not rid:
        return ""
    return f"{BN_MODS_WEB_URL.rstrip('/')}/{rid}/"


def extract_github_url(*candidates: str) -> str:
    """
    从一组候选 URL（homepage / download_url / remote_url 等）中提取可浏览的 GitHub 网页地址。
    - 若原链接已是 GitHub 浏览页面（如仓库主页或 /tree/... 子目录），直接保留；
    - 若是压缩包下载链接（/archive/、/releases/download/、.zip 等）或 git@ 远程地址，规范化为仓库主页；
    - 无 GitHub 链接时返回空字符串。
    """
    for raw in candidates:
        s = (raw or "").strip()
        if not s:
            continue
        if s.startswith("git@github.com:"):
            s = "https://github.com/" + s[len("git@github.com:"):]
        m = re.match(r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s?#]+)(.*)$", s, re.I)
        if not m:
            continue
        owner, repo, rest = m.group(1), m.group(2), (m.group(3) or "")
        repo_clean = repo[:-4] if repo.lower().endswith(".git") else repo
        rest_low = rest.lower()
        is_download = (
            "/archive/" in rest_low
            or "/releases/download/" in rest_low
            or rest_low.endswith((".zip", ".tar.gz", ".tgz", ".7z", ".git"))
        )
        if rest and not is_download and not repo.lower().endswith(".git"):
            return s
        return f"https://github.com/{owner}/{repo_clean}"
    return ""


def format_diff_lines(title: str, d: Optional[DiffResult], max_show: int = 40) -> List[str]:
    if d is None:
        return []
    lines = [""]
    if d.identical:
        lines.append(tr("diff_header_identical", title=title))
        return lines
    lines.append(tr("diff_header_summary", title=title, added=len(d.added), modified=len(d.modified), removed=len(d.removed)))
    shown = 0
    for f in d.modified:
        if shown >= max_show:
            break
        lines.append(tr("diff_item_mod", file=f))
        shown += 1
    for f in d.added:
        if shown >= max_show:
            break
        lines.append(tr("diff_item_add", file=f))
        shown += 1
    for f in d.removed:
        if shown >= max_show:
            break
        lines.append(tr("diff_item_rem", file=f))
        shown += 1
    total_diff = len(d.added) + len(d.modified) + len(d.removed)
    if total_diff > max_show:
        lines.append(tr("diff_omitted", count=total_diff - max_show))
    return lines


# ---------------------------------------------------------------------------
# 目录智能解析与配置/状态读写
# ---------------------------------------------------------------------------

def resolve_game_dir(path_or_exe: str) -> str:
    """
    从用户选择的主程序路径（如 game0/cataclysm-bn-tiles.exe）、游戏目录（game0）
    或旧版直接填写的 data/mods 路径中，规范提取出 BN 游戏根目录。
    """
    p = (path_or_exe or "").strip().strip('"')
    if not p:
        return ""
    p = os.path.normpath(p)
    if os.path.isfile(p) or p.lower().endswith(".exe"):
        return os.path.dirname(p)
    # 若旧配置直接指向 .../data/mods，则回溯两级得到游戏根目录
    if os.path.basename(p).lower() == "mods" and os.path.basename(os.path.dirname(p)).lower() == "data":
        return os.path.dirname(os.path.dirname(p))
    return p


def resolve_stock_mods_dir(game_dir_or_path: str) -> str:
    """
    根据「BN 游戏目录」（或主程序路径 / 直接的 data/mods 路径）自动定位内置 data/mods 目录。
    兼容 Windows / Linux / macOS (.app/Contents/Resources/data/mods)。
    """
    p = (game_dir_or_path or "").strip().strip('"')
    if not p:
        return ""
    p = os.path.normpath(p)
    if os.path.isfile(p) or p.lower().endswith(".exe"):
        p = os.path.dirname(p)

    # 如果本身就指向 data/mods
    if os.path.basename(p).lower() == "mods" and os.path.isdir(p):
        return p

    # 标准结构：<game_dir>/data/mods
    cand = os.path.join(p, "data", "mods")
    if os.path.isdir(cand):
        return cand

    # 如果用户选的是 data 目录本身
    cand2 = os.path.join(p, "mods")
    if os.path.basename(p).lower() == "data" and os.path.isdir(cand2):
        return cand2

    # macOS .app 包结构兜底
    if os.path.isdir(p):
        for name in os.listdir(p):
            if name.endswith(".app"):
                mac_cand = os.path.join(p, name, "Contents", "Resources", "data", "mods")
                if os.path.isdir(mac_cand):
                    return mac_cand

    return cand


def resolve_backup_dir(cfg: dict) -> str:
    val = (cfg.get("backup_root_dir") or "").strip()
    if val:
        return os.path.normpath(val)
    return os.path.join(get_app_dir(), "_backups")


def resolve_cache_dir(cfg: dict) -> str:
    val = (cfg.get("cache_dir") or "").strip()
    if val:
        return os.path.normpath(val)
    return os.path.join(get_app_dir(), "_cache")


def clear_cache_dir(cache_dir: str) -> Tuple[int, int]:
    """
    安全清理缓存与临时目录（清理官方站列表缓存及临时下载/解压目录，不碰 config.json 和追踪记录）。
    返回: (删除的条目数, 释放的字节数)
    """
    removed = 0
    freed = 0
    targets = []
    if cache_dir and os.path.isdir(cache_dir):
        for entry in os.scandir(cache_dir):
            targets.append(entry.path)
    # 顺手清理旧版本遗留在程序根目录的 _tmp 和旧缓存文件
    legacy_tmp = os.path.join(get_app_dir(), "_tmp")
    if os.path.isdir(legacy_tmp) and norm_path(legacy_tmp) != norm_path(cache_dir):
        targets.append(legacy_tmp)
    legacy_cache = os.path.join(get_app_dir(), REGISTRY_CACHE_FILENAME)
    if os.path.isfile(legacy_cache) and norm_path(os.path.dirname(legacy_cache)) != norm_path(cache_dir):
        targets.append(legacy_cache)

    for tp in targets:
        try:
            if os.path.isfile(tp) or os.path.islink(tp):
                try:
                    freed += os.path.getsize(tp)
                except OSError:
                    pass
                os.unlink(tp)
                removed += 1
            elif os.path.isdir(tp):
                for r, _, fs in os.walk(tp):
                    for fn in fs:
                        try:
                            freed += os.path.getsize(os.path.join(r, fn))
                        except OSError:
                            pass
                shutil.rmtree(tp, onerror=_handle_remove_readonly)
                removed += 1
        except Exception:
            pass

    return removed, freed


def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    p = os.path.join(get_app_dir(), CONFIG_FILENAME)
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                cfg.update(saved)
        except Exception:
            pass
    # 无缝迁移旧版 stock_mods_dir -> game_dir
    if not (cfg.get("game_dir") or "").strip() and (cfg.get("stock_mods_dir") or "").strip():
        cfg["game_dir"] = resolve_game_dir(cfg["stock_mods_dir"])
    cfg["excluded_repo_dirs"] = dedupe_excluded_entries(
        cfg.get("excluded_repo_dirs", []),
        repo_dir=cfg.get("mod_repo_dir", ""),
    )
    return cfg


def save_config(cfg: dict) -> None:
    p = os.path.join(get_app_dir(), CONFIG_FILENAME)
    clean_cfg = {k: cfg.get(k, v) for k, v in DEFAULT_CONFIG.items()}
    clean_cfg["excluded_repo_dirs"] = dedupe_excluded_entries(
        clean_cfg.get("excluded_repo_dirs", []),
        repo_dir=clean_cfg.get("mod_repo_dir", ""),
    )
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(clean_cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_registry_state() -> Dict[str, dict]:
    """读取本工具已从 BN 官方站下载/追踪的 Mod 状态（含 commit_sha / version / repo_folder）。"""
    p = os.path.join(get_app_dir(), REGISTRY_STATE_FILENAME)
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_registry_state(state: Dict[str, dict]) -> None:
    p = os.path.join(get_app_dir(), REGISTRY_STATE_FILENAME)
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_cached_bn_registry(cache_dir: str = "") -> Tuple[List[BNRegistryMod], str]:
    candidates = []
    if cache_dir:
        candidates.append(os.path.join(cache_dir, REGISTRY_CACHE_FILENAME))
    candidates.append(os.path.join(get_app_dir(), REGISTRY_CACHE_FILENAME))

    for p in candidates:
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                payload = json.load(f)
            fetched_at = payload.get("fetched_at", "")
            raw_entries = payload.get("entries", [])
            return _parse_bn_registry_entries(raw_entries), fetched_at
        except Exception:
            continue
    return [], ""


def save_cached_bn_registry(raw_entries: list, cache_dir: str = "") -> str:
    fetched_at = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    target_dir = cache_dir if cache_dir else os.path.join(get_app_dir(), "_cache")
    os.makedirs(target_dir, exist_ok=True)
    p = os.path.join(target_dir, REGISTRY_CACHE_FILENAME)
    try:
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"fetched_at": fetched_at, "entries": raw_entries}, f, ensure_ascii=False)
    except Exception:
        pass
    return fetched_at


# ---------------------------------------------------------------------------
# modinfo 解析与指纹计算
# ---------------------------------------------------------------------------

def load_modinfo(modinfo_path: str) -> Optional[dict]:
    data = None
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            with open(modinfo_path, "r", encoding=enc) as f:
                data = json.load(f)
            break
        except Exception:
            continue
    if data is None:
        return None
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return None
    for item in data:
        if isinstance(item, dict) and item.get("type") == "MOD_INFO":
            return item
    return None


def compute_dir_fingerprint(dir_path: str) -> Tuple[Dict[str, Tuple[str, int, float]], float, int, int]:
    file_hashes: Dict[str, Tuple[str, int, float]] = {}
    max_mtime = 0.0
    total_size = 0

    for root, dirs, files in os.walk(dir_path, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRS]
        for fname in files:
            if fname.lower() in IGNORED_FILES:
                continue
            full_path = os.path.join(root, fname)
            rel_path = os.path.relpath(full_path, dir_path).replace("\\", "/")
            try:
                st = os.stat(full_path)
                mtime = st.st_mtime
                size = st.st_size
                if mtime > max_mtime:
                    max_mtime = mtime
                total_size += size

                h = hashlib.sha256()
                with open(full_path, "rb") as f:
                    for chunk in iter(lambda: f.read(65536), b""):
                        h.update(chunk)
                file_hashes[rel_path] = (h.hexdigest(), size, mtime)
            except OSError:
                file_hashes[rel_path] = ("ERROR", 0, 0.0)

    return file_hashes, max_mtime, len(file_hashes), total_size


def ensure_fingerprint(entry: ModEntry) -> None:
    if entry.hashes_computed:
        return
    if entry.resolved_path and os.path.isdir(entry.resolved_path):
        fhashes, max_mt, fcount, tsize = compute_dir_fingerprint(entry.resolved_path)
        entry.file_hashes = fhashes
        entry.max_mtime = max_mt
        entry.file_count = fcount
        entry.total_size = tsize
    entry.hashes_computed = True


def diff_entries(left_entry: ModEntry, right_entry: ModEntry) -> DiffResult:
    ensure_fingerprint(left_entry)
    ensure_fingerprint(right_entry)
    left_map = left_entry.file_hashes
    right_map = right_entry.file_hashes

    added = sorted(k for k in left_map if k not in right_map)
    removed = sorted(k for k in right_map if k not in left_map)
    modified = sorted(k for k in left_map if k in right_map and left_map[k][0] != right_map[k][0])
    identical = (not added and not removed and not modified)
    return DiffResult(identical=identical, added=added, modified=modified, removed=removed)


def _make_mod_entry(
    dir_path: str,
    info: dict,
    is_git: bool = False,
    git_root: Optional[str] = None,
    is_symlink: bool = False,
    symlink_target: Optional[str] = None,
    compute_hashes: bool = True,
) -> ModEntry:
    raw_name = info.get("name", os.path.basename(dir_path))
    clean_name = strip_tags(raw_name) or os.path.basename(dir_path)
    mod_id = str(info.get("id") or info.get("ident") or clean_name).strip()
    version = strip_tags(str(info.get("version", ""))).strip()
    description = strip_tags(info.get("description", ""))
    raw_authors = info.get("authors", [])
    if isinstance(raw_authors, str):
        authors = [raw_authors]
    elif isinstance(raw_authors, list):
        authors = [str(a) for a in raw_authors]
    else:
        authors = []
    category = str(info.get("category", "")).strip()
    is_obsolete = bool(info.get("obsolete", False))

    resolved = clean_win_prefix(os.path.realpath(dir_path))
    entry = ModEntry(
        mod_id=mod_id,
        name=clean_name,
        raw_name=raw_name,
        version=version,
        description=description,
        authors=authors,
        category=category,
        path=dir_path,
        folder_name=os.path.basename(dir_path),
        is_obsolete=is_obsolete,
        is_git=is_git,
        git_root=git_root,
        is_symlink=is_symlink,
        symlink_target=symlink_target,
        resolved_path=resolved,
    )
    if compute_hashes:
        ensure_fingerprint(entry)
    return entry


def find_git_roots(base_dir: str) -> List[str]:
    roots: List[str] = []
    if not base_dir or not os.path.isdir(base_dir):
        return roots
    for root, dirs, _ in os.walk(base_dir, followlinks=False):
        if ".git" in dirs:
            roots.append(os.path.abspath(root))
            dirs.remove(".git")
    return roots


def match_git_root(path: str, git_roots: List[str]) -> Optional[str]:
    for gr in git_roots:
        if is_subpath(path, gr):
            return gr
    return None


# ---------------------------------------------------------------------------
# 本地目录扫描
# ---------------------------------------------------------------------------

def scan_modpack_dir(modpack_dir: str, progress_cb: Optional[Callable[[str], None]] = None) -> Dict[str, ModEntry]:
    result: Dict[str, ModEntry] = {}
    if not modpack_dir or not os.path.isdir(modpack_dir):
        return result

    candidates: List[Tuple[str, dict]] = []
    for root, dirs, files in os.walk(modpack_dir, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRS]
        if "modinfo.json" in files:
            info = load_modinfo(os.path.join(root, "modinfo.json"))
            if info:
                candidates.append((root, info))
            dirs.clear()

    total = len(candidates)
    for idx, (path, info) in enumerate(candidates, 1):
        if progress_cb and (idx % 5 == 0 or idx == total):
            progress_cb(tr("prog_scan_mp_n", idx=idx, total=total))
        entry = _make_mod_entry(path, info, compute_hashes=True)
        result[entry.mod_id] = entry

    return result


def scan_stock_mods_dir(stock_dir: str, progress_cb: Optional[Callable[[str], None]] = None) -> Dict[str, ModEntry]:
    result: Dict[str, ModEntry] = {}
    if not stock_dir or not os.path.isdir(stock_dir):
        return result

    candidates: List[Tuple[str, dict]] = []
    for root, dirs, files in os.walk(stock_dir, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRS]
        if "modinfo.json" in files:
            info = load_modinfo(os.path.join(root, "modinfo.json"))
            if info:
                candidates.append((root, info))
            dirs.clear()

    total = len(candidates)
    for idx, (path, info) in enumerate(candidates, 1):
        if progress_cb and (idx % 15 == 0 or idx == total):
            progress_cb(tr("prog_scan_stock_n", idx=idx, total=total))
        entry = _make_mod_entry(path, info, compute_hashes=False)
        result[entry.mod_id] = entry

    return result


def scan_mod_repo_dir(
    repo_dir: str,
    target_ids: Optional[Set[str]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
    excluded_dirs: Optional[List[str]] = None,
) -> Tuple[Dict[str, List[ModEntry]], List[str]]:
    git_roots = find_git_roots(repo_dir)
    by_id: Dict[str, List[ModEntry]] = defaultdict(list)
    if not repo_dir or not os.path.isdir(repo_dir):
        return by_id, git_roots

    excluded_abs = resolve_excluded_dir_paths(repo_dir, excluded_dirs)

    candidates: List[Tuple[str, dict, Optional[str]]] = []
    for root, dirs, files in os.walk(repo_dir, followlinks=False):
        if excluded_abs and is_path_excluded(root, excluded_abs):
            dirs.clear()
            continue
        dirs[:] = [
            d for d in dirs
            if d.lower() not in IGNORED_DIRS
            and not (excluded_abs and is_path_excluded(os.path.join(root, d), excluded_abs))
        ]
        if "modinfo.json" in files:
            info = load_modinfo(os.path.join(root, "modinfo.json"))
            if info:
                gr = match_git_root(root, git_roots)
                candidates.append((root, info, gr))
            dirs.clear()

    total = len(candidates)
    for idx, (path, info, gr) in enumerate(candidates, 1):
        raw_name = info.get("name", os.path.basename(path))
        clean_name = strip_tags(raw_name) or os.path.basename(path)
        mod_id = str(info.get("id") or info.get("ident") or clean_name).strip()
        need_hash = (target_ids is None) or (mod_id in target_ids)
        if progress_cb and (idx % 25 == 0 or idx == total):
            progress_cb(tr("prog_scan_repo_n", idx=idx, total=total))
        entry = _make_mod_entry(
            path,
            info,
            is_git=(gr is not None),
            git_root=gr,
            compute_hashes=need_hash,
        )
        by_id[entry.mod_id].append(entry)

    return by_id, git_roots


def scan_userdata_mods_dir(
    userdata_dir: str,
    repo_git_roots: List[str],
    target_ids: Optional[Set[str]] = None,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> Tuple[Dict[str, ModEntry], List[BrokenLinkEntry]]:
    """
    扫描游戏 userdata/mods 目录（实体目录 + 软连接/联接点 + 断链检测）。
    返回: (valid_mods_by_id, broken_links)
    """
    result: Dict[str, ModEntry] = {}
    broken_links: List[BrokenLinkEntry] = []
    if not userdata_dir or not os.path.isdir(userdata_dir):
        return result, broken_links

    entries = list(os.scandir(userdata_dir))
    total = len(entries)
    for idx, sc in enumerate(entries, 1):
        p = sc.path
        link = is_reparse_point(p)
        if not link and not sc.is_dir(follow_symlinks=False):
            continue
        target = safe_readlink(p) if link else None
        resolved = clean_win_prefix(os.path.realpath(p))

        if link and not os.path.isdir(resolved):
            broken_links.append(BrokenLinkEntry(path=p, folder_name=sc.name, symlink_target=target))
            continue

        mi_path = os.path.join(resolved, "modinfo.json")
        if not os.path.isfile(mi_path):
            continue
        info = load_modinfo(mi_path)
        if not info:
            continue

        raw_name = info.get("name", sc.name)
        clean_name = strip_tags(raw_name) or sc.name
        mod_id = str(info.get("id") or info.get("ident") or clean_name).strip()
        need_hash = (target_ids is None) or (mod_id in target_ids)
        gr = match_git_root(resolved, repo_git_roots)

        if progress_cb and (idx % 10 == 0 or idx == total):
            progress_cb(tr("prog_scan_ud_n", idx=idx, total=total))

        entry = _make_mod_entry(
            p,
            info,
            is_git=(gr is not None),
            git_root=gr,
            is_symlink=link,
            symlink_target=target,
            compute_hashes=need_hash,
        )
        result[entry.mod_id] = entry

    return result, broken_links


# ---------------------------------------------------------------------------
# 全量本地快照与四方比对
# ---------------------------------------------------------------------------

@dataclass
class WorkspaceSnapshot:
    modpack_dir: str
    mod_repo_dir: str
    userdata_mods_dir: str
    stock_mods_dir: str
    mp_mods: Dict[str, ModEntry]
    repo_by_id: Dict[str, List[ModEntry]]
    repo_git_roots: List[str]
    ud_mods: Dict[str, ModEntry]
    ud_broken_links: List[BrokenLinkEntry]
    stock_mods: Dict[str, ModEntry]
    comparison_items: List[ComparisonItem]
    comparison_stats: Dict[str, int]
    builtin_overlaps: List[BuiltinOverlapItem]
    local_mod_items: List[LocalModItem]
    excluded_repo_dirs: List[str] = field(default_factory=list)


def _match_stock_entry(mod_id: str, stock_mods: Dict[str, ModEntry]) -> Optional[ModEntry]:
    if mod_id in stock_mods:
        return stock_mods[mod_id]
    if mod_id.endswith("__") and mod_id[:-2] in stock_mods:
        return stock_mods[mod_id[:-2]]
    nk = normalize_id_key(mod_id)
    for k, v in stock_mods.items():
        if normalize_id_key(k) == nk:
            return v
    return None


def find_builtin_overlaps(
    stock_mods: Dict[str, ModEntry],
    ud_mods: Dict[str, ModEntry],
    repo_by_id: Dict[str, List[ModEntry]],
    mp_mods: Dict[str, ModEntry],
    mod_repo_dir: str,
    progress_cb: Optional[Callable[[str], None]] = None,
) -> List[BuiltinOverlapItem]:
    if not stock_mods:
        return []
    if progress_cb:
        progress_cb(tr("prog_scan_builtin"))

    overlaps: List[BuiltinOverlapItem] = []

    def add_overlap(
        source_type: str,
        external: ModEntry,
        stock: ModEntry,
        kind_label: str,
        can_delete: bool,
        note: str,
    ) -> None:
        diff_res = diff_entries(external, stock)
        if stock.is_obsolete:
            row_tag = "builtin_obsolete"
        elif source_type == SRC_MOD_REPO_GIT:
            row_tag = "builtin_git"
        elif source_type == SRC_USERDATA:
            row_tag = "builtin_userdata"
        else:
            row_tag = "builtin_local"

        uid = f"{source_type}::{external.mod_id}::{norm_path(external.path)}"
        overlaps.append(
            BuiltinOverlapItem(
                uid=uid,
                mod_id=external.mod_id,
                matched_stock_id=stock.mod_id,
                source_type=source_type,
                source_label=get_builtin_src_label(source_type),
                kind_label=kind_label,
                external=external,
                stock=stock,
                is_stock_obsolete=stock.is_obsolete,
                diff_vs_stock=diff_res,
                can_delete=can_delete,
                note=note,
                row_tag=row_tag,
            )
        )

    for mod_id, ud_entry in ud_mods.items():
        stock = _match_stock_entry(mod_id, stock_mods)
        if not stock:
            continue
        if ud_entry.is_symlink:
            if ud_entry.is_git:
                kind = tr("mode_symlink_git")
            elif mod_repo_dir and is_subpath(ud_entry.resolved_path, mod_repo_dir):
                kind = tr("mode_symlink_repo")
            else:
                kind = tr("mode_symlink_other")
            note = tr("det_bi_obsolete") if stock.is_obsolete else tr("det_bi_ud_link")
        else:
            kind = tr("mode_copy")
            note = tr("det_bi_obsolete") if stock.is_obsolete else tr("det_bi_ud_copy")
        add_overlap(SRC_USERDATA, ud_entry, stock, kind, True, note)

    for mod_id, entries in repo_by_id.items():
        stock = _match_stock_entry(mod_id, stock_mods)
        if not stock:
            continue
        for repo_entry in entries:
            if repo_entry.is_git:
                git_name = os.path.basename(repo_entry.git_root) if repo_entry.git_root else "Git"
                kind = tr("kind_git_sub", name=git_name)
                note = tr("det_bi_git_obs") if stock.is_obsolete else tr("det_bi_git")
                add_overlap(SRC_MOD_REPO_GIT, repo_entry, stock, kind, False, note)
            else:
                kind = tr("kind_local_dir")
                note = tr("det_bi_repo_obs") if stock.is_obsolete else tr("det_bi_repo")
                add_overlap(SRC_MOD_REPO, repo_entry, stock, kind, True, note)

    for mod_id, mp_entry in mp_mods.items():
        stock = _match_stock_entry(mod_id, stock_mods)
        if not stock:
            continue
        note = tr("det_bi_mp_obs") if stock.is_obsolete else tr("det_bi_mp")
        add_overlap(SRC_MODPACK, mp_entry, stock, tr("kind_mp_dir"), True, note)

    overlaps.sort(
        key=lambda x: (
            BUILTIN_SRC_META[x.source_type][1],
            1 if x.is_stock_obsolete else 0,
            natural_sort_key(x.external.name),
        )
    )
    return overlaps


def build_local_mod_view(
    repo_by_id: Dict[str, List[ModEntry]],
    ud_mods: Dict[str, ModEntry],
    ud_broken_links: List[BrokenLinkEntry],
    stock_mods: Dict[str, ModEntry],
    registry_state: Dict[str, dict],
    mod_repo_dir: str,
) -> List[LocalModItem]:
    """构建「本地 Mod 软连接管家」视图（涵盖 mod_repo 全部 Mod、游戏已装 Mod 和断链）。"""
    items: List[LocalModItem] = []

    # 反向索引 registry_state: folder_name / actual_mod_id -> reg_id
    folder_to_reg: Dict[str, str] = {}
    modid_to_reg: Dict[str, str] = {}
    for reg_id, st in registry_state.items():
        if st.get("repo_folder"):
            folder_to_reg[st["repo_folder"].lower()] = reg_id
        if st.get("actual_mod_id"):
            modid_to_reg[st["actual_mod_id"]] = reg_id

    # 1. 断链软连接优先列在最前
    for bl in ud_broken_links:
        uid = f"broken::{norm_path(bl.path)}"
        items.append(
            LocalModItem(
                uid=uid,
                mod_id=bl.folder_name,
                name=f"[{tr('local_st_broken')}] {bl.folder_name}",
                version="-",
                category="-",
                status=LOCAL_ST_BROKEN,
                origin_label=tr("origin_install_dir"),
                install_mode=tr("mode_broken"),
                broken_link=bl,
                note=tr("det_local_broken", target=bl.symlink_target or "?"),
            )
        )

    matched_ud_ids: Set[str] = set()

    # 2. 遍历本地 Mod 仓库里的每一个 Mod 条目
    for mod_id, repo_entries in repo_by_id.items():
        ud_entry = ud_mods.get(mod_id)
        stock_entry = _match_stock_entry(mod_id, stock_mods)

        for re_entry in repo_entries:
            reg_id = folder_to_reg.get(re_entry.folder_name.lower()) or modid_to_reg.get(mod_id)
            if re_entry.is_git:
                git_name = os.path.basename(re_entry.git_root) if re_entry.git_root else "Git"
                origin = tr("origin_git", name=git_name)
            elif reg_id:
                origin = tr("origin_bn_reg", id=reg_id)
            else:
                origin = tr("origin_local_repo")

            is_linked_here = False
            is_copy_for_this = False
            if ud_entry is not None:
                if ud_entry.is_symlink:
                    if norm_path(ud_entry.resolved_path) == norm_path(re_entry.resolved_path):
                        is_linked_here = True
                        matched_ud_ids.add(mod_id)
                else:
                    has_non_git = any(not x.is_git for x in repo_entries)
                    if (not has_non_git and re_entry is repo_entries[0]) or (not re_entry.is_git and mod_id not in matched_ud_ids):
                        is_copy_for_this = True
                        matched_ud_ids.add(mod_id)

            if is_linked_here:
                status = LOCAL_ST_SYMLINK
                install_mode = tr("mode_symlink_here")
                note = tr("det_local_symlink")
            elif is_copy_for_this:
                status = LOCAL_ST_COPY
                install_mode = tr("mode_copy")
                note = tr("det_local_copy")
            else:
                status = LOCAL_ST_REPO_ONLY
                if ud_entry is not None:
                    install_mode = tr("mode_other_copy_installed")
                    note = tr("det_local_same_id", folder=ud_entry.folder_name)
                else:
                    install_mode = tr("mode_not_installed")
                    note = tr("det_local_repo_only")

            if stock_entry is not None:
                tag = tr("tag_stock_obsolete") if stock_entry.is_obsolete else tr("tag_stock_builtin")
                note = tag + note

            uid = f"repo::{mod_id}::{norm_path(re_entry.path)}"
            items.append(
                LocalModItem(
                    uid=uid,
                    mod_id=mod_id,
                    name=re_entry.name,
                    version=re_entry.version or "-",
                    category=re_entry.category or "-",
                    status=status,
                    origin_label=origin,
                    install_mode=install_mode,
                    repo_entry=re_entry,
                    userdata_entry=(ud_entry if (is_linked_here or is_copy_for_this) else None),
                    stock_entry=stock_entry,
                    registry_id=reg_id,
                    note=note,
                )
            )

    # 3. 仅存在于 Mod 安装目录的 Mod
    for mod_id, ud_entry in ud_mods.items():
        if mod_id in matched_ud_ids:
            continue
        stock_entry = _match_stock_entry(mod_id, stock_mods)
        if ud_entry.is_symlink:
            status = LOCAL_ST_SYMLINK
            install_mode = tr("mode_symlink_other")
            origin = tr("origin_ext_symlink")
            note = tr("det_local_ext_link", target=ud_entry.symlink_target or ud_entry.resolved_path)
        else:
            status = LOCAL_ST_COPY
            install_mode = tr("mode_copy_only_ud")
            origin = tr("origin_only_install")
            note = tr("det_local_only_ud")

        if stock_entry is not None:
            tag = tr("tag_stock_obsolete") if stock_entry.is_obsolete else tr("tag_stock_builtin")
            note = tag + note

        uid = f"ud::{mod_id}::{norm_path(ud_entry.path)}"
        items.append(
            LocalModItem(
                uid=uid,
                mod_id=mod_id,
                name=ud_entry.name,
                version=ud_entry.version or "-",
                category=ud_entry.category or "-",
                status=status,
                origin_label=origin,
                install_mode=install_mode,
                repo_entry=None,
                userdata_entry=ud_entry,
                stock_entry=stock_entry,
                note=note,
            )
        )

    items.sort(key=lambda x: (LOCAL_STATUS_META[x.status][1], natural_sort_key(x.name)))
    return items


def scan_workspace(
    modpack_dir: str,
    mod_repo_dir: str,
    userdata_mods_dir: str,
    stock_mods_dir: str = "",
    progress_cb: Optional[Callable[[str], None]] = None,
    excluded_repo_dirs: Optional[List[str]] = None,
) -> WorkspaceSnapshot:
    clean_excluded = dedupe_excluded_entries(excluded_repo_dirs or [], repo_dir=mod_repo_dir)
    if progress_cb:
        progress_cb(tr("prog_scan_stock"))
    stock_mods = scan_stock_mods_dir(stock_mods_dir, progress_cb)

    if progress_cb:
        progress_cb(tr("prog_scan_mp"))
    mp_mods = scan_modpack_dir(modpack_dir, progress_cb)
    mp_ids = set(mp_mods.keys())

    if progress_cb:
        progress_cb(tr("prog_scan_repo"))
    repo_by_id, repo_git_roots = scan_mod_repo_dir(
        mod_repo_dir,
        mp_ids,
        progress_cb,
        excluded_dirs=clean_excluded,
    )

    if progress_cb:
        progress_cb(tr("prog_scan_ud"))
    ud_mods, ud_broken = scan_userdata_mods_dir(userdata_mods_dir, repo_git_roots, mp_ids, progress_cb)

    # 第三方 Mod 比对
    items: List[ComparisonItem] = []
    for mod_id, mp_entry in mp_mods.items():
        repo_candidates = repo_by_id.get(mod_id, [])
        non_git_repos = [e for e in repo_candidates if not e.is_git]
        git_repos = [e for e in repo_candidates if e.is_git]

        repo_entry: Optional[ModEntry] = None
        if non_git_repos:
            same_name = [e for e in non_git_repos if e.folder_name.lower() == mp_entry.folder_name.lower()]
            repo_entry = same_name[0] if same_name else non_git_repos[0]

        ud_entry = ud_mods.get(mod_id)
        stock_entry = _match_stock_entry(mod_id, stock_mods)

        install_mode = tr("mode_not_installed")
        ud_links_to_repo_entry = False
        ud_links_to_git = False
        if ud_entry:
            if ud_entry.is_symlink:
                if ud_entry.is_git:
                    install_mode = tr("mode_symlink_git")
                    ud_links_to_git = True
                elif repo_entry and norm_path(ud_entry.resolved_path) == norm_path(repo_entry.resolved_path):
                    install_mode = tr("mode_symlink_repo")
                    ud_links_to_repo_entry = True
                elif mod_repo_dir and is_subpath(ud_entry.resolved_path, mod_repo_dir):
                    install_mode = tr("mode_symlink_repo")
                    ud_links_to_repo_entry = True
                else:
                    install_mode = tr("mode_symlink_other")
            else:
                install_mode = tr("mode_copy")

        diff_repo: Optional[DiffResult] = None
        if repo_entry:
            diff_repo = diff_entries(mp_entry, repo_entry)
        elif git_repos:
            diff_repo = diff_entries(mp_entry, git_repos[0])

        diff_ud: Optional[DiffResult] = None
        if ud_entry:
            if ud_links_to_repo_entry and diff_repo is not None:
                diff_ud = diff_repo
            else:
                diff_ud = diff_entries(mp_entry, ud_entry)

        needs_repo_update = False
        needs_ud_update = False
        is_protected_git = False

        if ud_entry is None and repo_entry is None and not git_repos:
            status = STATUS_NEW_MOD
            status_detail = tr("det_mp_new")
            needs_repo_update = True
        elif ud_links_to_git or (repo_entry is None and ud_entry is None and git_repos):
            status = STATUS_GIT_MANAGED
            is_protected_git = True
            status_detail = tr("det_mp_git_link") if ud_links_to_git else tr("det_mp_git_repo")
        elif ud_entry is not None:
            repo_changed = (repo_entry is not None and diff_repo is not None and not diff_repo.identical)
            ud_changed = (diff_ud is not None and not diff_ud.identical)
            if ud_links_to_repo_entry:
                if repo_changed:
                    status = STATUS_INSTALLED_UPDATE
                    status_detail = tr("det_mp_repo_symlink")
                    needs_repo_update = True
                else:
                    status = STATUS_UP_TO_DATE
                    status_detail = tr("det_mp_repo_symlink_ok")
            elif ud_entry.is_symlink:
                if ud_changed or repo_changed:
                    status = STATUS_INSTALLED_UPDATE
                    status_detail = tr("det_mp_ext_symlink")
                    needs_repo_update = (repo_entry is None or repo_changed)
                else:
                    status = STATUS_UP_TO_DATE
                    status_detail = tr("det_mp_ok")
            else:
                if ud_changed or repo_changed:
                    status = STATUS_INSTALLED_UPDATE
                    needs_ud_update = ud_changed
                    needs_repo_update = (repo_entry is None or repo_changed)
                    if repo_entry is None:
                        status_detail = tr("det_mp_ud_only")
                    elif repo_changed and ud_changed:
                        status_detail = tr("det_mp_both")
                    elif ud_changed:
                        status_detail = tr("det_mp_ud_need")
                    else:
                        status_detail = tr("det_mp_repo_need")
                else:
                    status = STATUS_UP_TO_DATE
                    status_detail = tr("det_mp_both_ok")
        else:
            if diff_repo is not None and not diff_repo.identical:
                status = STATUS_REPO_UPDATE
                status_detail = tr("det_mp_repo_old")
                needs_repo_update = True
            else:
                status = STATUS_UP_TO_DATE
                status_detail = tr("det_mp_repo_latest_uninst")

        if stock_entry is not None:
            tag = tr("tag_stock_obsolete") if stock_entry.is_obsolete else tr("tag_stock_builtin")
            status_detail = tag + status_detail

        items.append(
            ComparisonItem(
                mod_id=mod_id,
                modpack=mp_entry,
                status=status,
                status_detail=status_detail,
                repo_entry=repo_entry,
                repo_git_entries=git_repos,
                userdata_entry=ud_entry,
                stock_entry=stock_entry,
                install_mode=install_mode,
                diff_vs_repo=diff_repo,
                diff_vs_userdata=diff_ud,
                needs_repo_update=needs_repo_update,
                needs_userdata_update=needs_ud_update,
                is_protected_git=is_protected_git,
            )
        )

    items.sort(key=lambda x: (STATUS_META[x.status][1], natural_sort_key(x.modpack.name)))
    stats = {
        "total": len(items),
        STATUS_INSTALLED_UPDATE: sum(1 for i in items if i.status == STATUS_INSTALLED_UPDATE),
        STATUS_REPO_UPDATE: sum(1 for i in items if i.status == STATUS_REPO_UPDATE),
        STATUS_NEW_MOD: sum(1 for i in items if i.status == STATUS_NEW_MOD),
        STATUS_GIT_MANAGED: sum(1 for i in items if i.status == STATUS_GIT_MANAGED),
        STATUS_UP_TO_DATE: sum(1 for i in items if i.status == STATUS_UP_TO_DATE),
    }

    builtin_overlaps = find_builtin_overlaps(
        stock_mods=stock_mods,
        ud_mods=ud_mods,
        repo_by_id=repo_by_id,
        mp_mods=mp_mods,
        mod_repo_dir=mod_repo_dir,
        progress_cb=progress_cb,
    )

    reg_state = load_registry_state()
    local_mod_items = build_local_mod_view(
        repo_by_id=repo_by_id,
        ud_mods=ud_mods,
        ud_broken_links=ud_broken,
        stock_mods=stock_mods,
        registry_state=reg_state,
        mod_repo_dir=mod_repo_dir,
    )

    return WorkspaceSnapshot(
        modpack_dir=modpack_dir,
        mod_repo_dir=mod_repo_dir,
        userdata_mods_dir=userdata_mods_dir,
        stock_mods_dir=stock_mods_dir,
        mp_mods=mp_mods,
        repo_by_id=repo_by_id,
        repo_git_roots=repo_git_roots,
        ud_mods=ud_mods,
        ud_broken_links=ud_broken,
        stock_mods=stock_mods,
        comparison_items=items,
        comparison_stats=stats,
        builtin_overlaps=builtin_overlaps,
        local_mod_items=local_mod_items,
        excluded_repo_dirs=clean_excluded,
    )


# ---------------------------------------------------------------------------
# BN 官方在线 Mod 站引擎（https://mods.cataclysmbn.org/mods/）
# ---------------------------------------------------------------------------

def _build_ssl_context() -> ssl.SSLContext:
    """
    构造健壮的 SSL 上下文：
    优先使用 certifi 的 Mozilla CA 根证书包（解决 Windows 证书库缺少 GitHub/codeload 中间证书的问题），
    同时合并系统默认证书存储以兼容企业/代理根证书。
    """
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
        try:
            ctx.load_default_certs()
        except Exception:
            pass
        return ctx
    except Exception:
        return ssl.create_default_context()


def _build_url_opener(proxy_url: str = "") -> urllib.request.OpenerDirector:
    handlers: list = [urllib.request.HTTPSHandler(context=_build_ssl_context())]
    if proxy_url and proxy_url.strip():
        pu = proxy_url.strip()
        if "://" not in pu:
            pu = "http://" + pu
        handlers.append(urllib.request.ProxyHandler({"http": pu, "https": pu}))
    return urllib.request.build_opener(*handlers)


def _http_get_bytes(url: str, proxy_url: str = "", timeout: int = 30) -> bytes:
    opener = _build_url_opener(proxy_url)
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "CDDA-Mod-Manager/2.0 (BrightNights)",
            "Accept": "*/*",
        },
    )
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.read()
    except urllib.error.URLError as exc:
        # 兜底：若仍因 Windows SSL 证书链报错且系统自带 curl.exe（走 Windows Schannel），自动回退下载
        if sys.platform == "win32" and "CERTIFICATE_VERIFY_FAILED" in str(exc) and shutil.which("curl.exe"):
            cmd = ["curl.exe", "-fsSL", "--max-time", str(timeout)]
            if proxy_url and proxy_url.strip():
                pu = proxy_url.strip()
                if "://" not in pu:
                    pu = "http://" + pu
                cmd.extend(["-x", pu])
            cmd.append(url)
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            proc = subprocess.run(cmd, capture_output=True, creationflags=creation_flags)
            if proc.returncode == 0 and proc.stdout:
                return proc.stdout
        raise


def _parse_bn_registry_entries(raw_entries: list) -> List[BNRegistryMod]:
    mods: List[BNRegistryMod] = []
    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        if "yanked" in entry:
            continue
        if entry.get("package_type", "mod") != "mod":
            continue
        source = entry.get("source") or {}
        dl_url = str(source.get("url", "")).strip()
        if not dl_url:
            continue

        reg_id = str(entry.get("id", "")).strip()
        raw_authors = entry.get("author", [])
        authors = [str(a) for a in raw_authors] if isinstance(raw_authors, list) else ([str(raw_authors)] if raw_authors else [])
        cats = entry.get("categories", [])
        categories = [str(c) for c in cats] if isinstance(cats, list) else []
        tags = entry.get("tags", [])
        tag_list = [str(t) for t in tags] if isinstance(tags, list) else []
        deps = entry.get("dependencies", {})
        dep_dict = {str(k): str(v) for k, v in deps.items()} if isinstance(deps, dict) else {}
        confs = entry.get("conflicts", [])
        conf_list = [str(c) for c in confs] if isinstance(confs, list) else []

        mods.append(
            BNRegistryMod(
                reg_id=reg_id,
                display_name=strip_tags(entry.get("display_name", reg_id)) or reg_id,
                short_description=strip_tags(entry.get("short_description", "")),
                description=strip_tags(entry.get("description", "") or entry.get("short_description", "")),
                authors=authors,
                categories=categories,
                tags=tag_list,
                homepage=str(entry.get("homepage", "") or dl_url).strip(),
                version=strip_tags(str(entry.get("version", ""))),
                last_updated=str(entry.get("last_updated", "")).strip(),
                source_type=str(source.get("type", "")).strip(),
                download_url=dl_url,
                commit_sha=str(source.get("commit_sha", "")).strip(),
                extract_path=str(source.get("extract_path", "")).strip(),
                uses_lua=bool(entry.get("uses_lua", False)),
                dependencies=dep_dict,
                conflicts=conf_list,
                license_name=str(entry.get("license", "")).strip(),
            )
        )
    mods.sort(key=lambda m: natural_sort_key(m.display_name))
    return mods


def fetch_bn_registry(proxy_url: str = "", cache_dir: str = "") -> Tuple[List[BNRegistryMod], str]:
    raw_bytes = _http_get_bytes(BN_REGISTRY_URL, proxy_url=proxy_url, timeout=25)
    raw_entries = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(raw_entries, list):
        raise ValueError(tr("err_bn_bad_format"))
    fetched_at = save_cached_bn_registry(raw_entries, cache_dir=cache_dir)
    return _parse_bn_registry_entries(raw_entries), fetched_at


def _find_matching_local_entries(
    reg: BNRegistryMod,
    tracked: Optional[dict],
    snapshot: WorkspaceSnapshot,
) -> Tuple[Optional[ModEntry], List[ModEntry], Optional[ModEntry], Optional[ModEntry]]:
    """
    匹配 BN 官方站 Mod 在本地 mod_repo、userdata/mods、本体内置中的对应项。
    返回: (non_git_repo_entry, git_repo_entries, userdata_entry, stock_entry)
    """
    cand_ids: List[str] = [reg.reg_id]
    if tracked and tracked.get("actual_mod_id"):
        cand_ids.insert(0, tracked["actual_mod_id"])
    norm_keys = {normalize_id_key(c) for c in cand_ids if c}

    # 匹配 mod_repo
    repo_matches: List[ModEntry] = []
    seen_paths: Set[str] = set()

    # 优先按 tracked 的 repo_folder 精确命中
    if tracked and tracked.get("repo_folder") and snapshot.mod_repo_dir:
        expected = norm_path(os.path.join(snapshot.mod_repo_dir, tracked["repo_folder"]))
        for entries in snapshot.repo_by_id.values():
            for e in entries:
                if norm_path(e.path) == expected and norm_path(e.path) not in seen_paths:
                    repo_matches.append(e)
                    seen_paths.add(norm_path(e.path))

    for mid, entries in snapshot.repo_by_id.items():
        if mid in cand_ids or normalize_id_key(mid) in norm_keys:
            for e in entries:
                np = norm_path(e.path)
                if np not in seen_paths:
                    repo_matches.append(e)
                    seen_paths.add(np)

    non_git = [e for e in repo_matches if not e.is_git]
    git_list = [e for e in repo_matches if e.is_git]
    repo_entry = non_git[0] if non_git else None

    # 匹配 userdata/mods
    ud_entry: Optional[ModEntry] = None
    for cid in cand_ids:
        if cid in snapshot.ud_mods:
            ud_entry = snapshot.ud_mods[cid]
            break
    if ud_entry is None:
        for mid, e in snapshot.ud_mods.items():
            if normalize_id_key(mid) in norm_keys:
                ud_entry = e
                break

    # 匹配本体内置
    stock_entry: Optional[ModEntry] = None
    for cid in cand_ids:
        se = _match_stock_entry(cid, snapshot.stock_mods)
        if se:
            stock_entry = se
            break

    return repo_entry, git_list, ud_entry, stock_entry


def build_bn_registry_view(
    reg_mods: List[BNRegistryMod],
    snapshot: Optional[WorkspaceSnapshot],
    registry_state: Dict[str, dict],
) -> List[BNRegistryViewItem]:
    items: List[BNRegistryViewItem] = []

    for reg in reg_mods:
        tracked = registry_state.get(reg.reg_id)
        if snapshot is not None:
            repo_entry, git_entries, ud_entry, stock_entry = _find_matching_local_entries(reg, tracked, snapshot)
        else:
            repo_entry, git_entries, ud_entry, stock_entry = None, [], None, None

        # 游戏安装状态
        if ud_entry:
            if ud_entry.is_symlink:
                game_state = tr("game_st_symlink_git") if ud_entry.is_git else tr("game_st_symlink")
            else:
                game_state = tr("game_st_copy")
        else:
            game_state = tr("game_st_none")

        ud_is_git = bool(ud_entry and ud_entry.is_symlink and ud_entry.is_git)
        is_protected_git = ud_is_git or (repo_entry is None and ud_entry is None and len(git_entries) > 0)

        has_update = False
        if stock_entry is not None and not stock_entry.is_obsolete and repo_entry is None and ud_entry is None:
            status = BN_ST_BUILTIN
            status_detail = tr("det_bn_builtin", folder=stock_entry.folder_name)
        elif is_protected_git:
            status = BN_ST_GIT
            status_detail = tr("det_bn_git")
        elif repo_entry is not None or ud_entry is not None:
            if tracked:
                old_sha = tracked.get("commit_sha", "")
                old_ver = tracked.get("version", "")
                old_upd = tracked.get("last_updated", "")
                if reg.commit_sha and old_sha:
                    has_update = (reg.commit_sha != old_sha)
                elif reg.version and old_ver:
                    has_update = (reg.version != old_ver)
                elif reg.last_updated and old_upd:
                    has_update = (reg.last_updated > old_upd)

                if has_update:
                    status = BN_ST_UPDATE
                    old_tag = old_ver or (old_sha[:7] if old_sha else format_iso_date(old_upd))
                    new_tag = reg.version or (reg.commit_sha[:7] if reg.commit_sha else format_iso_date(reg.last_updated))
                    status_detail = tr("det_bn_update", old=old_tag, new=new_tag)
                else:
                    if ud_entry is not None:
                        status = BN_ST_INSTALLED_OK
                        status_detail = tr("det_bn_inst_copy_ok") if not ud_entry.is_symlink else tr("det_bn_inst_link_ok")
                    else:
                        status = BN_ST_REPO_OK
                        status_detail = tr("det_bn_repo_ok")
            else:
                status = BN_ST_UNTRACKED
                status_detail = tr("det_bn_untracked")
                has_update = False
        else:
            status = BN_ST_AVAILABLE
            status_detail = tr("det_bn_available")

        if stock_entry is not None and status != BN_ST_BUILTIN:
            tag = tr("tag_stock_obsolete") if stock_entry.is_obsolete else tr("tag_stock_builtin")
            status_detail = tag + status_detail

        items.append(
            BNRegistryViewItem(
                reg=reg,
                status=status,
                status_detail=status_detail,
                game_state=game_state,
                repo_entry=repo_entry,
                repo_git_entries=git_entries,
                userdata_entry=ud_entry,
                stock_entry=stock_entry,
                tracked_state=tracked,
                is_protected_git=is_protected_git,
                has_update=has_update,
            )
        )

    items.sort(key=lambda x: (BN_STATUS_META[x.status][1], natural_sort_key(x.reg.display_name)))
    return items


def _locate_extracted_mod_dir(extract_root: str, reg: BNRegistryMod) -> Optional[str]:
    """在 ZIP 解压目录中精准定位目标 Mod 根目录（优先按 extract_path，再兜底扫描 modinfo.json）。"""
    top_entries = [
        os.path.join(extract_root, name)
        for name in os.listdir(extract_root)
        if not name.startswith("__MACOSX")
    ]
    top_dirs = [p for p in top_entries if os.path.isdir(p)]
    single_top = top_dirs[0] if len(top_dirs) == 1 else None

    # 1. 按 extract_path 精准匹配
    if reg.extract_path:
        ep_norm = reg.extract_path.replace("\\", "/").strip("/")
        ep_parts = [p for p in ep_norm.split("/") if p]
        candidates: List[str] = [
            os.path.join(extract_root, *ep_parts),
        ]
        if single_top:
            candidates.append(os.path.join(single_top, *ep_parts))
            if len(ep_parts) >= 2:
                candidates.append(os.path.join(single_top, *ep_parts[1:]))
        for cand in candidates:
            if os.path.isdir(cand) and os.path.isfile(os.path.join(cand, "modinfo.json")):
                return cand
        for cand in candidates:
            if os.path.isdir(cand):
                # 某些情况下目录存在但 modinfo.json 在其唯一子目录下
                for r, ds, fs in os.walk(cand):
                    if "modinfo.json" in fs:
                        return r

    # 2. 如果 single_top 自身就有 modinfo.json
    if single_top and os.path.isfile(os.path.join(single_top, "modinfo.json")):
        return single_top
    if os.path.isfile(os.path.join(extract_root, "modinfo.json")):
        return extract_root

    # 3. 递归扫描所有含 modinfo.json 的目录，优先按 ID 精确/模糊匹配
    found: List[Tuple[str, str]] = []
    for root, dirs, files in os.walk(extract_root):
        dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRS and d != "__MACOSX"]
        if "modinfo.json" in files:
            info = load_modinfo(os.path.join(root, "modinfo.json"))
            mid = str(info.get("id") or info.get("ident") or "") if info else ""
            found.append((root, mid))
            dirs.clear()

    if not found:
        return single_top or extract_root

    target_norm = normalize_id_key(reg.reg_id)
    for path, mid in found:
        if mid == reg.reg_id or normalize_id_key(mid) == target_norm:
            return path
    return found[0][0]


def _extract_zip_smart(zip_path: str, ext_dir: str, reg: BNRegistryMod) -> None:
    """智能解压 ZIP：若配置了 extract_path 且能精确命中成员，仅解压该子目录（跳过大仓库里的音乐等无关文件）。"""
    with zipfile.ZipFile(zip_path, "r") as zf:
        if reg.extract_path:
            ep_norm = reg.extract_path.replace("\\", "/").strip("/")
            ep_lower = ep_norm.lower()
            parts = [p for p in ep_lower.split("/") if p]
            stripped_lower = "/".join(parts[1:]) if len(parts) >= 2 else ""

            matched_members = []
            for info in zf.infolist():
                name_norm = info.filename.replace("\\", "/").strip("/")
                nl = name_norm.lower()
                # 匹配：1) 直接前缀匹配；2) 剥掉单层顶层目录后匹配；3) 剥掉 extract_path 首段后匹配
                sub_after_top = nl.split("/", 1)[1] if "/" in nl else ""
                if (
                    nl == ep_lower or nl.startswith(ep_lower + "/")
                    or sub_after_top == ep_lower or sub_after_top.startswith(ep_lower + "/")
                    or (stripped_lower and (sub_after_top == stripped_lower or sub_after_top.startswith(stripped_lower + "/")))
                ):
                    matched_members.append(info)

            if matched_members:
                for info in matched_members:
                    zf.extract(info, ext_dir)
                return

        zf.extractall(ext_dir)


def download_and_install_bn_mods(
    selected_items: List[BNRegistryViewItem],
    mod_repo_dir: str,
    userdata_mods_dir: str,
    backup_root_dir: str,
    git_roots: List[str],
    also_symlink_to_game: bool,
    do_backup: bool,
    proxy_url: str,
    log_cb: Callable[[str], None],
    cache_dir: str = "",
) -> Tuple[int, int, Optional[str]]:
    """
    从 BN 官方站下载/更新选中的 Mod：
    1. 临时下载目录放在用户配置的缓存目录中（默认 <程序目录>/_cache/_tmp），任务结束后自动销毁。
    2. 同一个 download_url 在本次批量任务中仅下载一次（省流量防限流）。
    3. 按 extract_path 精准只解压目标 Mod 子目录，跳过大仓库中无关的音乐等文件。
    4. 写入本地 Mod 仓库并记录 commit_sha / version / last_updated，可选自动符号链接到 Mod 安装目录。
    """
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_backup_dir = os.path.join(backup_root_dir, f"{timestamp}_bn_registry") if do_backup else None
    backup_used = False

    reg_state = load_registry_state()
    ok_count = 0
    err_count = 0

    base_cache = cache_dir if cache_dir else os.path.join(get_app_dir(), "_cache")
    tmp_parent = os.path.join(base_cache, "_tmp")
    os.makedirs(tmp_parent, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="cdda_bn_dl_", dir=tmp_parent) as tmp_base:
        url_cache: Dict[str, str] = {}

        for item in selected_items:
            reg = item.reg
            log_cb(f"▶ 处理官方站 Mod: {reg.display_name} ({reg.reg_id})")

            if item.is_protected_git:
                log_cb("  [跳过] 受本地 Git 仓库保护，拒绝覆盖。")
                continue

            try:
                # 1. 下载 ZIP（同 URL 复用）
                zip_path = url_cache.get(reg.download_url)
                if not zip_path:
                    log_cb(f"  [下载] {reg.download_url}")
                    raw_zip = _http_get_bytes(reg.download_url, proxy_url=proxy_url, timeout=90)
                    hname = hashlib.md5(reg.download_url.encode("utf-8")).hexdigest()[:12] + ".zip"
                    zip_path = os.path.join(tmp_base, hname)
                    with open(zip_path, "wb") as f:
                        f.write(raw_zip)
                    url_cache[reg.download_url] = zip_path
                    log_cb(f"  [下载完成] 大小 {len(raw_zip) / 1024:.1f} KB")
                else:
                    log_cb("  [复用] 已在本次任务中下载过同仓库压缩包，直接复用。")

                # 2. 按需精准解压到独立临时目录
                ext_dir = os.path.join(tmp_base, "ext_" + sanitize_folder_name(reg.reg_id))
                if os.path.exists(ext_dir):
                    shutil.rmtree(ext_dir, onerror=_handle_remove_readonly)
                os.makedirs(ext_dir, exist_ok=True)
                _extract_zip_smart(zip_path, ext_dir, reg)

                src_mod_dir = _locate_extracted_mod_dir(ext_dir, reg)
                if not src_mod_dir or not os.path.isdir(src_mod_dir):
                    raise RuntimeError("未能从压缩包中找到有效的 Mod 目录。")

                # 读取实际 modinfo.json 的 ID
                mi = load_modinfo(os.path.join(src_mod_dir, "modinfo.json"))
                actual_mod_id = str(mi.get("id") or mi.get("ident") or reg.reg_id).strip() if mi else reg.reg_id

                # 3. 决定写入 mod_repo 的目标目录名（若原本已有散装副本则保持原目录名，确保已有软连接不断链！）
                if item.repo_entry is not None:
                    dst_repo = item.repo_entry.path
                else:
                    folder_name = sanitize_folder_name(os.path.basename(src_mod_dir))
                    if folder_name.lower() in ("main", "master") or folder_name.startswith("ext_"):
                        folder_name = sanitize_folder_name(reg.reg_id)
                    dst_repo = os.path.join(mod_repo_dir, folder_name)

                bkp_repo = None
                if session_backup_dir and os.path.exists(dst_repo):
                    bkp_repo = os.path.join(session_backup_dir, "mod_repo", os.path.basename(dst_repo))
                    backup_used = True

                safe_replace_dir(src_mod_dir, dst_repo, bkp_repo, git_roots, log_cb)

                # 4. 更新追踪记录
                reg_state[reg.reg_id] = {
                    "reg_id": reg.reg_id,
                    "actual_mod_id": actual_mod_id,
                    "repo_folder": os.path.basename(dst_repo),
                    "version": reg.version,
                    "commit_sha": reg.commit_sha,
                    "last_updated": reg.last_updated,
                    "downloaded_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                save_registry_state(reg_state)

                # 5. 如需同时符号链接安装到游戏 userdata/mods
                if also_symlink_to_game and userdata_mods_dir and os.path.isdir(userdata_mods_dir):
                    ud_existing = item.userdata_entry
                    if ud_existing and ud_existing.is_symlink and norm_path(ud_existing.resolved_path) == norm_path(dst_repo):
                        log_cb("  [游戏软连接] 已指向 mod_repo 对应目录，随仓库自动更新生效！")
                    else:
                        if ud_existing is not None:
                            if ud_existing.is_symlink:
                                log_cb(f"  [重绑软连接] 移除旧软连接 {ud_existing.path}")
                                safe_remove_reparse_point(ud_existing.path)
                            else:
                                # 旧实体副本先备份再删，然后换成软连接
                                if session_backup_dir:
                                    bkp_ud = os.path.join(session_backup_dir, "userdata_mods", ud_existing.folder_name)
                                    os.makedirs(os.path.dirname(bkp_ud), exist_ok=True)
                                    log_cb(f"  [备份旧实体副本] {ud_existing.path} -> {bkp_ud}")
                                    shutil.copytree(ud_existing.path, bkp_ud, symlinks=True)
                                    backup_used = True
                                log_cb(f"  [清理旧实体副本] {ud_existing.path}")
                                shutil.rmtree(ud_existing.path, onerror=_handle_remove_readonly)

                        link_path = os.path.join(userdata_mods_dir, os.path.basename(dst_repo))
                        if os.path.lexists(link_path):
                            if is_reparse_point(link_path):
                                safe_remove_reparse_point(link_path)
                            else:
                                if session_backup_dir:
                                    bkp_ud = os.path.join(session_backup_dir, "userdata_mods", os.path.basename(link_path))
                                    os.makedirs(os.path.dirname(bkp_ud), exist_ok=True)
                                    shutil.copytree(link_path, bkp_ud, symlinks=True)
                                    backup_used = True
                                shutil.rmtree(link_path, onerror=_handle_remove_readonly)

                        link_kind = create_dir_link(dst_repo, link_path)
                        log_cb(f"  [符号链接安装成功] ({link_kind}) {link_path} -> {dst_repo}")

                ok_count += 1
                log_cb("  [完成] 官方站 Mod 处理完毕。")

            except Exception as exc:
                err_count += 1
                log_cb(f"  [错误] {exc}")

    return ok_count, err_count, (session_backup_dir if backup_used else None)


# ---------------------------------------------------------------------------
# 安全更新、清理与本地软连接装卸引擎
# ---------------------------------------------------------------------------

def _handle_remove_readonly(func, path, exc_info):
    try:
        os.chmod(path, stat.S_IWRITE)
        func(path)
    except Exception:
        raise


def safe_replace_dir(
    src_dir: str,
    dst_dir: str,
    backup_dir: Optional[str],
    git_roots: List[str],
    log_cb: Callable[[str], None],
) -> None:
    if match_git_root(dst_dir, git_roots) is not None:
        raise PermissionError(tr("err_git_protected", path=dst_dir))
    if is_reparse_point(dst_dir):
        raise PermissionError(tr("err_target_is_symlink", path=dst_dir))

    os.makedirs(os.path.dirname(dst_dir), exist_ok=True)

    if os.path.exists(dst_dir):
        if backup_dir:
            os.makedirs(os.path.dirname(backup_dir), exist_ok=True)
            log_cb(f"  [备份] {dst_dir} -> {backup_dir}")
            shutil.copytree(dst_dir, backup_dir, symlinks=True)
        log_cb(f"  [清理旧版] {dst_dir}")
        shutil.rmtree(dst_dir, onerror=_handle_remove_readonly)

    log_cb(f"  [写入新版] {src_dir} -> {dst_dir}")
    shutil.copytree(src_dir, dst_dir, symlinks=False)


def execute_updates(
    selected_items: List[ComparisonItem],
    mod_repo_dir: str,
    userdata_mods_dir: str,
    backup_root_dir: str,
    git_roots: List[str],
    do_update_repo: bool,
    do_update_userdata: bool,
    do_backup: bool,
    log_cb: Callable[[str], None],
) -> Tuple[int, int, Optional[str]]:
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_backup_dir = os.path.join(backup_root_dir, timestamp) if do_backup else None
    backup_used = False

    ok_count = 0
    err_count = 0

    for item in selected_items:
        log_cb(f"▶ {item.modpack.name} ({item.mod_id}) [{get_status_label(item.status)}]")
        if item.is_protected_git:
            log_cb("  [跳过] 该 Mod 受 Git 仓库保护，不会覆盖。")
            continue

        try:
            did_something = False

            if do_update_repo and (item.needs_repo_update or item.status == STATUS_NEW_MOD):
                dst_repo = item.repo_entry.path if item.repo_entry is not None else os.path.join(mod_repo_dir, item.modpack.folder_name)
                bkp_repo = None
                if session_backup_dir and os.path.exists(dst_repo):
                    bkp_repo = os.path.join(session_backup_dir, "mod_repo", os.path.basename(dst_repo))
                    backup_used = True

                safe_replace_dir(item.modpack.path, dst_repo, bkp_repo, git_roots, log_cb)
                did_something = True

                if item.userdata_entry and item.userdata_entry.is_symlink:
                    log_cb("  [提示] 游戏中此 Mod 为软连接，已随 mod_repo 自动同步，未改动软连接。")

            if (
                do_update_userdata
                and item.needs_userdata_update
                and item.userdata_entry is not None
                and not item.userdata_entry.is_symlink
            ):
                dst_ud = item.userdata_entry.path
                bkp_ud = None
                if session_backup_dir and os.path.exists(dst_ud):
                    bkp_ud = os.path.join(session_backup_dir, "userdata_mods", os.path.basename(dst_ud))
                    backup_used = True

                safe_replace_dir(item.modpack.path, dst_ud, bkp_ud, git_roots, log_cb)
                did_something = True

            if did_something:
                ok_count += 1
                log_cb("  [完成] 更新成功。")
            else:
                log_cb("  [跳过] 当前选项下无需操作。")

        except Exception as exc:
            err_count += 1
            log_cb(f"  [错误] {exc}")

    return ok_count, err_count, (session_backup_dir if backup_used else None)


def execute_builtin_cleanup(
    selected_items: List[BuiltinOverlapItem],
    backup_root_dir: str,
    git_roots: List[str],
    do_backup: bool,
    log_cb: Callable[[str], None],
) -> Tuple[int, int, Optional[str]]:
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_backup_dir = os.path.join(backup_root_dir, f"{timestamp}_builtin_cleanup") if do_backup else None
    backup_used = False

    ok_count = 0
    err_count = 0

    for item in selected_items:
        target = item.external.path
        log_cb(f"▶ 清理内置重复项: {item.external.name} ({item.mod_id}) [{item.source_label}]")

        if not item.can_delete or item.source_type == SRC_MOD_REPO_GIT:
            log_cb("  [跳过] 位于 Git 仓库内，已锁定保护。")
            continue

        try:
            if not os.path.lexists(target):
                log_cb("  [跳过] 路径已不存在。")
                continue

            if is_reparse_point(target):
                log_cb(f"  [安全移除软连接] {target} (指向: {item.external.symlink_target})")
                safe_remove_reparse_point(target)
                ok_count += 1
                log_cb("  [完成] 已安全解除软连接，源文件完好无损。")
            else:
                if match_git_root(target, git_roots) is not None:
                    raise PermissionError(f"安全拦截：路径位于 Git 仓库内，拒绝删除 -> {target}")

                if session_backup_dir:
                    bkp_dst = os.path.join(session_backup_dir, item.source_type, os.path.basename(target))
                    os.makedirs(os.path.dirname(bkp_dst), exist_ok=True)
                    log_cb(f"  [备份] {target} -> {bkp_dst}")
                    shutil.copytree(target, bkp_dst, symlinks=True)
                    backup_used = True

                log_cb(f"  [删除实体目录] {target}")
                shutil.rmtree(target, onerror=_handle_remove_readonly)
                ok_count += 1
                log_cb("  [完成] 清理成功。")

        except Exception as exc:
            err_count += 1
            log_cb(f"  [错误] {exc}")

    return ok_count, err_count, (session_backup_dir if backup_used else None)


def install_local_mods_as_symlink(
    selected_items: List[LocalModItem],
    userdata_mods_dir: str,
    log_cb: Callable[[str], None],
) -> Tuple[int, int]:
    """将选中的 mod_repo 中的 Mod 符号链接安装到 userdata/mods。"""
    ok_count = 0
    err_count = 0

    for item in selected_items:
        log_cb(f"▶ 软连接安装: {item.name} ({item.mod_id})")
        if item.repo_entry is None:
            log_cb("  [跳过] 该项不在 mod_repo 中。")
            continue
        if item.status == LOCAL_ST_SYMLINK:
            log_cb("  [跳过] 已经通过软连接安装。")
            continue
        if item.status == LOCAL_ST_COPY:
            log_cb("  [跳过] 游戏中已存在实体副本，请改用「实体副本转为软连接」。")
            continue

        try:
            src = item.repo_entry.path
            link_name = item.repo_entry.folder_name
            dst = os.path.join(userdata_mods_dir, link_name)
            if os.path.lexists(dst):
                raise FileExistsError(f"游戏目录已存在同名文件夹/链接：{dst}")
            kind = create_dir_link(src, dst)
            ok_count += 1
            log_cb(f"  [完成] 已创建 {kind}：{dst} -> {src}")
        except Exception as exc:
            err_count += 1
            log_cb(f"  [错误] {exc}")

    return ok_count, err_count


def uninstall_game_mods_safely(
    selected_items: List[LocalModItem],
    backup_root_dir: str,
    git_roots: List[str],
    do_backup: bool,
    log_cb: Callable[[str], None],
) -> Tuple[int, int, Optional[str]]:
    """
    从 userdata/mods 安全卸载 Mod：
    - 软连接 / 断链：只删除连接壳子，100% 不触碰 mod_repo / Git 源文件。
    - 实体副本：先备份再删除。
    """
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_backup_dir = os.path.join(backup_root_dir, f"{timestamp}_uninstall") if do_backup else None
    backup_used = False

    ok_count = 0
    err_count = 0

    for item in selected_items:
        log_cb(f"▶ 安全卸载: {item.name} ({item.mod_id})")
        target: Optional[str] = None
        if item.broken_link is not None:
            target = item.broken_link.path
        elif item.userdata_entry is not None:
            target = item.userdata_entry.path
        else:
            log_cb("  [跳过] 该 Mod 未安装到游戏目录。")
            continue

        try:
            if not os.path.lexists(target):
                log_cb("  [跳过] 路径已不存在。")
                continue

            if is_reparse_point(target):
                log_cb(f"  [安全解绑软连接] 仅移除连接壳子 -> {target}")
                safe_remove_reparse_point(target)
                ok_count += 1
                log_cb("  [完成] 已卸载，mod_repo 源文件毫发无伤。")
            else:
                if match_git_root(target, git_roots) is not None:
                    raise PermissionError(f"安全拦截：目标位于 Git 仓库内，拒绝删除 -> {target}")
                if session_backup_dir:
                    bkp_dst = os.path.join(session_backup_dir, "userdata_mods", os.path.basename(target))
                    os.makedirs(os.path.dirname(bkp_dst), exist_ok=True)
                    log_cb(f"  [备份实体副本] {target} -> {bkp_dst}")
                    shutil.copytree(target, bkp_dst, symlinks=True)
                    backup_used = True
                log_cb(f"  [删除实体副本] {target}")
                shutil.rmtree(target, onerror=_handle_remove_readonly)
                ok_count += 1
                log_cb("  [完成] 已卸载实体副本。")
        except Exception as exc:
            err_count += 1
            log_cb(f"  [错误] {exc}")

    return ok_count, err_count, (session_backup_dir if backup_used else None)


def convert_copies_to_symlinks(
    selected_items: List[LocalModItem],
    mod_repo_dir: str,
    backup_root_dir: str,
    git_roots: List[str],
    do_backup: bool,
    log_cb: Callable[[str], None],
) -> Tuple[int, int, Optional[str]]:
    """
    把 userdata/mods 里的实体复制 Mod 一键转为指向 mod_repo 的软连接：
    - 若 mod_repo 已有对应目录：备份并删掉 userdata/mods 里的实体副本，再建软连指向 mod_repo。
    - 若 mod_repo 尚无对应目录：先将实体副本完整归档复制到 mod_repo，再删除原实体副本并建软连。
    """
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    session_backup_dir = os.path.join(backup_root_dir, f"{timestamp}_to_symlink") if do_backup else None
    backup_used = False

    ok_count = 0
    err_count = 0

    for item in selected_items:
        log_cb(f"▶ 实体转软连接: {item.name} ({item.mod_id})")
        if item.status != LOCAL_ST_COPY or item.userdata_entry is None or item.userdata_entry.is_symlink:
            log_cb("  [跳过] 该项不是游戏中的实体复制目录。")
            continue

        ud_path = item.userdata_entry.path
        try:
            if item.repo_entry is not None:
                repo_target = item.repo_entry.path
            else:
                if not mod_repo_dir or not os.path.isdir(mod_repo_dir):
                    raise FileNotFoundError(tr("err_repo_invalid"))
                repo_target = os.path.join(mod_repo_dir, item.userdata_entry.folder_name)
                if not os.path.exists(repo_target):
                    log_cb(f"  [归档到 mod_repo] {ud_path} -> {repo_target}")
                    shutil.copytree(ud_path, repo_target, symlinks=False)

            if session_backup_dir:
                bkp_dst = os.path.join(session_backup_dir, "userdata_mods", item.userdata_entry.folder_name)
                os.makedirs(os.path.dirname(bkp_dst), exist_ok=True)
                log_cb(f"  [备份旧实体副本] {ud_path} -> {bkp_dst}")
                shutil.copytree(ud_path, bkp_dst, symlinks=True)
                backup_used = True

            log_cb(f"  [清理实体副本] {ud_path}")
            shutil.rmtree(ud_path, onerror=_handle_remove_readonly)

            kind = create_dir_link(repo_target, ud_path)
            ok_count += 1
            log_cb(f"  [完成] 已转为 {kind}：{ud_path} -> {repo_target}")
        except Exception as exc:
            err_count += 1
            log_cb(f"  [错误] {exc}")

    return ok_count, err_count, (session_backup_dir if backup_used else None)


# ---------------------------------------------------------------------------
# Git 仓库管理引擎（克隆 GitHub 链接 / 一键 Pull / 检查更新 / 安全删库）
# ---------------------------------------------------------------------------

GIT_ST_BEHIND = "git_behind"
GIT_ST_DIRTY = "git_dirty"
GIT_ST_CLEAN = "git_clean"

GIT_STATUS_META = {
    GIT_ST_BEHIND: ("git_st_behind", 0, "#C62828", "#FFEBEE"),
    GIT_ST_DIRTY:  ("git_st_dirty",  1, "#E65100", "#FFF3E0"),
    GIT_ST_CLEAN:  ("git_st_clean",  2, "#2E7D32", "#F1F8E9"),
}


@dataclass
class GitRepoInfo:
    name: str
    path: str
    remote_url: str
    web_url: str
    branch: str
    commit_hash: str
    commit_date: str
    commit_subject: str
    is_dirty: bool
    dirty_files: List[str] = field(default_factory=list)
    behind_count: int = -1   # -1 表示尚未检查远端，0 表示已是最新，>0 表示有 N 个新提交
    mods_in_repo: List[ModEntry] = field(default_factory=list)
    installed_mods: List[ModEntry] = field(default_factory=list)
    excluded_subdirs: List[str] = field(default_factory=list)

    @property
    def status_key(self) -> str:
        if self.behind_count > 0:
            return GIT_ST_BEHIND
        if self.is_dirty:
            return GIT_ST_DIRTY
        return GIT_ST_CLEAN

    @property
    def status_text(self) -> str:
        if self.behind_count > 0:
            return tr("git_txt_behind", count=self.behind_count)
        if self.is_dirty:
            return tr("git_txt_dirty", count=len(self.dirty_files))
        if self.behind_count == 0:
            return tr("git_txt_uptodate")
        return tr("git_txt_clean")


def is_git_available() -> bool:
    return shutil.which("git") is not None


def _run_git(args: List[str], cwd: Optional[str] = None, proxy_url: str = "", timeout: int = 180) -> Tuple[int, str, str]:
    """执行 git 子进程（Windows 静默无黑框，强制 UTF-8 解码）。"""
    cmd = ["git"]
    if proxy_url and proxy_url.strip():
        pu = proxy_url.strip()
        if "://" not in pu:
            pu = "http://" + pu
        cmd.extend(["-c", f"http.proxy={pu}", "-c", f"https.proxy={pu}"])
    cmd.extend(args)

    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        env=env,
        timeout=timeout,
        creationflags=creation_flags,
    )
    out = (proc.stdout or b"").decode("utf-8", errors="replace").strip()
    err = (proc.stderr or b"").decode("utf-8", errors="replace").strip()
    return proc.returncode, out, err


def normalize_github_url(raw_url: str) -> Tuple[str, str]:
    """
    把各种形式的 GitHub/Git 链接规范化成可 clone 的 URL 和推荐目录名。
    支持：
      - https://github.com/owner/repo
      - https://github.com/owner/repo.git
      - https://github.com/owner/repo/tree/main/some/subdir
      - owner/repo
      - 任意其他 .git / https:// / git@ 地址
    返回: (clone_url, repo_folder_name)
    """
    s = (raw_url or "").strip()
    if not s:
        raise ValueError(tr("err_git_empty_url"))

    # 匹配 owner/repo 简写
    if re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", s):
        owner, repo = s.split("/", 1)
        repo_clean = repo[:-4] if repo.endswith(".git") else repo
        return f"https://github.com/{owner}/{repo_clean}.git", sanitize_folder_name(repo_clean)

    # 匹配 github.com 任意网页链接（含 /tree/... /blob/... /releases 等）
    m = re.match(r"^https?://(?:www\.)?github\.com/([^/\s]+)/([^/\s?#]+)", s, re.I)
    if m:
        owner = m.group(1)
        repo = m.group(2)
        if repo.lower().endswith(".git"):
            repo = repo[:-4]
        return f"https://github.com/{owner}/{repo}.git", sanitize_folder_name(repo)

    # 其他通用 Git URL
    if s.startswith(("http://", "https://", "git@", "ssh://")):
        tail = s.rstrip("/").rsplit("/", 1)[-1]
        if tail.lower().endswith(".git"):
            tail = tail[:-4]
        return s, sanitize_folder_name(tail or "git_mod_repo")

    raise ValueError(tr("err_git_bad_url", url=s))


def _remote_to_web_url(remote_url: str) -> str:
    if not remote_url:
        return ""
    s = remote_url.strip()
    if s.startswith("git@github.com:"):
        s = "https://github.com/" + s[len("git@github.com:"):]
    if s.endswith(".git"):
        s = s[:-4]
    return s if s.startswith(("http://", "https://")) else ""


def inspect_git_repos(
    snapshot: Optional[WorkspaceSnapshot],
    prev_behind_map: Optional[Dict[str, int]] = None,
) -> List[GitRepoInfo]:
    """扫描 snapshot.repo_git_roots，提取每个本地 Git 仓库的分支、提交、状态与关联 Mod 列表。"""
    if snapshot is None or not snapshot.repo_git_roots:
        return []

    git_ok = is_git_available()
    prev_behind_map = prev_behind_map or {}
    excluded_abs = resolve_excluded_dir_paths(snapshot.mod_repo_dir, snapshot.excluded_repo_dirs)
    infos: List[GitRepoInfo] = []

    for gr in sorted(snapshot.repo_git_roots, key=lambda p: natural_sort_key(os.path.basename(p))):
        np_gr = norm_path(gr)
        repo_excluded: List[str] = []
        for ex_abs in excluded_abs:
            if is_subpath(ex_abs, gr) and norm_path(ex_abs) != np_gr:
                rel_sub = os.path.relpath(ex_abs, gr).replace("\\", "/")
                repo_excluded.append(rel_sub)
        repo_excluded.sort(key=natural_sort_key)

        mods_in = [
            e for entries in snapshot.repo_by_id.values() for e in entries
            if e.git_root and norm_path(e.git_root) == np_gr
        ]
        inst_in = [
            e for e in snapshot.ud_mods.values()
            if e.git_root and norm_path(e.git_root) == np_gr
        ]
        mods_in.sort(key=lambda x: natural_sort_key(x.name))
        inst_in.sort(key=lambda x: natural_sort_key(x.name))

        remote_url = ""
        branch = "-"
        commit_hash = "-"
        commit_date = "-"
        commit_subject = ""
        dirty_files: List[str] = []

        if git_ok:
            rc, out, _ = _run_git(["remote", "get-url", "origin"], cwd=gr, timeout=10)
            if rc == 0 and out:
                remote_url = out
            rc, out, _ = _run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=gr, timeout=10)
            if rc == 0 and out:
                branch = out
            rc, out, _ = _run_git(["log", "-1", "--format=%h%x1f%cs%x1f%s"], cwd=gr, timeout=10)
            if rc == 0 and out:
                parts = out.split("\x1f")
                if len(parts) >= 1:
                    commit_hash = parts[0]
                if len(parts) >= 2:
                    commit_date = parts[1]
                if len(parts) >= 3:
                    commit_subject = parts[2]
            rc, out, _ = _run_git(["status", "--short"], cwd=gr, timeout=15)
            if rc == 0 and out:
                dirty_files = [ln for ln in out.splitlines() if ln.strip()]

        infos.append(
            GitRepoInfo(
                name=os.path.basename(gr),
                path=gr,
                remote_url=remote_url,
                web_url=_remote_to_web_url(remote_url),
                branch=branch,
                commit_hash=commit_hash,
                commit_date=commit_date,
                commit_subject=commit_subject,
                is_dirty=bool(dirty_files),
                dirty_files=dirty_files,
                behind_count=prev_behind_map.get(np_gr, -1),
                mods_in_repo=mods_in,
                installed_mods=inst_in,
                excluded_subdirs=repo_excluded,
            )
        )

    infos.sort(key=lambda r: (GIT_STATUS_META[r.status_key][1], natural_sort_key(r.name)))
    return infos


def check_git_repos_updates(
    repos: List[GitRepoInfo],
    proxy_url: str,
    log_cb: Callable[[str], None],
) -> Tuple[Dict[str, int], int, int]:
    """
    对每个仓库执行 git fetch（不改本地工作区），统计落后上游的提交数。
    返回: (norm_path -> behind_count, 有更新的仓库数, 失败数)
    """
    if not is_git_available():
        raise RuntimeError(tr("err_git_not_found"))

    behind_map: Dict[str, int] = {}
    updatable = 0
    err_count = 0

    for repo in repos:
        log_cb(f"▶ 检查上游更新: {repo.name} ({repo.branch})")
        rc, _, err = _run_git(["fetch", "--prune"], cwd=repo.path, proxy_url=proxy_url, timeout=120)
        if rc != 0:
            err_count += 1
            log_cb(f"  [失败] git fetch 出错：{err}")
            continue

        rc2, out2, err2 = _run_git(["rev-list", "--count", "HEAD..@{u}"], cwd=repo.path, timeout=15)
        if rc2 != 0:
            # 没有配置 upstream 时回退 origin/<branch>
            rc2, out2, err2 = _run_git(["rev-list", "--count", f"HEAD..origin/{repo.branch}"], cwd=repo.path, timeout=15)

        if rc2 == 0 and out2.isdigit():
            cnt = int(out2)
            behind_map[norm_path(repo.path)] = cnt
            if cnt > 0:
                updatable += 1
                log_cb(f"  [发现更新] 上游有 {cnt} 个新提交可 Pull！")
            else:
                log_cb("  [已是最新] 与上游同步。")
        else:
            log_cb(f"  [提示] 无法计算落后提交数：{err2}")

    return behind_map, updatable, err_count


def pull_git_repos(
    repos: List[GitRepoInfo],
    proxy_url: str,
    log_cb: Callable[[str], None],
) -> Tuple[int, int, int]:
    """
    批量执行 git pull。
    返回: (实际拉取到新提交的仓库数, 已是最新数, 失败数)
    """
    if not is_git_available():
        raise RuntimeError(tr("err_git_not_found"))

    updated_cnt = 0
    uptodate_cnt = 0
    err_count = 0

    for repo in repos:
        log_cb(f"▶ 正在 Pull: {repo.name} ({repo.branch})")
        _, before_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo.path, timeout=10)

        rc, out, err = _run_git(["pull", "--ff-only"], cwd=repo.path, proxy_url=proxy_url, timeout=300)
        if rc != 0:
            # 如果因分叉导致 --ff-only 失败，给出清晰提示而不乱合并
            err_count += 1
            msg = err or out or "未知错误"
            log_cb(f"  [失败] {msg}")
            continue

        _, after_sha, _ = _run_git(["rev-parse", "HEAD"], cwd=repo.path, timeout=10)
        if before_sha and after_sha and before_sha != after_sha:
            updated_cnt += 1
            _, log_summary, _ = _run_git(["log", "--oneline", f"{before_sha}..{after_sha}", "-n", "8"], cwd=repo.path, timeout=10)
            log_cb(f"  [已更新] {before_sha[:7]} → {after_sha[:7]}（软连接到此仓库的 {len(repo.installed_mods)} 个 Mod 已自动生效）")
            if log_summary:
                for line in log_summary.splitlines():
                    log_cb(f"    • {line}")
        else:
            uptodate_cnt += 1
            log_cb("  [已是最新] 无需更新。")

    return updated_cnt, uptodate_cnt, err_count


def clone_git_repo(
    raw_url: str,
    mod_repo_dir: str,
    userdata_mods_dir: str,
    shallow: bool,
    auto_link_single: bool,
    proxy_url: str,
    log_cb: Callable[[str], None],
) -> Tuple[str, int, bool]:
    """
    从 GitHub 链接克隆仓库到 mod_repo。
    返回: (克隆后的本地路径, 检测到的 Mod 数量, 是否已自动软连单 Mod)
    """
    if not is_git_available():
        raise RuntimeError(tr("err_git_not_found"))
    if not mod_repo_dir or not os.path.isdir(mod_repo_dir):
        raise FileNotFoundError(tr("err_repo_invalid"))

    clone_url, folder_name = normalize_github_url(raw_url)
    dst_dir = os.path.join(mod_repo_dir, folder_name)
    if os.path.exists(dst_dir):
        raise FileExistsError(tr("err_repo_exists", path=dst_dir))

    log_cb(f"▶ 开始克隆仓库: {clone_url}")
    log_cb(f"  [目标路径] {dst_dir}")
    args = ["clone"]
    if shallow:
        args.extend(["--depth", "1"])
        log_cb("  [模式] 浅克隆 (--depth 1)")
    args.extend([clone_url, dst_dir])

    rc, out, err = _run_git(args, cwd=mod_repo_dir, proxy_url=proxy_url, timeout=600)
    if rc != 0:
        if os.path.isdir(dst_dir):
            shutil.rmtree(dst_dir, onerror=_handle_remove_readonly)
        raise RuntimeError(tr("err_git_clone_fail", msg=err or out))

    log_cb("  [克隆完成] 正在扫描仓库内包含的 Mod...")
    found_mods: List[Tuple[str, str, str]] = []  # (dir_path, mod_id, name)
    for root, dirs, files in os.walk(dst_dir, followlinks=False):
        dirs[:] = [d for d in dirs if d.lower() not in IGNORED_DIRS]
        if "modinfo.json" in files:
            info = load_modinfo(os.path.join(root, "modinfo.json"))
            if info:
                nm = strip_tags(info.get("name", os.path.basename(root)))
                mid = str(info.get("id") or info.get("ident") or nm).strip()
                found_mods.append((root, mid, nm))
            dirs.clear()

    log_cb(f"  [扫描结果] 仓库内共发现 {len(found_mods)} 个 Mod。")
    auto_linked = False

    if len(found_mods) == 1 and auto_link_single and userdata_mods_dir and os.path.isdir(userdata_mods_dir):
        mod_path, mod_id, mod_name = found_mods[0]
        link_name = os.path.basename(mod_path)
        link_dst = os.path.join(userdata_mods_dir, link_name)
        if not os.path.lexists(link_dst):
            kind = create_dir_link(mod_path, link_dst)
            auto_linked = True
            log_cb(f"  [自动软连接安装] ({kind}) {mod_name} ({mod_id}) -> {link_dst}")
        else:
            log_cb(f"  [提示] 游戏目录已存在同名项，未自动覆盖软连接：{link_dst}")
    elif len(found_mods) > 1:
        log_cb(f"  [大合集提示] 该仓库包含 {len(found_mods)} 个子 Mod，请到「🧩 本地 Mod 软连接装卸」页按需勾选软连接安装！")
    elif len(found_mods) == 0:
        log_cb("  [提示] 仓库内未检测到 modinfo.json（可能是音效包或贴图资源库）。")

    return dst_dir, len(found_mods), auto_linked


def delete_git_repos_safely(
    repos: List[GitRepoInfo],
    unlink_game_mods: bool,
    log_cb: Callable[[str], None],
) -> Tuple[int, int]:
    """
    安全移除本地 Git 仓库：
    - 若 unlink_game_mods=True，先安全解绑指向该仓库的所有 userdata/mods 软连接（防留断链）。
    - 再移除 mod_repo 里的 Git 仓库目录（Git 仓库可随时重新 clone，不做冗余大体积备份）。
    """
    ok_count = 0
    err_count = 0

    for repo in repos:
        log_cb(f"▶ 移除本地 Git 仓库: {repo.name}")
        try:
            if unlink_game_mods and repo.installed_mods:
                for ud in repo.installed_mods:
                    if ud.is_symlink and os.path.lexists(ud.path):
                        log_cb(f"  [解绑关联软连接] {ud.path}")
                        safe_remove_reparse_point(ud.path)

            if os.path.exists(repo.path):
                log_cb(f"  [删除仓库目录] {repo.path}")
                shutil.rmtree(repo.path, onerror=_handle_remove_readonly)

            ok_count += 1
            log_cb("  [完成] 仓库已移除。")
        except Exception as exc:
            err_count += 1
            log_cb(f"  [错误] {exc}")

    return ok_count, err_count
