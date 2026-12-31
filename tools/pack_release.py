#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/pack_release.py —— 打包 Windows 开箱即用便携版 zip（内置 Python 运行时 + 数据库）。

产物解压后直接双击 `启动.bat` 即可使用（目标机器无需安装 Python）：
  - 代码与资源：仓库源码（排除 .git / 缓存 / 构建产物 / ETL 中间库 / 图片缓存）
  - 内置运行时：runtime/python（复制当前虚拟环境的基础 Python + requests 依赖栈）
  - 数据：data/javdb.db（主库）与 data/javdb_user.db（用户库）用 SQLite 在线备份 API 做一致性快照
  - 说明：包根目录生成 `使用说明.txt`

默认输出 `dist/avbook_portable_win10_<YYYYMMDD>.zip`，使用 7-Zip 兼容命令行（7z / NanaZip）
加密为传统 ZipCrypto（Win10 资源管理器可直接输入密码解压；加 `--aes` 可改用 AES-256）。

用法：
  .venv\\Scripts\\python.exe tools\\pack_release.py
  .venv\\Scripts\\python.exe tools\\pack_release.py --out dist\\my.zip --aes
  .venv\\Scripts\\python.exe tools\\pack_release.py --keep-stage
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import shutil
import sqlite3
import subprocess
import sys
import sysconfig
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TOP_NAME = "avbook"
DEFAULT_PASSWORD = "gyym.avbook.01"
GUIDE_NAME = "使用说明.txt"

# 运行时第三方包（import 名；含 requests 的传递依赖）
RUNTIME_PACKAGES = ("requests", "urllib3", "certifi", "charset_normalizer", "idna")

# 整目录排除（按目录名，任意层级生效）
EXCLUDE_DIR_NAMES = {
    ".git",
    ".github",
    ".venv",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    ".idea",
    ".vscode",
    ".run",
    "build",
    "dist",
    "exports",
    "avbook.egg-info",
    "__pycache__",
}
# 相对仓库根的排除目录（不会进入扫描）
EXCLUDE_REL_DIRS = {
    "data/site_cache",
    "data/backups",
}
# 相对仓库根的排除文件
EXCLUDE_REL_FILES = {
    ".gitignore",
    ".gitattributes",
    ".ignore",
    ".env",
    "data/javdb_parsed.db",
    "data/javdb_parsed.db.tags",
}
# 相对仓库根的通配排除（仅对文件）
EXCLUDE_REL_GLOBS = (
    "*.pyc",
    "*.pyo",
    "*.log",
    "data/javdb_parsed.db-*",
    "data/javdb_parsed.db.*",
    "data/*.db-wal",
    "data/*.db-shm",
    "data/*.db-journal",
    "data/*.syncing",
    "data/*.building",
    "data/*.new",
    "data/*.bak*",
    "data/*.legacy*",
)
# 由在线备份单独生成的数据文件（普通拷贝时跳过）
DB_SNAPSHOT_FILES = ("data/javdb.db", "data/javdb_user.db")


def _log(msg: str) -> None:
    print(f"[pack] {msg}", flush=True)


def _excluded_rel_file(rel: str) -> bool:
    if rel in EXCLUDE_REL_FILES or rel in DB_SNAPSHOT_FILES:
        return True
    return any(fnmatch.fnmatch(rel, pat) for pat in EXCLUDE_REL_GLOBS)


def _copy_project(stage: Path) -> int:
    """拷贝仓库文件到 stage/avbook，跳过排除项（不进入 site_cache 等大目录）。"""
    dst_root = stage / TOP_NAME
    dst_root.mkdir(parents=True, exist_ok=True)
    count = 0
    for cur, dirs, files in os.walk(ROOT):
        cur_path = Path(cur)
        rel_cur = cur_path.relative_to(ROOT).as_posix()
        rel_cur = "" if rel_cur == "." else rel_cur
        # 原地剪枝，避免进入大目录
        kept_dirs = []
        for d in sorted(dirs):
            rel = f"{rel_cur}/{d}" if rel_cur else d
            if d in EXCLUDE_DIR_NAMES or rel in EXCLUDE_REL_DIRS:
                continue
            kept_dirs.append(d)
        dirs[:] = kept_dirs
        for f in sorted(files):
            rel = f"{rel_cur}/{f}" if rel_cur else f
            if _excluded_rel_file(rel):
                continue
            src_file = cur_path / f
            dst_file = dst_root / rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)
            count += 1
    return count


