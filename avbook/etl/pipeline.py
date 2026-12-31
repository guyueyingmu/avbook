"""
ETL 统一入口：全量 / from_parsed / 增量构建编排与 LTX 后处理钩子。
"""
from __future__ import annotations

import sys
import time
from pathlib import Path
from .incremental import incremental_build
from .materialize import materialize_from_parsed
from .parse import parse_source
from .util import _copy_raw, _parsed_paths


def _post_build_apply_ltx(dst: Path, result: dict, quiet: bool = False) -> None:
    """重建完成后自动执行：给 /ltx 条件命中的影片直接在主库补上「LTX破解」标签。

    因为 add_ltx_tag 直接写主库 movie_tags（不走用户库覆盖），重建后需重跑一次才能保留。
    失败只告警，不影响已完成的构建结果。
    """
    t0 = time.time()
    try:
        from .ltx import apply_ltx_tag
        st = apply_ltx_tag(dst, apply=True, quiet=True)
        result["ltx_tag"] = st
        if not quiet:
            print(f"  {'ltx tag':16s} 候选 {st['candidates']:9d} 部，新增 {st['added']} 部"
                  f"（已含 {st['already']}）  {time.time() - t0:6.1f}s")
    except Exception as exc:  # noqa: BLE001
        print(f"[warn] 重建后自动添加「LTX破解」标签失败：{exc}", file=sys.stderr)

def build_site_db(src: Path, dst: Path, *, quiet: bool = False,
                  keep_raw: "Path | None" = None,
                  user_db: "Path | str | None" = None,
                  vacuum: bool = False,
                  parsed_db: "Path | None" = None,
                  from_parsed: bool = False,
                  parse_only: bool = False,
                  incremental: bool = False,
                  ltx_tag: bool = True) -> dict:
    """构建展示库（schema v3），两阶段 + 增量：

    - 默认（全量）：解析阶段（src → javdb_parsed.db + .tags 旁路库）→ 物化阶段（→ dst）；
    - from_parsed：跳过解析，直接用已有 parsed 产物重跑物化（改 taxonomy 后快速生效）；
    - parse_only：只跑解析阶段更新 parsed 产物，不动 dst；
    - incremental：基于现有 dst 只重解析变化影片（要求 taxonomy 未变化）。

    user_db：用户状态库路径（仅用于构建时校验覆盖可解析性，不写入 movie_tags；运行期由查询层叠加）。
      - None（默认）：优先环境变量 JAVDB_SITE_USER_DB，否则 dst 同目录的 javdb_user.db；
      - 路径：显式指定；
      - 空字符串 ""：构建时跳过用户库覆盖可解析性校验（运行期仍由查询层叠加）。
    ltx_tag：重建完成后自动执行 avbook.etl.ltx.apply_ltx_tag 的 --apply 逻辑（直接写主库
      movie_tags，把 /ltx 条件命中的影片补上「LTX破解」标签）；--no-ltx-tag 可关闭。
    """
    src = Path(src).expanduser().resolve()
    dst = Path(dst).expanduser().resolve()
    parsed, _tag_db = _parsed_paths(dst, parsed_db)
    if incremental:
        out = incremental_build(src, dst, user_db=user_db, vacuum=vacuum, quiet=quiet)
        if ltx_tag and not out.get("unchanged"):
            _post_build_apply_ltx(dst, out, quiet=quiet)
        return out
    if from_parsed:
        out = materialize_from_parsed(parsed, dst, user_db=user_db,
                                      vacuum=vacuum, quiet=quiet, mode="from_parsed")
        if ltx_tag:
            _post_build_apply_ltx(dst, out, quiet=quiet)
        return out
    if not src.exists():
        raise SystemExit(f"找不到源数据库：{src}")
    r = parse_source(src, parsed, quiet=quiet)
    if parse_only:
        if keep_raw:
            _copy_raw(src, Path(keep_raw), quiet=quiet)
        return r
    out = materialize_from_parsed(parsed, dst, user_db=user_db,
                                  vacuum=vacuum, quiet=quiet, mode="full")
    if keep_raw:
        _copy_raw(src, Path(keep_raw), quiet=quiet)
    if ltx_tag:
        _post_build_apply_ltx(dst, out, quiet=quiet)
    return out
