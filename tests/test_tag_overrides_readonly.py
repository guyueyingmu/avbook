#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 3 测试：标签覆盖只写用户库，主库严格只读，查询侧实时叠加覆盖。

覆盖：HTTP 保存/重置标签、主库文件与 movie_tags 零写入、正向筛选 cN / 排除 ex /
跨维度多标签交集 / 详情有效标签 / 演员标签统计实时反映覆盖、无覆盖用户库延迟创建、
旧格式覆盖 tag_id 规范化。
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import sys
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import HttpFixtureCase  # noqa: E402

_MOVIE_LINK_RE = re.compile(r'<a href="/v/([^"]+)" class="box"')


def _main_fingerprint(path: Path) -> dict:
    st = path.stat()
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT movie_id, tag_id FROM movie_tags ORDER BY movie_id, tag_id").fetchall()
    finally:
        con.close()
    return {
        "size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "rows_sha256": hashlib.sha256(repr(rows).encode("utf-8")).hexdigest(),
        "row_count": len(rows),
    }


class TagOverrideReadonlyTests(HttpFixtureCase):
    init_user_db = True

    def _ids(self, path: str) -> set[str]:
        status, _h, body = self.request(path)
        self.assertEqual(status, 200, f"GET {path} -> {status}")
        return set(_MOVIE_LINK_RE.findall(body or ""))

    def _save(self, mid: str, add=(), remove=()) -> dict:
        status, _h, body = self.request(
            "/api/movie_tags/save", method="POST",
            json_body={"id": mid, "add": list(add), "remove": list(remove)})
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload.get("ok"), payload)
        return payload["data"]

    def _reset(self, mid: str) -> dict:
        status, _h, body = self.request(
            "/api/movie_tags/reset", method="POST", json_body={"id": mid})
        self.assertEqual(status, 200)
        payload = json.loads(body)
        self.assertTrue(payload.get("ok"), payload)
        return payload["data"]

    def _pick_movie(self, must_have: list[str] = (), must_not_have: list[str] = (), mtype: int = 0) -> str:
        con = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            for (mid,) in con.execute("SELECT id FROM movies WHERE type=? ORDER BY id", (mtype,)).fetchall():
                have = {r[0] for r in con.execute("SELECT tag_id FROM movie_tags WHERE movie_id=?", (mid,))}
                if all(t in have for t in must_have) and all(t not in have for t in must_not_have):
                    return mid
        finally:
            con.close()
        self.fail(f"找不到满足条件的影片 must_have={must_have} must_not_have={must_not_have}")

    def test_save_and_reset_never_write_main_db_and_affect_filters(self):
        mid = self._pick_movie(must_not_have=["t0:23", "t0:51"])
        con = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            base_ids = {r[0] for r in con.execute("SELECT tag_id FROM movie_tags WHERE movie_id=?", (mid,))}
        finally:
            con.close()
        base_b = next(t for t in base_ids if t != "t0:23")  # 找一个基座标签做 remove 测试
        param_b, val_b = self.repo.catalog().panel_item_for_tag(0, base_b)
        name_a = self.repo.catalog().tag_id_to_name()["t0:23"]
        name_b = self.repo.catalog().tag_id_to_name()[base_b]

        fp_before = _main_fingerprint(self.db_path)

        # 基线行为（mid 原本没有 t0:23，但拥有基座标签 base_b）
        self.assertNotIn(mid, self._ids("/tags?c1=23"))
        self.assertIn(mid, self._ids(f"/tags?{param_b}={val_b}"))
        self.assertIn(mid, self._ids(f"/tags?ex={quote(name_a)}"))
        self.assertNotIn(mid, self._ids(f"/tags?ex={quote(name_b)}"))

        # 添加 t0:23、移除基座标签 base_b；再添加一个跨维度 c2 标签测多标签交集
        c2_tag = "t0:1"
        c2_param, c2_val = self.repo.catalog().panel_item_for_tag(0, c2_tag)
        self.assertEqual(c2_param, "c2")
        add_second = c2_tag if c2_tag not in base_ids else None

        data = self._save(mid, add=["t0:23"] + ([c2_tag] if add_second else []), remove=[base_b])
        self.assertEqual(data["stored_in"], "user_db")
        self.assertEqual(data["override_count"], (2 if add_second else 1) + 1)
        eff_ids = {t["tag_id"] for t in data["tags"]}
        rem_ids = {t["tag_id"] for t in data["removed"]}
        self.assertIn("t0:23", eff_ids)
        self.assertNotIn(base_b, eff_ids)
        self.assertIn(base_b, rem_ids)
        src = {t["tag_id"]: t["source"] for t in data["tags"]}
        self.assertEqual(src["t0:23"], "user")
        self.assertEqual(src.get(c2_tag, "user") if add_second else "user", "user")
        self.assertEqual(set(self.repo.get_base_tag_rows(mid) and [r["tag_id"] for r in self.repo.get_base_tag_rows(mid)]), base_ids)

        # 正向筛选（含实时叠加）
        self.assertIn(mid, self._ids("/tags?c1=23"))
        # 被移除的基座标签不再命中正向筛选
        self.assertNotIn(mid, self._ids(f"/tags?{param_b}={val_b}"))
        # 排除 ex：用户新增的标签触发排除，用户移除的标签不再触发排除
        self.assertNotIn(mid, self._ids(f"/tags?ex={quote(name_a)}"))
        self.assertIn(mid, self._ids(f"/tags?ex={quote(name_b)}"))
        # 多标签交集：c1=23 & c2=<val>（用户同时新增两个不同维度标签）
        if add_second:
            self.assertIn(mid, self._ids(f"/tags?c1=23&{c2_param}={c2_val}"))
        # count_movies（尾页统计路径）也叠加用户覆盖
        cnt_with = self.repo.count_movies(self.spec({"type": "0", "c1": "23"}))
        self.assertIsInstance(cnt_with, int)

        # 主库指纹完全未变
        self.assertEqual(_main_fingerprint(self.db_path), fp_before)

        # 详情 API 与有效标签读取一致
        st, _h, body = self.request(f"/api/movie_tags?id={mid}")
        self.assertEqual(st, 200)
        api_data = json.loads(body)["data"]
        self.assertEqual({t["tag_id"] for t in api_data["tags"]}, eff_ids)
        self.assertIn(name_a, self.repo.get_tags(mid))
        self.assertNotIn(name_b, self.repo.get_tags(mid))
        # 基座读取接口不受覆盖影响
        self.assertEqual({r["tag_id"] for r in self.repo.get_base_tag_rows(mid)}, base_ids)

        # 重置后立即恢复基座
        rdata = self._reset(mid)
        self.assertEqual(rdata["override_count"], 0)
        self.assertEqual({t["tag_id"] for t in rdata["tags"]}, base_ids)
        self.assertEqual(rdata["removed"], [])
        self.assertNotIn(mid, self._ids("/tags?c1=23"))
        self.assertIn(mid, self._ids(f"/tags?{param_b}={val_b}"))
        self.assertIn(mid, self._ids(f"/tags?ex={quote(name_a)}"))
        self.assertEqual(self.users.get_movie_tag_overrides(mid)["items"], [])
        self.assertEqual(_main_fingerprint(self.db_path), fp_before)

    def test_user_db_created_after_warmup_is_reflected_on_existing_repo(self):
        # 关闭已有用户库并删除文件，模拟全新部署首次保存标签的场景
        self.users.close()
        self.user_path.unlink(missing_ok=True)
        self.repo.query_cache.clear()
        self.assertFalse(self.user_path.exists())

        mid = self._pick_movie(must_not_have=["t0:23"])
        self.assertNotIn(mid, self._ids("/tags?c1=23"))  # 先建连（此时无用户库文件）
        self._save(mid, add=["t0:23"])
        self.assertTrue(self.user_path.exists())
        self.assertIn(mid, self._ids("/tags?c1=23"))  # 已存在的线程连接须感知新 ATTACH

    def test_actor_tag_stats_reflect_overrides_including_emptied_base(self):
        con = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            mid = con.execute(
                "SELECT ma.movie_id FROM movie_actors ma JOIN movies m ON m.id=ma.movie_id "
                "WHERE ma.actor_id='act01' AND m.type=0 ORDER BY ma.movie_id LIMIT 1").fetchone()[0]
            base_tags = [r[0] for r in con.execute("SELECT tag_id FROM movie_tags WHERE movie_id=?", (mid,))]
        finally:
            con.close()

        before_concepts = self.repo.actor_label_counts("act01", 0)
        before_tags = self.repo.actor_tag_counts("act01")
        self.assertIsInstance(before_concepts, dict)
        self.assertIsInstance(before_tags, dict)

        # 清空基座标签再添加一个标签，演员标签统计应与逐片有效标签完全一致
        extra_tag = "t0:51" if "t0:51" not in base_tags else "t0:23"
        extra_name = self.repo.catalog().tag_id_to_name()[extra_tag]
        self._save(mid, add=[extra_tag], remove=base_tags)
        eff_mid = set(self.repo.get_tags(mid))
        self.assertEqual(eff_mid, {extra_name})

        con = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            actor_mids = [r[0] for r in con.execute(
                "SELECT DISTINCT ma.movie_id FROM movie_actors ma JOIN movies m ON m.id=ma.movie_id "
                "WHERE ma.actor_id='act01'", ())]
        finally:
            con.close()
        expected_counts: dict = {}
        for m in actor_mids:
            for nm in set(self.repo.get_tags(m)):
                expected_counts[nm] = expected_counts.get(nm, 0) + 1
        self.assertEqual(self.repo.actor_tag_counts("act01"), expected_counts)

        # 重置后恢复
        self._reset(mid)
        self.assertEqual(self.repo.actor_tag_counts("act01"), before_tags)
        self.assertEqual(self.repo.actor_label_counts("act01", 0), before_concepts)

    def test_legacy_override_tag_id_normalized_in_user_db_only(self):
        mid = self._pick_movie(must_not_have=["t0:23"])
        fp_before = _main_fingerprint(self.db_path)
        # 直接写入旧格式 tag_id（面板原始数字值 + 标签名）
        ucon = sqlite3.connect(str(self.user_path))
        try:
            ucon.execute(
                "INSERT OR REPLACE INTO movie_tag_overrides "
                "(movie_id, tag_id, tag_name, action, created_at, updated_at) "
                "VALUES (?, '23', ?, 'add', 0, 0)", (mid, "淫亂真實"))
            ucon.commit()
        finally:
            ucon.close()

        changed = self.app.normalize_user_overrides()
        self.assertEqual(changed, 1)
        # 幂等
        self.assertEqual(self.app.normalize_user_overrides(), 0)
        ov = self.users.get_movie_tag_overrides(mid)
        self.assertEqual(ov["add"], ["t0:23"])
        self.assertIn(mid, self._ids("/tags?c1=23"))
        self.assertEqual(_main_fingerprint(self.db_path), fp_before)

    def test_pragma_query_only_blocks_main_writes(self):
        with self.repo.session() as con:
            with self.assertRaises(sqlite3.OperationalError):
                con.execute("DELETE FROM movie_tags")


if __name__ == "__main__":
    import unittest
    unittest.main()