def _copy_runtime(stage: Path) -> Path:
    """复制当前虚拟环境的基础 Python 为 stage/avbook/runtime/python，并装入 requests 依赖栈。"""
    base = Path(sys.base_prefix)
    if not (base / "python.exe").exists():
        raise RuntimeError(f"当前解释器不是 Windows Python 布局，找不到 {base / 'python.exe'}")
    dst = stage / TOP_NAME / "runtime" / "python"
    ignore = shutil.ignore_patterns(
        "__pycache__", "site-packages", "idlelib", "tkinter", "turtledemo", "ensurepip", "include", "libs", "Scripts"
    )
    shutil.copytree(base, dst, ignore=ignore)
    site = dst / "Lib" / "site-packages"
    site.mkdir(parents=True, exist_ok=True)
    venv_site = Path(sysconfig.get_path("purelib"))
    for name in RUNTIME_PACKAGES:
        pkg = venv_site / name
        if not pkg.is_dir():
            raise RuntimeError(f"当前环境缺少运行时依赖 {name}（{pkg} 不存在）")
        shutil.copytree(pkg, site / name, ignore=shutil.ignore_patterns("__pycache__"))
        for dist_info in sorted(venv_site.glob(f"{name}-*.dist-info")):
            shutil.copytree(dist_info, site / dist_info.name, ignore=shutil.ignore_patterns("__pycache__"))
    # 验证便携运行时能独立导入依赖
    probe = subprocess.run(
        [str(dst / "python.exe"), "-I", "-c",
         "import sys, requests, sqlite3, ssl; print(sys.version.split()[0], requests.__version__)"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if probe.returncode != 0:
        raise RuntimeError(f"便携 Python 自检失败：\n{probe.stdout}\n{probe.stderr}")
    _log(f"内置运行时就绪：Python {probe.stdout.strip()}（{dst}）")
    return dst


def _snapshot_db(src_path: Path, dst_path: Path, label: str) -> None:
    """用 SQLite 在线备份 API 生成一致性快照（WAL 中未 checkpoint 的数据也会包含）。"""
    dst_path.parent.mkdir(parents=True, exist_ok=True)
    if dst_path.exists():
        dst_path.unlink()
    src = sqlite3.connect(str(src_path))
    dst = sqlite3.connect(str(dst_path))
    page_bytes = src.execute("PRAGMA page_size").fetchone()[0]
    last = [time.monotonic()]
    finished = [False]

    def progress(_status: int, remaining: int, total: int) -> None:
        if remaining == 0:
            finished[0] = True
        now = time.monotonic()
        if remaining == 0 or now - last[0] >= 3.0:
            last[0] = now
            done = total - remaining
            pct = 100.0 * done / total if total else 100.0
            _log(f"  快照 {label}: {pct:5.1f}% ({done * page_bytes / 1048576:.0f}/{total * page_bytes / 1048576:.0f} MB)")

    try:
        while not finished[0]:
            src.backup(dst, pages=4096, progress=progress)
    finally:
        dst.close()
        src.close()


def _write_guide(stage: Path, password: str) -> None:
    text = f"""AvBook 便携版（Windows 10/11 x64）
==================================================

本包已内置运行环境（runtime\\python，Python 3.13）和数据库，解压即用，无需安装 Python。

一、启动
1. 把压缩包解压到任意目录（例如 D:\\avbook），路径尽量不要含空格。
   压缩包解压密码：{password}
2. 双击目录里的「启动.bat」。
3. 稍等几秒，浏览器会自动打开 http://127.0.0.1:8765/ （若 8765 被占用会自动改用 8766/8767）。
4. 关闭那个黑色命令行窗口即停止服务；服务运行中再次双击「启动.bat」会自动重启并关掉旧窗口。

二、包内数据
- data\\javdb.db        主库（只读，浏览/搜索/筛选用）
- data\\javdb_user.db   用户库（想看/看过/清单/收藏/标签覆盖/主题设置等，写入都存这里）
- config.toml           站点配置（主题预设、评论区 giscus 等）

三、常见问题
- 浏览器没有自动打开：手动访问命令行窗口里显示的地址即可。
- 想看/设置等数据都在 data\\javdb_user.db；备份时复制整个 data 目录即可。
- 端口 8765-8767 全被占用：关闭占用端口的程序后重试。
- 安全软件若拦截 python.exe，请放行 runtime\\python\\python.exe。
"""
    path = stage / TOP_NAME / GUIDE_NAME
    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8-sig"))


def _find_7z() -> str:
    env = os.environ.get("AVBOOK_7Z")
    candidates = [env, shutil.which("7z"), shutil.which("7za"), shutil.which("7zz")]
    candidates += [
        r"C:\Program Files\7-Zip\7z.exe",
        r"C:\Program Files (x86)\7-Zip\7z.exe",
        str(Path.home() / "AppData" / "Local" / "Microsoft" / "WindowsApps" / "7z.exe"),
    ]
    for cand in candidates:
        if cand and Path(cand).exists():
            return str(cand)
    raise RuntimeError("未找到 7z 命令行（7-Zip / NanaZip）。请安装后重试，或设置环境变量 AVBOOK_7Z 指向 7z.exe")


def _make_zip(stage: Path, zip_path: Path, password: str, *, aes: bool, level: int) -> None:
    sevenzip = _find_7z()
    method = "AES256" if aes else "ZipCrypto"
    if zip_path.exists():
        zip_path.unlink()
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        sevenzip, "a", "-tzip", f"-p{password}", f"-mem={method}", f"-mx={level}", "-mmt=on", "-bso0", "-bsp0",
        str(zip_path), TOP_NAME,
    ]
    _log(f"压缩加密中（{method}，-mx={level}）：{zip_path.name}")
    proc = subprocess.run(cmd, cwd=str(stage), capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"7z 打包失败（退出码 {proc.returncode}）：\n{_decode_console(proc.stdout)}\n{_decode_console(proc.stderr)}"
        )


def _decode_console(data: bytes) -> str:
    """7z 在 Windows 控制台按本地代码页输出（中文系统为 GBK），这里按 utf-8 → gbk 顺序容错解码。"""
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _verify_zip(zip_path: Path, password: str, sevenzip: str) -> tuple[int, bool]:
    """只读中央目录校验：条目数、加密标记、关键文件是否存在。"""
    proc = subprocess.run(
        [sevenzip, "l", "-tzip", f"-p{password}", "-slt", str(zip_path)],
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"压缩包校验失败：\n{_decode_console(proc.stdout)}\n{_decode_console(proc.stderr)}")
    out = _decode_console(proc.stdout)
    entries = 0
    encrypted = False
    names: set[str] = set()
    for line in out.splitlines():
        if line.startswith("Path = "):
            entries += 1
            names.add(line[len("Path = "):].strip().replace("\\", "/"))
        elif line.startswith("Encrypted = ") and line.strip().endswith("+"):
            encrypted = True
    required = {
        f"{TOP_NAME}/启动.bat",
        f"{TOP_NAME}/{GUIDE_NAME}",
        f"{TOP_NAME}/runtime/python/python.exe",
        f"{TOP_NAME}/data/javdb.db",
        f"{TOP_NAME}/data/javdb_user.db",
    }
    missing = sorted(required - names)
    if missing:
        raise RuntimeError(f"压缩包缺少关键文件：{missing}")
    return entries, encrypted


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="打包 AvBook Windows 开箱即用便携版 zip")
    ap.add_argument("--out", help="输出 zip 路径（默认 dist/avbook_portable_win10_<YYYYMMDD>.zip）")
    ap.add_argument("--password", default=DEFAULT_PASSWORD, help=f"压缩包密码（默认 {DEFAULT_PASSWORD}）")
    ap.add_argument("--aes", action="store_true", help="使用 AES-256 加密（默认 ZipCrypto，兼容 Win10 资源管理器解压）")
    ap.add_argument("--level", type=int, default=5, help="压缩级别 0-9（默认 5）")
    ap.add_argument("--keep-stage", action="store_true", help="保留 build/pack_release 临时目录（便于排查）")
    ap.add_argument("--no-zip", action="store_true", help="只准备临时目录，不生成 zip（配合 --keep-stage 调试）")
    args = ap.parse_args(argv)

    t0 = time.monotonic()
    zip_path = Path(args.out) if args.out else ROOT / "dist" / f"avbook_portable_win10_{datetime.now():%Y%m%d}.zip"
    if not zip_path.is_absolute():
        zip_path = (ROOT / zip_path).resolve()

    main_db = ROOT / "data" / "javdb.db"
    user_db = ROOT / "data" / "javdb_user.db"
    if not main_db.exists():
        print(f"错误：找不到主库 {main_db}", file=sys.stderr)
        return 1
    free = shutil.disk_usage(ROOT).free
    need = main_db.stat().st_size + 2 * 1024 ** 3
    if free < need:
        print(f"错误：磁盘剩余空间不足（需要约 {need / 1024 ** 3:.1f} GB，当前 {free / 1024 ** 3:.1f} GB）", file=sys.stderr)
        return 1

    stage_root = ROOT / "build" / "pack_release"
    if stage_root.exists():
        shutil.rmtree(stage_root)
    stage_root.mkdir(parents=True)

    try:
        _log("复制项目文件（跳过 .git / 缓存 / site_cache / javdb_parsed.db*）……")
        n_files = _copy_project(stage_root)
        _log(f"已复制 {n_files} 个文件")

        _log("生成数据库一致性快照……")
        _snapshot_db(main_db, stage_root / TOP_NAME / "data" / "javdb.db", "javdb.db")
        if user_db.exists():
            _snapshot_db(user_db, stage_root / TOP_NAME / "data" / "javdb_user.db", "javdb_user.db")
        else:
            _log("警告：未找到 data/javdb_user.db，包内将不含用户库")

        _log("复制便携 Python 运行时……")
        _copy_runtime(stage_root)
        _write_guide(stage_root, args.password)

        if args.no_zip:
            _log(f"已准备临时目录（--no-zip）：{stage_root}")
            return 0

        _make_zip(stage_root, zip_path, args.password, aes=args.aes, level=args.level)
        entries, encrypted = _verify_zip(zip_path, args.password, _find_7z())
        if not encrypted:
            raise RuntimeError("压缩包未加密，请检查 7z 参数")
        size_mb = zip_path.stat().st_size / 1048576
        _log(f"完成：{zip_path}")
        _log(f"  大小 {size_mb:.1f} MB，条目 {entries} 个，加密 {'AES-256' if args.aes else 'ZipCrypto'}，耗时 {time.monotonic() - t0:.0f}s")
        return 0
    finally:
        if not args.keep_stage and not args.no_zip:
            shutil.rmtree(stage_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
