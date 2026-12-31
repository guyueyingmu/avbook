#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""命令行工具测试：add_ltx_tag 补标与 cache_list_images 辅助函数。"""
from __future__ import annotations

import unittest
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import TempDbCase  # noqa: E402


class ToolsCliTests(TempDbCase):
    fixture = True

    def test_add_ltx_tag_tool(self):
            tools_dir = str(ROOT / "tools")
            if tools_dir not in sys.path:
                sys.path.insert(0, tools_dir)
            import add_ltx_tag

            con = sqlite3.connect(str(self.db_path))
            try:
                con.execute(
                    "INSERT INTO tags (tag_id, type, name, movie_count) VALUES ('t0:LTX破解', 0, 'LTX破解', 1)")
                con.executemany(
                    "INSERT INTO movies (id, number, title, type, release_date) VALUES (?, ?, ?, ?, ?)",
                    [
                        ("new001", "NEW-001", "新磁力", 0, "2026-12-21"),
                        ("old001", "OLD-001", "旧磁力", 0, "2026-12-19"),
                        ("fc2001", "FC2-001", "FC2 影片", 3, "2026-12-22"),
                        ("ltx001", "LTX-001", "已标 LTX", 0, "2026-12-23"),
                    ])
                con.executemany(
                    "INSERT INTO magnets (movie_id, seq, type, name, created_at, source) "
                    "VALUES (?, 1, 'magnet', ?, ?, 'app')",
                    [
                        ("abc123", "ABC-123_LTX.mp4", "2026-12-10"),  # fixture 影片，命中
                        ("new001", "NEW-001_LTX.mp4", "2026-12-20"),  # 命中
                        ("fc2001", "fc2_ltx.mp4", "2026-12-21"),      # type 3，命中（大小写不敏感）
                        ("old001", "OLD-001_LTX.mp4", "2026-01-01"),  # 严格大于边界，排除
                        ("ltx001", "LTX-001_LTX.mp4", "2026-12-20"),  # 已有标签，排除
                    ])
                con.execute("INSERT INTO movie_tags (movie_id, tag_id) VALUES ('ltx001', 't0:LTX破解')")
                con.commit()
            finally:
                con.close()

            self.assertEqual(
                self.repo.ltx_candidate_ids(),
                [("fc2001", 3), ("new001", 0), ("abc123", 0)])
            self.assertEqual(self.repo.ltx_candidate_ids(since="2026-12-20"), [("fc2001", 3)])

            # 默认预览：不写库
            st = add_ltx_tag.add_ltx_tag(self.db_path, quiet=True)
            self.assertEqual((st["candidates"], st["planned"], st["added"]), (3, 3, 0))
            self.assertEqual(st["new_tags"], ["t3:LTX破解"])
            self.assertNotIn("LTX破解", self.repo.get_tags("new001"))
            self.assertFalse(self.user_path.exists())
            self.repo.query_cache.clear()
            # limit=1：只处理第一部（fc2001，type 3）→ 自动补建 t3:LTX破解 词表行
            st1 = add_ltx_tag.add_ltx_tag(self.db_path, apply=True, limit=1, quiet=True)
            self.assertEqual((st1["planned"], st1["added"]), (1, 1))
            self.assertEqual(self.repo.get_tags("fc2001"), ["LTX破解"])
            self.assertEqual(st1["tag_counts"], {"t3:LTX破解": 1})
            # 只写主库，不碰用户库（不产生用户覆盖）
            self.assertFalse(self.user_path.exists())

            # 全量写入剩余 2 部
            st2 = add_ltx_tag.add_ltx_tag(self.db_path, apply=True, quiet=True)
            self.assertEqual((st2["candidates"], st2["planned"], st2["added"]), (2, 2, 2))
            self.assertIn("LTX破解", self.repo.get_tags("new001"))
            self.assertIn("LTX破解", self.repo.get_tags("abc123"))
            self.assertEqual(self.repo.get_tags("old001"), [])
            self.assertEqual(st2["tag_counts"], {"t0:LTX破解": 3})
            con = sqlite3.connect(str(self.db_path))
            try:
                cnt = con.execute(
                    "SELECT movie_count FROM tags WHERE tag_id='t0:LTX破解'").fetchone()[0]
            finally:
                con.close()
            self.assertEqual(cnt, 3)
            self.assertFalse(self.user_path.exists())

            # 幂等：再跑一次无候选可加
            st3 = add_ltx_tag.add_ltx_tag(self.db_path, apply=True, quiet=True)
            self.assertEqual((st3["candidates"], st3["planned"], st3["added"]), (0, 0, 0))
            # 非法 since 报错
            with self.assertRaises(ValueError):
                add_ltx_tag.add_ltx_tag(self.db_path, since="2026-13-40", quiet=True)

    def test_cache_list_images_helpers(self):
            tools_dir = str(ROOT / "tools")
            if tools_dir not in sys.path:
                sys.path.insert(0, tools_dir)
            import cache_list_images as cli

            html = (
                '<a href="/v/aaa111">A</a><a href="/v/bbb222">B</a>'
                '<a href="/v/aaa111">A2</a>'
                '<a rel="next" class="pagination-next" '
                'href="/tags?c7=390&amp;c10=1&amp;page=2">next</a>')
            self.assertEqual(cli.extract_movie_ids(html), ["aaa111", "bbb222"])
            self.assertEqual(
                cli.extract_next_url(html, "http://127.0.0.1:8765/tags?c7=390&page=1"),
                "http://127.0.0.1:8765/tags?c7=390&c10=1&page=2")
            self.assertIsNone(cli.extract_next_url("<html>no next</html>", "http://x/"))

            # 详情页图片 URL 收集：封面 + 预览图 + 演员头像 + 相关影片缩略图
            con = sqlite3.connect(str(self.db_path))
            try:
                con.execute(
                    "INSERT INTO preview_images (movie_id, seq, url) VALUES "
                    "('abc123', 0, 'http://c0.jdbstatic.com/samples/abc123_1.jpg')")
                con.execute(
                    "INSERT INTO actors (actor_id, name, gender, avatar_url) VALUES "
                    "('act001', '演员A', 1, 'https://c0.jdbstatic.com/avatars/act001.jpg')")
                con.execute("INSERT INTO movie_actors (movie_id, actor_id, seq) VALUES ('abc123', 'act001', 0)")
                con.execute(
                    "INSERT INTO movies (id, number, title, type, release_date, thumb_url) VALUES "
                    "('bbb222', 'BBB-222', '相关影片', 0, '2025-02-01', 'https://tp.mllsh.com/rhe951l4q/small_covers/bb/bbb222.jpg')")
                con.execute(
                    "INSERT INTO related_movies (movie_id, kind, seq, rel_id) VALUES ('abc123', 'actor', 0, 'bbb222')")
                con.commit()
            finally:
                con.close()
            info = cli.collect_image_urls(["abc123", "missing999"], self.repo, quiet=True)
            self.assertEqual(info["missing_movies"], ["missing999"])
            urls = info["urls"]
            # 无 cover_url/thumb_url → guess_cover；http 预览图被规范化为 https
            self.assertIn("https://tp.mllsh.com/rhe951l4q/covers/ab/abc123.jpg", urls)
            self.assertIn("https://c0.jdbstatic.com/samples/abc123_1.jpg", urls)
            self.assertIn("https://c0.jdbstatic.com/avatars/act001.jpg", urls)
            self.assertIn("https://tp.mllsh.com/rhe951l4q/small_covers/bb/bbb222.jpg", urls)
            # 关闭相关/头像后只保留封面与预览图
            info2 = cli.collect_image_urls(
                ["abc123"], self.repo, include_related=False, include_avatars=False, quiet=True)
            self.assertEqual(info2["urls"], [
                "https://tp.mllsh.com/rhe951l4q/covers/ab/abc123.jpg",
                "https://c0.jdbstatic.com/samples/abc123_1.jpg",
            ])

            # URL → 查询状态（直接 SQL 模式，不抓 HTML）
            spec = cli.build_list_state("http://127.0.0.1:8765/tags?c7=390&page=1", self.repo)
            self.assertFalse(spec["ltx"])
            self.assertEqual(spec["spec"].mtype, 0)
            self.assertEqual(spec["spec"].c_params.get("c7"), ("390",))
            self.assertEqual(spec["spec"].basic_values(), ["1"])  # 未带 c10 时默认「含磁链」
            self.assertEqual(spec["page"], 1)
            # 显式 c10= 清空基本筛选
            spec_clear = cli.build_list_state("http://127.0.0.1:8765/tags?c7=390&c10=", self.repo)
            self.assertEqual(spec_clear["spec"].basic_values(), [])
            # 搜索页默认按相关度排序
            spec_search = cli.build_list_state("http://127.0.0.1:8765/search?q=abc", self.repo)
            self.assertEqual(spec_search["spec"].q, "abc")
            self.assertEqual(spec_search["spec"].sort, "relevance")
            # 演员页 / 实体页 / /ltx
            spec_actor = cli.build_list_state("http://127.0.0.1:8765/actors/e7rx?t=p", self.repo)
            self.assertEqual(spec_actor["spec"].actor_id, "e7rx")
            self.assertEqual(spec_actor["spec"].t_values, ("p",))
            spec_entity = cli.build_list_state("http://127.0.0.1:8765/makers/Zaq?f=download", self.repo)
            self.assertEqual(spec_entity["spec"].maker_id, "Zaq")
            self.assertTrue(cli.build_list_state("http://127.0.0.1:8765/ltx", self.repo)["ltx"])
            with self.assertRaises(ValueError):
                cli.build_list_state("http://127.0.0.1:8765/lists/1", self.repo)

            # 直接 SQL 收集：fixture 里 c1=23（淫乱真实）命中 abc123
            res = cli.collect_movie_ids_sql(
                "http://127.0.0.1:8765/tags?c1=23&page=1", self.repo, quiet=True)
            self.assertEqual(res["ids"], ["abc123"])
            self.assertEqual(res["source"], "sql")
            res_lim = cli.collect_movie_ids_sql(
                "http://127.0.0.1:8765/tags?c1=23&page=1", self.repo, max_items=1, quiet=True)
            self.assertEqual(res_lim["ids"], ["abc123"])


if __name__ == "__main__":
    unittest.main()
