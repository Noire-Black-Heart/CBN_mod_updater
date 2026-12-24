# Cataclysm: Bright Nights Mod Manager (CBN Mod Manager)

<p align="center">
  <a href="#english"><b>English</b></a> &nbsp;|&nbsp; <a href="#简体中文"><b>简体中文</b></a>
</p>

> [!IMPORTANT]
> **Compatibility Notice / 适用版本声明**
>
> - **EN:** This tool is currently designed **exclusively for [*Cataclysm: Bright Nights* (CBN)](https://github.com/cataclysmbnteam/Cataclysm-BN)**. It connects to the Bright Nights official mod registry (`mods.cataclysmbn.org`) and follows CBN's mod structure and built-in mod layout. **It is NOT intended for Cataclysm: Dark Days Ahead (CDDA) or other forks.**
> - **中文：** 本工具目前**仅适用于 [*Cataclysm: Bright Nights* (CBN)](https://github.com/cataclysmbnteam/Cataclysm-BN)（BN 分支）**。工具内置对接 BN 官方 Mod 站（`mods.cataclysmbn.org`）并适配 BN 的本体内置 Mod 结构，**不适用于 CDDA 原版主线或其他 fork 分支**。

---

<a id="english"></a>

## English

A lightweight, **zero-dependency** desktop GUI mod manager for **Cataclysm: Bright Nights**, built with pure Python 3 standard library (`tkinter`).

It adopts a **Central Local Mod Repository + Symlink/Junction Installation** workflow: all mods (from the official BN registry, GitHub repos, or unpacked third-party modpacks) are stored and updated in one local repository, then linked into your game's mod directory safely—so uninstalling or updating mods never destroys your source files.

### ✨ Key Features

- **🌐 BN Official Mod Registry (`mods.cataclysmbn.org`)**
  - Browse active mods from the official Bright Nights mod index (automatically excludes yanked/non-mod entries).
  - Track installed versions and upstream commit SHAs to detect online updates.
  - Smart partial ZIP extraction (`extract_path`-aware): extracts only the mod subfolder without unpacking huge unrelated assets (e.g., 500MB+ soundpacks in monorepos).
  - One-click download to your Local Mod Repo and auto-install via directory symlink/junction.

- **🧩 Local Symlink / Junction Mod Manager**
  - Unified view of every mod in your Local Mod Repo (including deeply nested sub-mods inside multi-mod packs like Kenan/Rogall) and your Mod Install Dir.
  - **Safe Install & Safe Uninstall**: Creates relative directory symlinks (automatically falls back to Windows Directory Junctions `mklink /J` when Developer Mode/Admin rights are unavailable). Uninstalling only unlinks the link stub—**source files in your Local Mod Repo are never touched**.
  - **Convert Legacy Copies to Symlinks**: Migrate old copied mod folders in `userdata/mods` into your Local Mod Repo and replace them with symlinks (with optional automatic backup).
  - Broken symlink detection and cleanup.

- **🐙 Git Repository Manager**
  - Paste any GitHub URL or `owner/repo` shorthand to clone directly into your Local Mod Repo (supports shallow clone `--depth 1` and auto-symlinking single-mod repos).
  - Batch `git fetch` to check upstream commit updates across all cloned mod repositories.
  - One-click `git pull --ff-only`—any sub-mods symlinked into the game take effect immediately.
  - Safe repository removal: automatically unlinks dependent game symlinks before deleting a repository to prevent broken links.

- **📦 Third-Party Modpack Diff & Safe Update**
  - Content-based **SHA-256 3-way comparison** between unpacked third-party modpacks (e.g., from forums or community archives), your Local Mod Repo, and your Mod Install Dir.
  - Distinguishes between updates to installed mods, repo-only updates, new mods, and identical mods.
  - **Clean backup-before-replace** updates (no dirty file merges) with strict **Git repository write protection**.

- **🏛️ Built-in (Stock) Mod Overlap Detector**
  - Select your `cataclysm-bn-tiles.exe` to automatically locate `<BN Game Dir>/data/mods`.
  - Detects external mods that have already been mainlined into the base game, while distinguishing `obsolete: true` stock placeholders.
  - Safely clean up redundant external copies/symlinks in one click.

- **🌍 Instant Bilingual UI (EN / 中文) & Portable Config**
  - Switch between **English** and **简体中文** on the fly from the top-right toolbar—no restart required.
  - Auto-detects OS language on first launch.
  - Configurable Backup directory, Cache/Temp directory (with one-click cache cleaner), and HTTP proxy (for both BN registry downloads and Git operations).

---

### 📋 Requirements

- **OS:** Windows 10 / 11 (primary target; symlinks & junctions supported without admin rights). Linux/macOS should also work with Python + Tk installed.
- **Python:** Python **3.10+** with standard `tkinter` included (no `pip install` required).
- **Git (Optional):** Required only if you use the **Git Repositories** tab to clone/fetch/pull GitHub repos.

---

### 🚀 Quick Start

1. Clone or download this repository:
   ```bash
   git clone https://github.com/Noire-Black-Heart/CBN_mod_updater.git
   cd CBN_mod_updater
   ```
2. Launch the GUI:
   - **Windows:** Double-click `启动Mod更新工具.bat`, or run:
     ```bash
     python mod_updater.py
     ```
   - **CLI quick summary (optional):**
     ```bash
     python mod_updater.py --cli --lang en
     ```
3. Open the **⚙️ Settings** tab and configure your directories (any field can be left blank if unused):

| Setting | Description | Typical Example |
| :--- | :--- | :--- |
| **Local Mod Repo** | Central storage folder where all downloaded/cloned mods live | `.../bn/mod_repo` |
| **Mod Install Dir** | Folder scanned by CBN for external mods (links are created here) | `.../bn/userdata/mods` (Catapult/Dabdoob) or `<game>/mods` |
| **BN Game Directory** | Pick `cataclysm-bn-tiles.exe` to auto-detect `data/mods` | `.../bn/game0` |
| **Third-Party Pending Mods (Optional)** | Unpacked third-party modpack folder for diffing & importing | *(Leave blank when not in use)* |

> [!TIP]
> **Using with Catapult / Dabdoob Launchers:**
> Because some launchers remove folders recursively when uninstalling mods—which on Windows can accidentally delete the target files behind a symlink—it is recommended to manage mod installation and uninstallation exclusively through this tool once you switch to symlinks.

---

### 📂 Project Structure

```text
.
├── mod_updater.py         # Tkinter GUI & CLI entry point
├── mod_core.py            # Core engine (scanner, BN registry, symlinks, Git, SHA-256 diff, backups)
├── mod_i18n.py            # Internationalization (zh / en translations)
├── 启动Mod更新工具.bat     # Windows no-console launcher (pythonw)
└── .gitignore             # Excludes local config.json, caches, temp files, and backups
```

### 🛡️ Safety Guarantees

- **Symlink-Safe Uninstallation:** Only unlinks directory reparse points (`os.unlink` / `os.rmdir`), never recursively removes target source folders.
- **Git Write Protection:** Third-party diff updates and built-in cleanup will never overwrite or delete files inside a Git repository.
- **Backup Before Replace:** Replacing or deleting real mod folders automatically backs up the previous copy first (configurable in Settings).

---

<a id="简体中文"></a>

## 简体中文

一款专为 **Cataclysm: Bright Nights（CBN）** 打造的轻量级、**零第三方依赖**桌面端 Mod 管理工具，完全基于 Python 3 标准库与 `tkinter` 开发。

本工具采用 **「本地 Mod 总仓库 + 符号链接（Symlink / Junction）安装」** 的管理架构：无论是来自 BN 官方 Mod 站、GitHub 仓库还是第三方整合包的 Mod，全部集中存放在本地仓库中统一更新，并通过目录软连接挂载到游戏 Mod 目录——卸载或更新时绝不伤及源文件。

### ✨ 核心功能

- **🌐 BN 官方 Mod 站在线安装与更新（`mods.cataclysmbn.org`）**
  - 直连 Bright Nights 官方 Mod 索引（自动过滤已下架/非 Mod 条目）。
  - 自动记录已下载 Mod 的版本号与上游 Commit SHA，一键检测在线更新。
  - **智能局部解压**：自动识别 `extract_path`，只提取 Mod 自身子目录，避免把包含数百 MB 音乐包的大仓库整包解压占满硬盘。
  - 一键拉取到本地仓库并自动软连接安装到游戏目录。

- **🧩 本地 Mod 软连接装卸管理**
  - 统一展示本地仓库中的所有 Mod（支持深入扫描如 Kenan、Rogall 等多 Mod 大合集仓库内的每个独立子 Mod）以及游戏安装目录中的 Mod 状态。
  - **安全安装 / 安全卸载**：优先创建相对路径符号链接，Windows 权限不足时自动无感回退为目录联接（Junction，无需管理员权限）；卸载软连接时**仅移除链接壳子，本地仓库源文件毫发无伤**。
  - **实体副本一键转软连接**：可将旧启动器直接复制进 `userdata/mods` 的实体目录归档至本地仓库，并自动替换为软连接（支持操作前备份）。
  - 自动检测并清理失效的断链。

- **🐙 Git 仓库管理**
  - 直接粘贴任意 GitHub 链接或 `owner/repo` 简写，一键克隆到本地仓库（支持 `--depth 1` 浅克隆；单 Mod 仓库可自动软连接安装）。
  - 批量 `git fetch` 检测所有本地 Git 仓库是否有上游新提交。
  - 一键 `git pull --ff-only` 更新所有仓库，已软连接进游戏的子 Mod 自动生效。
  - **安全删库**：删除本地 Git 仓库前会自动解绑游戏中依赖该仓库的软连接，防止残留失效链接。

- **📦 第三方 Mod 整合包比对与安全更新**
  - 基于文件 **SHA-256 内容哈希**的三方比对（第三方整合包 vs 本地 Mod 仓库 vs Mod 安装目录），精准区分「已装有更新 / 仓库有更新 / 本地未收录新 Mod / 内容一致」。
  - 更新前自动备份旧版并采用「先清后写」干净替换（避免脏文件残留），且严格保护 Git 仓库不被覆盖。

- **🏛️ 游戏本体内置 Mod 重合检测与清理**
  - 在设置中选中 `cataclysm-bn-tiles.exe` 后自动定位 `<BN 游戏目录>/data/mods`。
  - 自动揪出已被游戏本体收录内置的外部重复 Mod，并能区分本体内的 `obsolete: true` 弃用占位项，一键安全清理冗余副本。

- **🌍 右上角中英双语实时切换 & 灵活配置**
  - 主界面右上角随时一键切换 **简体中文 / English**，无需重启且保留当前所在标签页；首次启动自动跟随系统语言。
  - 支持自定义备份目录、缓存与临时目录（附一键清理缓存）以及 HTTP 代理（同时作用于官方站下载与 Git 操作）。

---

### 📋 运行环境

- **操作系统：** Windows 10 / 11（主力适配平台，无需管理员权限即可使用目录联接）；Linux / macOS 在具备 Python + Tk 环境下亦可运行。
- **Python：** Python **3.10+**（使用标准库 `tkinter`，**无需 `pip install` 任何第三方依赖**）。
- **Git（可选）：** 仅在使用「🐙 Git 仓库管理」功能（克隆 / 检查更新 / Pull）时需要系统已安装 Git 并加入 `PATH`。

---

### 🚀 快速开始

1. 克隆或下载本仓库到本地任意目录：
   ```bash
   git clone https://github.com/Noire-Black-Heart/CBN_mod_updater.git
   cd CBN_mod_updater
   ```
2. 启动工具：
   - **Windows 推荐：** 直接双击 `启动Mod更新工具.bat`（静默启动无黑框），或在终端运行：
     ```bash
     python mod_updater.py
     ```
   - **命令行快速查看摘要（可选）：**
     ```bash
     python mod_updater.py --cli --lang zh
     ```
3. 点击右上角 **⚙️ 目录与设置**，按你的本地情况配置目录（不用的目录可以留空）：

| 设置项 | 说明 | 常见示例 |
| :--- | :--- | :--- |
| **本地 Mod 仓库** | 集中存放官方站下载、Git 克隆及整合包收集的 Mod 总仓库 | `.../bn/mod_repo` |
| **Mod 安装目录** | 游戏实际读取外部 Mod 的目录（本工具在此创建软连接） | `.../bn/userdata/mods`（Catapult / Dabdoob）或 `<游戏目录>/mods` |
| **BN 游戏目录** | 点击「选主程序...」选中 `cataclysm-bn-tiles.exe`，自动读取 `data/mods` | `.../bn/game0` |
| **第三方待安装 Mod 目录（可选）** | 放入网盘/论坛下载并解压的第三方整合包，用于差异比对；用完可留空 | *（不用时留空即可）* |

> [!TIP]
> **搭配 Catapult / Dabdoob 启动器使用建议：**
> 部分启动器在卸载 Mod 时会递归删除目标目录，在 Windows 下可能导致软连接指向的源文件被一并删除。建议统一使用本工具进行 Mod 的软连接安装、更新与安全卸载，启动器仅用于启动/更新游戏本体。

---

### 📂 项目文件结构

```text
.
├── mod_updater.py         # Tkinter 图形界面与 CLI 入口
├── mod_core.py            # 核心引擎（目录扫描、官方站拉取、软连接管理、Git 管理、SHA-256 比对、备份）
├── mod_i18n.py            # 国际化语言包（简体中文 / English）
├── 启动Mod更新工具.bat     # Windows 无黑框一键启动脚本（pythonw）
└── .gitignore             # 自动忽略本地 config.json、缓存、临时目录及备份
```

### 🛡️ 安全机制

- **软连接安全解绑：** 卸载软连接时仅移除链接壳子（`os.unlink` / `os.rmdir`），绝不递归删除源文件。
- **Git 仓库写保护：** 第三方整合包覆盖更新与内置重复项清理均会自动跳过 Git 托管目录，防止破坏仓库历史。
- **替换前自动备份：** 覆盖更新或清理实体副本前默认自动备份旧版本，随时可找回。

---

### 📄 License

This project is licensed under the [MIT License](LICENSE). / 本项目基于 [MIT 协议](LICENSE) 开源。
