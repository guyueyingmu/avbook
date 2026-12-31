#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""有效标签单一真相源验证（阶段 7）：SQL ↔ Python 集合对拍、去 ATTACH、统计一致性。"""
from __future__ import annotations

import random
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from avbook import tags_overlay  # noqa: E402
from support import HttpFixtureCase  # noqa: E402


class EffectiveTagConsistencyTests(HttpFixtureCase):
    init_user_db = True

    def _base_map(self) -> dict[str, set[str]]:
        con = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            out: dict[str, set[str]] = {}
            for mid, tid in con.execute("SELECT movie_id, tag_id FROM movie_tags"):
                out.setdefault(mid, set()).add(tid)
            return out
        finally:
            con.close()

    def _eff_set(self, mid: str, base_map: dict, ov_map: dict) -> set[str]:
        base = set(base_map.get(mid, ()))
        adds, rms = ov_map.get(mid, (set(), set()))
        return (base - rms) | adds

    def test_no_attach_and_sql_python_equivalence(self):
        base_map = self._base_map()
        # 选一批真实存在的 tag_id 做覆盖样本
        all_tids_by_type: dict[int, list[str]] = {t: [] for t in range(5)}
        for tid in sorted({t for s in base_map.values() for t in s} | {"t0:23", "t0:51", "t0:390"}):
            ttype = int(tid[1:tid.index(":")])
            all_tids_by_type.setdefault(ttype, []).append(tid)
        # 查询影片 type
        con_t = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            movie_type = {r[0]: int(r[1]) for r in con_t.execute("SELECT id, type FROM movies")}
        finally:
            con_t.close()

        rng = random.Random(20261226)
        ov_map: dict[str, tuple[set, set]] = {}
        con_u = sqlite3.connect(str(self.user_path))
        try:
            for mid in sorted(base_map):
                mtype = movie_type[mid]
                pool = all_tids_by_type.get(mtype, [])
                adds: set[str] = set()
                rms: set[str] = set()
                # 随机制造本类别标签覆盖（含 add 已有标签、remove 基座没有标签等幂等项）
                for t in rng.sample(pool, k=min(len(pool), 10)):
                    r = rng.random()
                    if r < 0.15:
                        adds.add(t)
                    elif r < 0.35:
                        rms.add(t)
                # 同一标签不能同时 add/remove（用户库 PK 约束）
                rms -= adds
                if not adds and not rms:
                    continue
                ov_map[mid] = (adds, rms)
                for t in sorted(adds):
                    con_u.execute(
                        "INSERT OR REPLACE INTO movie_tag_overrides "
                        "(movie_id, tag_id, tag_name, action, created_at, updated_at) "
                        "VALUES (?,?,?,'add',0,0)",
                        (mid, t, self.repo.catalog().tag_id_to_name().get(t, "")))
                for t in sorted(rms):
                    con_u.execute(
                        "INSERT OR REPLACE INTO movie_tag_overrides "
                        "(movie_id, tag_id, tag_name, action, created_at, updated_at) "
                        "VALUES (?,?,?,'remove',0,0)",
                        (mid, t, self.repo.catalog().tag_id_to_name().get(t, "")))
            con_u.commit()
        finally:
            con_u.close()

        # 主连接不 ATTACH 任何其他数据库
        with self.repo.session() as con:
            dbs = [r[1] for r in con.execute("PRAGMA database_list").fetchall()]
        self.assertEqual(dbs, ["main"], "主库连接不应 ATTACH 用户库或其他库")

        # 1) 详情页有效标签与集合公式逐片一致
        for mid in sorted(base_map):
            expected_names = {self.repo.catalog().tag_id_to_name()[t] for t in self._eff_set(mid, base_map, ov_map)
                              if t in self.repo.catalog().tag_id_to_name()}
            self.assertEqual(set(self.repo.get_tags(mid)), expected_names, f"详情标签不一致: {mid}")

        # 2) 构造查询用例：单组多值（组内 OR）+ 跨维度（组间 AND）+ 排除 ex
        sample_t0 = sorted(t for t in all_tids_by_type.get(0, []) if t in self.repo.catalog().tag_id_to_name())
        val_of = {}
        for t in sample_t0:
            hit = self.repo.catalog().panel_item_for_tag(0, t)
            if hit:
                val_of[t] = hit

        # 用所有面板维度构造参数键
        dim_vals: list[tuple[str, str]] = []
        for t in sample_t0:
            hit = self.repo.catalog().panel_item_for_tag(0, t)
            if hit:
                dim_vals.append(hit)
        self.assertGreater(len(dim_vals), 10)

        test_specs = []
        # 组内 OR：同 param 下两个不同标签值
        by_param: dict[str, list[str]] = {}
        for p, v in dim_vals:
            by_param.setdefault(p, []).append(v)
        multi_param = next(p for p, vs in by_param.items() if len(vs) >= 2)
        pair_vals = by_param[multi_param][:2]
        # 注意：同 param 逗号多值在原设计中表示多个标签同时包含（组间 AND）
        tids_of_pair = {self.repo.catalog().resolve_panel_value(0, multi_param, v) for v in pair_vals}
        tids_of_pair.discard(None)
        tids_of_pair = set(tids_of_pair)
        test_specs.append(({"type": "0", multi_param: ",".join(pair_vals)},
                           [[t] for t in sorted(tids_of_pair)], set()))

        # 组间 AND：multi_param 两值 + 另一个 param 的单值
        other_param = next(p for p in sorted(by_param) if p != multi_param)
        other_v = by_param[other_param][0]
        other_tid = self.repo.catalog().resolve_panel_value(0, other_param, other_v)
        test_specs.append((
            {"type": "0", multi_param: ",".join(pair_vals), other_param: other_v},
            [[t] for t in sorted(tids_of_pair)] + [[other_tid]], set()))

        # 排除 ex：排除标签名使用 tag_id_to_name 的规范名
        ex_tids = sample_t0[:3]
        ex_names = ",".join(self.repo.catalog().tag_id_to_name()[t] for t in ex_tids)
        test_specs.append(({"type": "0", "ex": ex_names}, [], set(ex_tids)))

        # 复合：包含（组间 AND） + 排除
        one_tid = self.repo.catalog().resolve_panel_value(0, multi_param, pair_vals[0])
        test_specs.append((
            {"type": "0", multi_param: pair_vals[0], "ex": self.repo.catalog().tag_id_to_name()[sample_t0[-1]]},
            [[one_tid]], {sample_t0[-1]}))

        con_ro = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            for idx, (qargs, inc_spec, ex_set) in enumerate(test_specs):
                py_expected: set[str] = set()
                for mid in base_map:
                    if movie_type.get(mid) != 0:  # 查询参数含 type=0，仅统计该类别影片
                        continue
                    eff = self._eff_set(mid, base_map, ov_map)
                    eff_ok = True
                    groups = inc_spec
                    if not all(eff & set(g) for g in groups):
                        eff_ok = False
                    if eff & ex_set:
                        eff_ok = False
                    if eff_ok:
                        py_expected.add(mid)

                sql_ids: set[str] = set()
                for page in range(1, 20):
                    res = self.repo.query_movies(self.spec(qargs, kind=''), page=page, per_page=10)
                    sql_ids.update(m["id"] for m in res["items"])
                    if not res["has_next"]:
                        break
                self.assertEqual(sql_ids, py_expected,
                                 f"case#{idx} 列表 SQL 与 Python 集合不一致 (漏={len(py_expected - sql_ids)}, 多={len(sql_ids - py_expected)})")

                cnt = self.repo.count_movies(self.spec(qargs, kind=''))
                self.assertEqual(cnt, len(py_expected), f"case#{idx} count_movies 不一致")

                # 强制走 INTERSECT 子查询路径对拍
                from avbook.db.filters import _tag_intersect_subquery, build_where
                with self.repo.session() as con:
                    ov_snap = self.repo.overrides()
                    meta = build_where(con, self.spec(qargs, kind=''), ov=ov_snap,
                                       catalog=self.repo.catalog()).meta
                if meta["tag_groups"] and all(meta["tag_groups"]):
                    sub, sub_params = _tag_intersect_subquery(meta["tag_groups"], ov_snap)
                    iset = {r[0] for r in con_ro.execute(
                        f"SELECT id FROM movies WHERE id IN ({sub})", sub_params).fetchall()}
                    inc_only_expected = {
                        mid for mid in base_map
                        if all(self._eff_set(mid, base_map, ov_map) & set(g) for g in meta["tag_groups"])
                    }
                    self.assertEqual(iset, inc_only_expected, f"case#{idx} INTERSECT 子查询路径不一致")
        finally:
            con_ro.close()

        # 3) 直接对拍「组内 OR」条件（概念展开 / 多 tag_id 同组语义）
        ov_snap = self.repo.overrides()
        or_tids = sorted(tids_of_pair)[:2]
        if len(or_tids) == 2:
            cond_sql, cond_params = tags_overlay.tag_include_sql(or_tids, ov_snap)
            with self.repo.session() as con:
                sql_or_mids = {r[0] for r in con.execute(
                    f"SELECT id FROM movies m WHERE {cond_sql}", cond_params).fetchall()}
            py_or_mids = {mid for mid in base_map
                          if self._eff_set(mid, base_map, ov_map) & set(or_tids)}
            self.assertEqual(sql_or_mids, py_or_mids, "组内 OR 的 SQL 与 Python 集合不一致")

    def test_ltx_and_actor_result_counts_reflect_user_add(self):
        # LTX 排除必须考虑用户手动 add 的 LTX 标签
        con = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            row = con.execute(
                "SELECT m.id FROM movies m WHERE m.type=0 AND EXISTS ("
                "  SELECT 1 FROM magnets g WHERE g.movie_id=m.id AND g.name LIKE '%LTX%') "
                "LIMIT 1").fetchone()
            # 若无天然 LTX 候选，手动给一部无 LTX 标签的影片插入一条未来日期 LTX 磁链到内存验证逻辑等价即可
            all_ltx_candidates = {r[0] for r in con.execute(
                "SELECT m.id FROM movies m WHERE EXISTS ("
                "  SELECT 1 FROM magnets g WHERE g.movie_id=m.id "
                "  AND g.created_at > ? AND g.name LIKE '%LTX%')", ("2026-01-01",)).fetchall()}
        finally:
            con.close()

        # 直接验证 _ltx_exclude_sql 对覆盖叠加正确：选一个不含 LTX 标签的影片加上 LTX 标签后不再命中
        base_map = self._base_map()
        non_ltx_mid = next(mid for mid, s in sorted(base_map.items())
                           if "t0:390" not in s and all(not t.startswith("t1:") for t in s))
        from avbook.db.listing import _ltx_exclude_sql
        with self.repo.session() as con:
            ov_sql, ov_params = _ltx_exclude_sql(self.repo.catalog(), self.repo.overrides())
            before_hit = con.execute(f"SELECT count(*) FROM movies m WHERE m.id=? {ov_sql}", [non_ltx_mid] + ov_params).fetchone()[0]
        self.assertEqual(before_hit, 1)
        self.users.apply_movie_tag_overrides(non_ltx_mid, add_ids=["t0:390"], remove_ids=[], base_ids=base_map[non_ltx_mid])
        with self.repo.session() as con:
            ov_sql, ov_params = _ltx_exclude_sql(self.repo.catalog(), self.repo.overrides())
            after_hit = con.execute(f"SELECT count(*) FROM movies m WHERE m.id=? {ov_sql}", [non_ltx_mid] + ov_params).fetchone()[0]
        self.assertEqual(after_hit, 0, "用户手动加上 LTX 标签后应被 LTX 候选排除")

        # 演员 actor_result_tag_counts 必须精确计入用户 add 的标签概念
        import avbook.taxonomy as taxonomy
        actor_id = "act01"
        # 自动选择一个结果集影片数 ≥2 的基础筛选 flag（p/d/c）圈定确定的结果集
        flag_sql = {"p": "m.can_play=1", "d": "m.magnets_count>0", "c": "m.has_cnsub=1"}
        chosen_flag, res_mids = None, []
        for fk, cond in flag_sql.items():
            with self.repo.session() as con:
                mids = [str(r[0]) for r in con.execute(
                    f"SELECT DISTINCT m.id FROM movies m JOIN movie_actors ma ON ma.movie_id=m.id "
                    f"WHERE ma.actor_id=? AND m.type=0 AND {cond} ORDER BY m.id", (actor_id,)).fetchall()]
            if len(mids) >= 2:
                chosen_flag, res_mids = fk, mids
                break
        self.assertIsNotNone(chosen_flag, "未找到样本数充足的基础筛选 flag")

        target_tid = next(t for t in sorted(self.repo.catalog().tag_id_to_name())
                          if t.startswith("t0:") and t != "t0:390")
        target_cid = taxonomy.concept_of(0, self.repo.catalog().tag_id_to_name()[target_tid])

        # 清空该演员所有影片的覆盖，给结果集中一半影片 add 目标标签
        for m in res_mids:
            self.users.reset_movie_tag_overrides(m)
        half = set(res_mids[:len(res_mids) // 2])
        for m in half:
            self.users.apply_movie_tag_overrides(m, add_ids=[target_tid], remove_ids=[],
                                            base_ids=base_map.get(m, set()))

        after_rc = self.repo.actor_result_tag_counts(actor_id, [chosen_flag], 0)
        expected_c: dict = {}
        for m in res_mids:
            adds = {target_tid} if m in half else set()
            eff = set(base_map.get(m, set())) | adds
            cids = {taxonomy.concept_of(int(t[1:t.index(":")]), self.repo.catalog().tag_id_to_name()[t])
                    for t in eff if t in self.repo.catalog().tag_id_to_name()}
            for cid in cids:
                expected_c[cid] = expected_c.get(cid, 0) + 1
        self.assertEqual(after_rc, expected_c)
        self.assertEqual(after_rc.get(target_cid, 0), len(half))
        _ = all_ltx_candidates, row


def catalog_type(_db, tid: str) -> int:
    return int(tid[1:tid.index(":")])
