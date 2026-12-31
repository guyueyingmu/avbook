#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/repo_map.py —— 生成 docs/MAP.md（仓库地图：文件清单、路由映射、数据表关系）。

用法：
  .venv\\Scripts\\python.exe tools\\repo_map.py            # 生成/更新 docs/MAP.md
  .venv\\Scripts\\python.exe tools\\repo_map.py --check    # 只校验 docs/MAP.md 是否最新（CI 用）
"""
from __future__ import annotations

import argparse
import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OUT = ROOT / "docs" / "MAP.md"

DIR_NOTES = {
    "avbook": "主程序包（HTTP 适配层、服务编排、领域模型、数据访问、纯视图）",
    "avbook/db": "主库只读查询（显式传参的查询函数 + CatalogRepo 编排）",
    "avbook/etl": "离线 ETL：解析 / 物化 / 增量 / 收尾 / LTX",
    "avbook/services": "HTTP 无关业务用例编排与 ViewModel / ViewContext",
    "avbook/views": "纯 HTML 渲染（零 IO，不 import db/userdb/config）",
    "avbook/userdb": "用户库读写（UserCore + UserStore）",
    "avbook/static": "原生 CSS / JS（无构建步骤）",
    "avbook/taxonomy": "标签分类数据 TOML（panels / aliases / concepts）",
    "tools": "命令行工具（建库 / 构建 / 同步 / 补标 / 自检 / 预缓存 / 文档与门禁）",
    "tests": "unittest 测试（临时目录夹具，不碰真实 data/）",
    "tests/js": "Node 原生测试（node --test）",
    "docs": "文档（5 篇专题 + 自动生成的 MAP.md）",
}


def _py_summary(path: Path) -> str:
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError):
        return ""
    doc = ast.get_docstring(tree)
    if doc:
        return doc.strip().splitlines()[0].strip()
    return ""


def _text_summary(path: Path) -> str:
    if path.suffix == ".py":
        return _py_summary(path)
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (UnicodeDecodeError, OSError):
        return ""
    for line in lines[:3]:
        s = line.strip()
        if s.startswith("/*"):
            s = s[2:].strip()
            if s.startswith("AvBook "):
                s = s[len("AvBook "):]
            return s.rstrip("*/ ").strip()
        if s.startswith("#") and not s.startswith("#!"):
            return s.lstrip("# ").strip()
        if s:
            break
    return ""


def _files() -> list[tuple[str, int, str]]:
    rows: list[tuple[str, int, str]] = []
    for base in ("avbook", "tools", "tests", "docs"):
        root = ROOT / base
        if not root.exists():
            continue
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            if "__pycache__" in p.parts or p.name == "MAP.md":
                continue
            if p.suffix not in {".py", ".js", ".css", ".cjs", ".mjs", ".sql", ".toml", ".md", ".html"}:
                continue
            rel = p.relative_to(ROOT).as_posix()
            lines = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
            rows.append((rel, lines, _text_summary(p)))
    # 根目录关键文件
    for name, note in (
        ("README.md", "项目门面与文档导航"),
        ("AGENTS.md", "AI agent 维护须知（仓库地图 / 必读路由 / 门禁）"),
        ("pyproject.toml", "打包配置、avbook 入口、ruff/mypy 配置"),
        ("config.example.toml", "站点与主题配置示例"),
        ("启动.bat", "Windows 一键启动/重启"),
    ):
        p = ROOT / name
        if p.exists():
            rows.insert(0, (name, len(p.read_text(encoding="utf-8", errors="replace").splitlines()), note))
    return rows


def _routes_section() -> list[str]:
    from avbook import server

    lines = ["## 路由 → 用例 / 处理函数映射", "", "### JSON API（`API_ROUTES`）", "",
             "| 路径 | 方法 | 处理函数 |", "|---|---|---|"]
    for path, methods in server.API_ROUTES.items():
        for method, fn in methods.items():
            mod = getattr(fn, "__module__", "?")
            qual = getattr(fn, "__qualname__", "?")
            if "<lambda>" in qual:
                target = f"`{mod}`（lambda 内联调用 service）"
            else:
                target = f"`{mod}.{qual}`"
            lines.append(f"| `{path}` | {method} | {target} |")
    lines += ["", "### 页面与资源路由（`PAGE_ROUTES`）", "", "| 方法 | 正则 | 处理函数 |", "|---|---|---|"]
    for method, pattern, fn in server.PAGE_ROUTES:
        qual = getattr(fn, "__qualname__", "?")
        lines.append(f"| {method} | `{pattern.pattern}` | `avbook.server.{qual}` |")
    return lines


def _schema_section() -> list[str]:
    schema = (ROOT / "avbook" / "schema.sql").read_text(encoding="utf-8")
    tables: list[str] = []
    rels: list[str] = []
    for m in re.finditer(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\((.*?)\)\s*;", schema, re.S | re.I):
        name, body = m.group(1), m.group(2)
        tables.append(name)
        for fk in re.finditer(r"REFERENCES\s+(\w+)\s*\((\w+)\)", body, re.I):
            rels.append(f"- `{name}` → `{fk.group(1)}.{fk.group(2)}`")
    # 去掉重复（同一对表可能多列引用）
    rels = list(dict.fromkeys(rels))
    lines = ["## 主库数据表关系（`avbook/schema.sql`）", "",
             f"共 {len(tables)} 张表：" + "、".join(f"`{t}`" for t in tables) + "。", "",
             "外键引用关系：", ""]
    lines += rels or ["- （schema 未声明外键，关系由查询代码维护）"]
    lines += ["", "用户库表见 `avbook/userdb/core.py`（`_SCHEMA_V1_DDL`），独立文件 `data/javdb_user.db`，与主库不 ATTACH。"]
    return lines


def render() -> str:
    lines = [
        "# 仓库地图（自动生成）",
        "",
        "> 本文件由 `tools/repo_map.py` 生成，**不要手工编辑**；改代码后运行 "
        "`.venv\\Scripts\\python.exe tools/repo_map.py` 更新，CI 用 `--check` 校验是否最新。",
        "",
        "## 目录职责",
        "",
        "| 目录 | 职责 |",
        "|---|---|",
    ]
    for d, note in DIR_NOTES.items():
        lines.append(f"| `{d}/` | {note} |")
    lines += ["", "## 文件清单（行数 / 职责）", ""]
    cur_dir = None
    for rel, n, summary in _files():
        d = rel.rsplit("/", 1)[0] if "/" in rel else "."
        if d != cur_dir:
            cur_dir = d
            lines += ["", f"### `{d}`", "", "| 文件 | 行数 | 职责 |", "|---|---:|---|"]
        lines.append(f"| `{rel}` | {n} | {summary or '—'} |")
    lines.append("")
    lines += _routes_section()
    lines.append("")
    lines += _schema_section()
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成或校验 docs/MAP.md")
    ap.add_argument("--check", action="store_true", help="只校验，不写文件")
    args = ap.parse_args(argv)
    content = render()
    if args.check:
        if not OUT.exists():
            print("FAIL docs/MAP.md 不存在，请运行 tools/repo_map.py")
            return 1
        if OUT.read_text(encoding="utf-8") != content:
            print("FAIL docs/MAP.md 已过期，请运行 tools/repo_map.py 更新")
            return 1
        print("OK docs/MAP.md 与代码一致")
        return 0
    OUT.write_text(content, encoding="utf-8")
    print(f"已生成 {OUT.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
