#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 10 专项验收：FilterSpec/URL 往返、领域异常 HTTP 映射、多 Set-Cookie 下发。"""
from __future__ import annotations

import json
import sqlite3
import sys
import urllib.parse
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import HttpFixtureCase  # noqa: E402

from avbook import filter_url  # noqa: E402


class FilterUrlAndDomainErrorTests(HttpFixtureCase):
    init_user_db = True

    def test_ex_tag_name_with_comma_roundtrip(self):
        # 在临时主库中插入一个名称含英文逗号的标签
        tid = "t0:comma01"
        tag_name = "人妻,少妇"
        con = sqlite3.connect(str(self.db_path))
        try:
            con.execute("INSERT INTO tags (tag_id, type, name, movie_count) VALUES (?, 0, ?, 0)",
                        (tid, tag_name))
            con.commit()
        finally:
            con.close()
        # 让词表缓存刷新（测试夹具通过指纹戳感知库变更；确保主库 mtime/size 触发重载）
        import os
        os.utime(str(self.db_path), None)
        self.repo._catalog_obj = None

        from avbook.filtering import FilterSpec
        spec = FilterSpec(mtype=0, base="/tags", ex_tag_ids=(tid,))
        self.assertEqual(spec.ex_tag_ids, (tid,))
        url = filter_url.build_url(spec, tag_names=self.repo.catalog().tag_id_to_name())
        qs = urllib.parse.urlsplit(url).query
        self.assertIn("ex=", qs)
        ex_raw = [seg for seg in qs.split("&") if seg.startswith("ex=")][0]
        # 规范 URL 输出 tag_id 而非名称：即使名称含英文逗号，ex 中也只出现 tag_id 本身
        self.assertEqual(ex_raw, f"ex={tid}", ex_raw)
        self.assertNotIn("%2C", ex_raw.upper())

        # 用未解码 query string 做路由解析：URL 往返后仍是同一个 tag_id，而不是拆成两个标签
        parsed = urllib.parse.urlsplit(url)
        args = {k: v[-1] for k, v in urllib.parse.parse_qs(
            parsed.query, keep_blank_values=True).items()}
        rt = filter_url.resolve_list_request(
            parsed.path, args, tag_resolver=self.repo.catalog(),
            actor_primary_type_fn=self.repo.actor_primary_type,
            apply_cookie_defaults=False, raw_query=parsed.query)
        self.assertTrue(rt.matched)
        self.assertEqual(rt.spec.ex_tag_ids, (tid,))
        # 显示名也能从 tag_id_to_name 正确映射回来
        self.assertEqual(rt.spec.ex_names(self.repo.catalog().tag_id_to_name()), (tag_name,))

        # 多排除项：含逗号标签 + 普通中文标签混合
        mixed_url = "/tags?ex=" + urllib.parse.quote_plus("人妻,少妇") + ",巨乳"
        parsed2 = urllib.parse.urlsplit(mixed_url)
        args2 = {k: v[-1] for k, v in urllib.parse.parse_qs(
            parsed2.query, keep_blank_values=True).items()}
        rt2 = filter_url.resolve_list_request(
            parsed2.path, args2, tag_resolver=self.repo.catalog(),
            actor_primary_type_fn=self.repo.actor_primary_type,
            apply_cookie_defaults=False, raw_query=parsed2.query)
        names = rt2.spec.ex_names(self.repo.catalog().tag_id_to_name())
        self.assertIn(tag_name, names)
        self.assertIn("巨乳", names)
        self.assertEqual(len(rt2.spec.ex_tag_ids), 2)

        # 旧版名称含逗号标签生成的 URL（%2C 编码）依然可解析为同一个 tag_id
        legacy_url = "/tags?ex=" + urllib.parse.quote_plus(tag_name)
        lp = urllib.parse.urlsplit(legacy_url)
        largs = {k: v[-1] for k, v in urllib.parse.parse_qs(
            lp.query, keep_blank_values=True).items()}
        rt_legacy = filter_url.resolve_list_request(
            lp.path, largs, tag_resolver=self.repo.catalog(),
            actor_primary_type_fn=self.repo.actor_primary_type,
            apply_cookie_defaults=False, raw_query=lp.query)
        self.assertEqual(rt_legacy.spec.ex_tag_ids, (tid,))

    def test_ex_tag_id_url_and_legacy_name_equivalence(self):
        import html
        import re
        from avbook.services import presenter
        from avbook.views.links import list_url

        repo = self.repo
        name = "巨乳"
        tid = repo.catalog().resolve_tag_id(0, name)
        self.assertTrue(tid and tid.startswith("t0:"), tid)

        # 解析端双格式等价：ex=t0:xx 与 ex=中文名 得到完全相同的 FilterSpec 与查询键
        r_id = filter_url.parse_query(
            "/tags", {"ex": tid}, tag_resolver=repo.catalog(),
            actor_primary_type_fn=repo.actor_primary_type, apply_cookie_defaults=False)
        r_name = filter_url.parse_query(
            "/tags", {"ex": name}, tag_resolver=repo.catalog(),
            actor_primary_type_fn=repo.actor_primary_type, apply_cookie_defaults=False)
        self.assertEqual(r_id.spec.ex_tag_ids, (tid,))
        self.assertEqual(r_name.spec.ex_tag_ids, (tid,))
        self.assertEqual(r_id.spec.query_key(), r_name.spec.query_key())

        # 页面生成的链接使用规范 tag_id（保留冒号字面量），不输出中文名的 percent-encoding
        url = list_url(r_name.spec, ctx=presenter.build_view_context(self.app))
        self.assertIn(f"ex={tid}", url)
        self.assertNotIn(urllib.parse.quote_plus(name), url)
        # 混合多个排除项时以字面逗号分隔 tag_id
        url_multi = filter_url.build_url(replace(r_id.spec, ex_tag_ids=(tid, "t0:28")))
        self.assertIn(f"ex={tid},t0:28", url_multi)

        # HTTP 层：旧中文名 URL 与 id URL 均返回 200（旧链接不重定向），结果集与中文排除胶囊一致
        old_path = "/tags?c10=&ex=" + urllib.parse.quote_plus(name)
        new_path = f"/tags?c10=&ex={tid}"
        st_old, h_old, body_old = self.request(old_path, follow=False)
        st_new, h_new, body_new = self.request(new_path, follow=False)
        self.assertEqual(st_old, 200)
        self.assertEqual(st_new, 200)
        self.assertIsNone(h_old.get("Location"))
        self.assertIsNone(h_new.get("Location"))
        ids_re = re.compile(r'<a href="/v/([^"]+)" class="box"')
        ids_old = ids_re.findall(body_old)
        self.assertEqual(ids_re.findall(body_new), ids_old)
        # 排除胶囊仍显示中文名，且页面上生成的规范链接使用 tag_id
        self.assertIn(name, html.unescape(body_new))
        self.assertIn(f"ex={tid}", html.unescape(body_new))

    def test_replace_and_build_url_preserve_base(self):
        repo = self.repo
        # 演员页：修改排序后仍保留 /actors/<id> 与 type 参数，不跳回 /tags
        r_act = filter_url.parse_query(
            "/actors/act01", {"type": "1"}, tag_resolver=repo.catalog(),
            actor_primary_type_fn=repo.actor_primary_type, apply_cookie_defaults=False)
        s2 = replace(r_act.spec, sort="score")
        u_act = filter_url.build_url(s2)
        self.assertTrue(u_act.startswith("/actors/act01?"), u_act)
        self.assertIn("type=1", u_act)
        self.assertIn("sort_type=1", u_act)  # score 映射 sort_type=1

        # 搜索页：replace 修改筛选 tab 后仍保留 /search 与 q
        r_sch = filter_url.parse_query(
            "/search", {"q": "测试", "scope": "video"}, tag_resolver=repo.catalog(),
            actor_primary_type_fn=repo.actor_primary_type, apply_cookie_defaults=False)
        u_sch = filter_url.build_url(replace(r_sch.spec, f="download", scope="video"))
        self.assertTrue(u_sch.startswith("/search?"), u_sch)
        self.assertIn("q=", u_sch)
        self.assertIn("f=download", u_sch)

        # 实体页：保留实体 base
        r_ent = filter_url.parse_query(
            "/makers/ma01", {"f": "download"}, tag_resolver=repo.catalog(),
            actor_primary_type_fn=repo.actor_primary_type, apply_cookie_defaults=False)
        self.assertTrue(filter_url.build_url(replace(r_ent.spec, sort="score")).startswith("/makers/ma01?"))

    def test_internal_keyerror_returns_500_not_404(self):
        from avbook import server

        def boom(app, body, args):
            raise KeyError("内部笔误不该当成 404")

        old = server.API_ROUTES["/api/mark"]["GET"]
        server.API_ROUTES["/api/mark"]["GET"] = boom
        try:
            st, _h, body = self.request("/api/mark?id=m00000", method="GET")
            self.assertEqual(st, 500, body)
            # GET 接口内部异常也必须是 JSON 500（与 POST 一致），不能落成 HTML 错误页
            self.assertFalse(json.loads(body)["ok"])
            self.assertEqual(json.loads(body)["error"], "服务器内部错误")
            # POST 接口的 KeyError 也返回 JSON 500
            st2, _h2, body2 = self.request(
                "/api/movie_tags/save", method="POST", json_body={"id": "m00000"})
            self.assertEqual(st2, 200)  # 不存在标签参数时正常返回结构，未触发 KeyError

            old_post = server.API_ROUTES["/api/movie_tags/save"]["POST"]
            server.API_ROUTES["/api/movie_tags/save"]["POST"] = boom
            try:
                st3, _h3, body3 = self.request(
                    "/api/movie_tags/save", method="POST", json_body={"id": "m00000"})
                self.assertEqual(st3, 500, body3)
                self.assertFalse(json.loads(body3)["ok"])
            finally:
                server.API_ROUTES["/api/movie_tags/save"]["POST"] = old_post
        finally:
            server.API_ROUTES["/api/mark"]["GET"] = old

    def _raw_post(self, path, body_bytes, headers):
        import urllib.error
        import urllib.request
        req = urllib.request.Request(self.base + path, data=body_bytes, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    def test_csrf_guard_rejects_cross_site_and_non_json_post(self):
        payload = json.dumps({"name": "跨站清单"}).encode("utf-8")
        # 跨站简单请求：text/plain 伪装 JSON → 415
        st, body = self._raw_post("/api/lists/create", payload, {"Content-Type": "text/plain"})
        self.assertEqual(st, 415, body)
        self.assertFalse(json.loads(body)["ok"])
        # 表单请求 → 415
        st, body = self._raw_post("/api/lists/create", b"name=x",
                                  {"Content-Type": "application/x-www-form-urlencoded"})
        self.assertEqual(st, 415, body)
        # Origin 不同源 → 403
        st, body = self._raw_post("/api/lists/create", payload, {
            "Content-Type": "application/json", "Origin": "http://evil.example"})
        self.assertEqual(st, 403, body)
        # Sec-Fetch-Site 跨站 → 403
        st, body = self._raw_post("/api/lists/create", payload, {
            "Content-Type": "application/json", "Sec-Fetch-Site": "cross-site"})
        self.assertEqual(st, 403, body)
        # 同源 + application/json 正常通过
        host = self.base.split("://", 1)[1]
        st, body = self._raw_post("/api/lists/create", payload, {
            "Content-Type": "application/json; charset=utf-8",
            "Origin": self.base, "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(st, 200, body)
        self.assertTrue(json.loads(body)["ok"])
        self.assertEqual(json.loads(body)["data"]["name"], "跨站清单")
        self.assertNotEqual(host, "")

    def test_domain_error_status_codes_400_404_409(self):
        # 400 ValidationError：空清单名
        st, _h, body = self.request("/api/lists/create", method="POST", json_body={"name": "  "})
        self.assertEqual(st, 400, body)
        # 创建清单 A / B，再把 B 改名为 A → 409 ConflictError
        st, _h, body = self.request("/api/lists/create", method="POST", json_body={"name": "清单甲"})
        self.assertEqual(st, 200, body)
        st, _h, body = self.request("/api/lists/create", method="POST", json_body={"name": "清单乙"})
        self.assertEqual(st, 200, body)
        lid_b = json.loads(self.request("/api/lists", method="GET")[2])["data"]["lists"]
        lid_b = [x["id"] for x in lid_b if x["name"] == "清单乙"][0]
        st, _h, body = self.request("/api/lists/rename", method="POST",
                                    json_body={"list_id": lid_b, "name": "清单甲"})
        self.assertEqual(st, 409, body)
        # 404 NotFoundError：改名不存在的清单 ID
        st, _h, body = self.request("/api/lists/rename", method="POST",
                                    json_body={"list_id": 99999999, "name": "合法名字"})
        self.assertEqual(st, 404, body)
        # 404 页面路由：不存在的自定义清单返回 HTML 404 页
        st, headers, body = self.request("/lists/98765432", follow=True)
        self.assertEqual(st, 404)
        self.assertIn("text/html", headers.get("Content-Type", ""))
        self.assertIn("找不到清单", body)

    def test_multiple_set_cookie_headers_sent_together(self):
        st, headers, _body = self.request("/tags?c10=1&lm=v")
        self.assertEqual(st, 200)
        cookies = headers.get_all("Set-Cookie") or []
        basic = [c for c in cookies if c.startswith("javdb_basic=")]
        lm = [c for c in cookies if c.startswith("javdb_lm=")]
        self.assertEqual(len(basic), 1, cookies)
        self.assertTrue(basic[0].startswith("javdb_basic=1;"), cookies)
        self.assertEqual(len(lm), 1, cookies)
        self.assertTrue(lm[0].startswith("javdb_lm=v;"), cookies)
