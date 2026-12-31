"""文档契约测试：代码中的对外契约必须在 docs/ 中有对应描述。

校验三类事实来源：
1. `avbook.server.API_ROUTES` 的路径与方法 ↔ `docs/架构与契约.md` 的接口速查总表；
2. `tools/*.py` 的 argparse 选项 ↔ `docs/` 文本；
3. 代码中读取的 `JAVDB_*` 环境变量 ↔ `docs/` 文本。

新增接口/参数/环境变量时如果忘了写文档，本测试会直接失败并列出缺失项。
"""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
HTTP_DOC = DOCS / "架构与契约.md"


def _all_docs_text() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(DOCS.glob("*.md")))


def _api_table_rows() -> dict[str, tuple[bool, bool]]:
    """解析 HTTP 文档的接口速查总表：path -> (GET, POST)。"""
    rows: dict[str, tuple[bool, bool]] = {}
    in_section = False
    section_level = 0
    for line in HTTP_DOC.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^(#{1,6}) ", line)
        if m and "3.2" in line and "接口速查总表" in line:
            in_section = True
            section_level = len(m.group(1))
            continue
        if in_section and m and len(m.group(1)) <= section_level:
            break
        if not in_section or not line.startswith("| `/api/"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        path = cells[0].strip("`")
        rows[path] = (cells[1] == "✔", cells[2] == "✔")
    return rows


def _cli_options(tool_path: Path) -> set[str]:
    """静态解析 argparse `add_argument("--xxx")` 的长选项。"""
    tree = ast.parse(tool_path.read_text(encoding="utf-8"))
    opts: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not (isinstance(func, ast.Attribute) and func.attr == "add_argument"):
            continue
        for arg in node.args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value.startswith("--"):
                opts.add(arg.value)
    return opts


def _env_vars() -> set[str]:
    """代码中通过 os.environ.get/os.getenv 读取的环境变量名。"""
    names: set[str] = set()
    for base in ("avbook", "tools"):
        for p in sorted((ROOT / base).rglob("*.py")):
            text = p.read_text(encoding="utf-8")
            names |= set(re.findall(r'environ\.get\(\s*"([A-Z0-9_]+)"', text))
            names |= set(re.findall(r'getenv\(\s*"([A-Z0-9_]+)"', text))
    return names


class ApiDocsContractTests(unittest.TestCase):
    def test_api_routes_documented_with_methods(self) -> None:
        from avbook import server

        rows = _api_table_rows()
        self.assertTrue(rows, "未能解析 docs/架构与契约.md 的接口速查总表")
        for path, methods in server.API_ROUTES.items():
            self.assertIn(path, rows, f"接口 {path} 未写入 HTTP 文档速查总表")
            doc_get, doc_post = rows[path]
            self.assertEqual(doc_get, "GET" in methods, f"{path} GET 列与代码不一致")
            self.assertEqual(doc_post, "POST" in methods, f"{path} POST 列与代码不一致")
        extra = sorted(set(rows) - set(server.API_ROUTES))
        self.assertEqual(extra, [], f"文档中存在代码已删除的接口：{extra}")
        # 正文里的接口数量声明必须与代码一致（避免新增接口后数字漂移）
        n_paths = len(server.API_ROUTES)
        n_endpoints = sum(len(m) for m in server.API_ROUTES.values())
        for doc in (HTTP_DOC, ROOT / "README.md"):
            text = doc.read_text(encoding="utf-8")
            self.assertRegex(
                text, rf"{n_paths} 个路径[、\s]*{n_endpoints} 个",
                f"{doc.name} 的接口数量声明与代码不一致（应为 {n_paths} 个路径、{n_endpoints} 个方法端点）")

    def test_page_route_paths_documented(self) -> None:
        from avbook import server

        text = HTTP_DOC.read_text(encoding="utf-8")
        for _method, pattern, _fn in server.PAGE_ROUTES:
            # 取正则中的字面路径前缀（去掉转义与分组），如 /theme\.css -> /theme.css
            literal = pattern.pattern.split("(?P<")[0].replace("\\", "")
            self.assertIn(literal, text, f"页面路由 {literal} 未在 HTTP 文档中出现")


class CliDocsContractTests(unittest.TestCase):
    def test_tool_options_documented(self) -> None:
        docs = _all_docs_text()
        tools_dir = ROOT / "tools"
        missing: list[str] = []
        for tool in sorted(tools_dir.glob("*.py")):
            for opt in sorted(_cli_options(tool)):
                if opt not in docs:
                    missing.append(f"{tool.name}:{opt}")
        self.assertEqual(missing, [], f"以下 CLI 选项未写入 docs/：{missing}")


class EnvDocsContractTests(unittest.TestCase):
    def test_env_vars_documented(self) -> None:
        docs = _all_docs_text()
        missing = sorted(v for v in _env_vars() if v not in docs)
        self.assertEqual(missing, [], f"以下环境变量未写入 docs/：{missing}")


class StaleDocsTests(unittest.TestCase):
    """已删除的模块/字段/旧路径不应再出现在文档中（防止重构后文档残留误导）。"""

    STALE = (
        "main_synced",
        "_note_write",
        "avbook2",
        "avbook/routing.py",
        "db/constants.py",
        "userdb/marks.py",
        "userdb/lists.py",
        "userdb/favorites.py",
        "userdb/settings.py",
        "userdb/tag_overrides.py",
        "userdb/migrations.py",
        "userdb/constants.py",
        "services/settings.py",
        "HTTP接口与页面路由.md",
        "架构与分层设计.md",
        "筛选模型与URL契约.md",
        "数据库与标签体系.md",
        "数据构建与ETL.md",
        "开发测试与贡献指南.md",
        "使用指南与FAQ.md",
        "部署与运维.md",
    )

    def test_docs_have_no_stale_references(self) -> None:
        found: list[str] = []
        for p in sorted(DOCS.glob("*.md")):
            if p.name == "MAP.md":
                continue
            text = p.read_text(encoding="utf-8")
            for token in self.STALE:
                if token in text:
                    found.append(f"{p.name}: {token}")
        self.assertEqual(found, [], f"文档中存在过期引用：{found}")


if __name__ == "__main__":
    unittest.main()
