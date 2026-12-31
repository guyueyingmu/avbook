#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/check.py —— 一键质量门禁（本地与 CI 共用）。

依次执行：
  1. ruff check avbook tools tests
  2. mypy avbook
  3. compileall（全包语法检查）
  4. node --check 各前端 JS + node --test tests/js
  5. unittest discover -s tests（含文档契约测试）
  6. tools/check_taxonomy.py（taxonomy 静态校验；无主库时跳过库内检查）
  7. tools/repo_map.py --check（docs/MAP.md 是否与代码同步）

用法：
  .venv\\Scripts\\python.exe tools\\check.py
  .venv\\Scripts\\python.exe tools\\check.py --skip-tests   # 只跑快速静态检查
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def _run(name: str, cmd: list[str], *, optional: bool = False) -> tuple[str, str, float]:
    t0 = time.monotonic()
    proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    dt = time.monotonic() - t0
    if proc.returncode == 0:
        return name, "PASS", dt
    if optional:
        return name, "SKIP", dt
    detail = (proc.stdout + proc.stderr).strip().splitlines()
    tail = "\n".join("    " + line for line in detail[-25:])
    print(f"[FAIL] {name}\n{tail}\n")
    return name, "FAIL", dt


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="AvBook 一键质量门禁")
    ap.add_argument("--skip-tests", action="store_true", help="跳过 unittest 全量测试")
    args = ap.parse_args(argv)

    js_files = [f"avbook/static/{n}" for n in
                ("core.js", "list.js", "lists.js", "detail.js", "settings.js", "tag_queue.js", "comments.js")]
    steps: list[tuple[str, list[str], bool]] = [
        ("ruff", [PY, "-m", "ruff", "check", "avbook", "tools", "tests"], False),
        ("mypy", [PY, "-m", "mypy", "avbook"], False),
        ("compileall", [PY, "-m", "compileall", "-q", "avbook", "tools", "tests"], False),
    ]
    node = shutil.which("node")
    if node:
        for js in js_files:
            steps.append((f"node --check {Path(js).name}", [node, "--check", js], False))
        js_tests = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests" / "js").glob("*.cjs"))
        if js_tests:
            steps.append(("node --test", [node, "--test"] + js_tests, False))
    else:
        print("[SKIP] 未找到 node，跳过前端 JS 语法与单测检查")
    if not args.skip_tests:
        steps.append(("unittest", [PY, "-m", "unittest", "discover", "-s", "tests"], False))
    steps += [
        ("check_taxonomy", [PY, "tools/check_taxonomy.py"], False),
        ("repo_map --check", [PY, "tools/repo_map.py", "--check"], False),
    ]

    results: list[tuple[str, str, float]] = []
    for name, cmd, optional in steps:
        results.append(_run(name, cmd, optional=optional))

    print("\n===== 质量门禁结果 =====")
    failed = 0
    for name, status, dt in results:
        if status == "FAIL":
            failed += 1
        print(f"  {status:<4} {name:<20} {dt:5.1f}s")
    print("========================")
    if failed:
        print(f"FAIL：{failed} 项未通过")
        return 1
    print("PASS：全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
