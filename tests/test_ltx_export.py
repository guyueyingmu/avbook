#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""LTX 下载链接导出工具测试（avbook/etl/ltx_export.py 与 tools/export_ltx_links.py）。"""
from __future__ import annotations

import csv
import sqlite3
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from support import TempDbCase  # noqa: E402
from avbook.etl import ltx_export  # noqa: E402

H_A = "a" * 40
H_B = "b" * 40
H_C = "c" * 40
H_D = "d" * 40
H_E = "e" * 40
H_F = "f" * 40


class LtxExportTests(TempDbCase):
    def setUp(self):
        super().setUp()
        con = sqlite3.connect(str(self.db_path))
        try:
            con.executemany(
                "INSERT INTO movies (id, number, title, type, release_date) VALUES (?, ?, ?, ?, ?)",
                [
                    ("mA", "AAA-001", "片A", 0, "2026-12-20"),
                    ("mB", "BBB-002", "片B", 0, "2026-12-21"),
                    ("mC", "CCC-003", "误匹配片", 0, "2026-12-22"),
                    ("mD", "DDD-004", "紧贴字母片", 0, "2026-12-23"),
                    ("mE", "EEE-005", "标签无链接片", 0, "2026-12-24"),
                    ("mF", "FFF-006", "普通磁力片", 0, "2026-12-25"),
                ])
            con.executemany(
                "INSERT INTO magnets (movie_id, seq, type, name, hash, size, created_at, url, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'app')",
                [
                    # mA：ed2k + magnet 两条 LTX，另有一条普通磁力（不导出）
                    ("mA", 0, "ed2k", "AAA-001_LTX.mp4", "h1", 100, "2026-12-10",
                     "ed2k://|file|AAA-001_LTX.mp4|100|HASH1|/"),
                    ("mA", 1, "magnet", "AAA-001-LTX.无码破解.torrent", H_A, 200, "2026-12-15", None),
                    ("mA", 2, "magnet", "AAA-001-C.torrent", H_B, 50, "2026-12-16", None),
                    # mB：ed2k url 扩展名后的 %20LTX 后缀导出时清理（同详情页展示规则）
                    ("mB", 0, "ed2k", "BBB-002_restored.mp4 LTX", "h2", 300, "2026-12-01",
                     "ed2k://|file|BBB-002_restored.mp4%20LTX|300|HASHB|/"),
                    # mC：AdultXXX 误匹配，必须排除
                    ("mC", 0, "magnet", "Gangbang Darlings 7 [AdultXXX] DVDRip Xvid (ToT 01).torrent.avi",
                     H_C, 700, "2024-01-01", None),
                    # mD：紧贴字母的真 LTX（2024/2025 历史日期，不套 /ltx 的 since）
                    ("mD", 0, "ed2k", "DDD-004_restoredLTX模型.mp4", "h4", 400, "2024-05-01",
                     "ed2k://|file|DDD-004_restoredLTX模型.mp4|400|HASHD|/"),
                    ("mD", 1, "magnet", "avfan10.com@DDD-004-v6LTXmax.mp4", H_D, 250, "2025-06-01", None),
                    # mE：带「LTX破解」标签但链接无 LTX（进 unmatched 清单，不混入正式导出）
                    ("mE", 0, "magnet", "EEE-005-C.torrent", H_E, 80, "2026-12-18", None),
                    # mF：普通磁力，无 LTX
                    ("mF", 0, "magnet", "FFF-006-C.torrent", H_F, 90, "2026-12-18", None),
                ])
            con.execute("INSERT INTO tags (tag_id, type, name, movie_count) VALUES ('t0:390', 0, 'LTX破解', 2)")
            con.executemany("INSERT INTO movie_tags (movie_id, tag_id) VALUES (?, 't0:390')",
                            [("mA",), ("mE",)])
            con.commit()
        finally:
            con.close()

    def _rows(self, csv_path: Path) -> list[dict]:
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_is_ltx_link_name(self):
        self.assertTrue(ltx_export.is_ltx_link_name("MIDE-581_restored_ja_ltx.mp4"))
        self.assertTrue(ltx_export.is_ltx_link_name("DDD-004_restoredLTX模型.mp4"))
        self.assertTrue(ltx_export.is_ltx_link_name("avfan10.com@DDD-004-v6LTXmax.mp4"))
        self.assertTrue(ltx_export.is_ltx_link_name("[LTX]ZEX-082_restored.mp4"))
        self.assertTrue(ltx_export.is_ltx_link_name("cawd-598（LTX）.mp4"))
        self.assertFalse(ltx_export.is_ltx_link_name(
            "Gangbang Darlings 7 [AdultXXX] DVDRip Xvid (ToT 01).torrent.avi"))
        self.assertFalse(ltx_export.is_ltx_link_name("AAA-001-C.torrent"))
        self.assertFalse(ltx_export.is_ltx_link_name(None))
        self.assertFalse(ltx_export.is_ltx_link_name(""))

    def test_ed2k_link_cleans_ltx_suffix(self):
        # 扩展名后的 %20LTX 清理（大小写不敏感）
        self.assertEqual(
            ltx_export._link_of("ed2k", None, "ed2k://|file|BBB-002_restored.mp4%20LTX|300|HASHB|/"),
            "ed2k://|file|BBB-002_restored.mp4|300|HASHB|/")
        self.assertEqual(
            ltx_export._link_of("ed2k", None, "ed2k://|file|MIDE-786.MKV%20LTX|1|H|/"),
            "ed2k://|file|MIDE-786.MKV|1|H|/")
        # 文件名中间的 LTX 保留
        self.assertEqual(
            ltx_export._link_of("ed2k", None, "ed2k://|file|IPX-506_LTX.mp4|1|H|/"),
            "ed2k://|file|IPX-506_LTX.mp4|1|H|/")
        self.assertEqual(
            ltx_export._link_of("ed2k", None, "ed2k://|file|SNIS-665%20LTX_restored.mp4|1|H|/"),
            "ed2k://|file|SNIS-665%20LTX_restored.mp4|1|H|/")
        # magnet 按 hash 派生
        self.assertEqual(ltx_export._link_of("magnet", H_A, None), "magnet:?xt=urn:btih:" + H_A)
        self.assertEqual(ltx_export._link_of("magnet", "", None), "")

    def test_default_export_csv_and_txt(self):
        out = self.tmp / "out"
        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, quiet=True)
        self.assertEqual((st["links"], st["movies"]), (5, 3))
        self.assertEqual(st["by_type"], {"magnet": 2, "ed2k": 3})
        self.assertEqual(st["multi_movie"], 2)  # mA、mD 各 2 条
        self.assertEqual(st["skipped_false_positive"], 1)  # mC AdultXXX
        self.assertEqual(st["tagged_without_ltx"], 1)  # mE
        self.assertEqual(len(st["files"]), 2)
        csv_path, txt_path = (Path(p) for p in st["files"])
        self.assertTrue(csv_path.name.startswith("ltx_links_") and csv_path.suffix == ".csv")
        self.assertTrue(txt_path.name.startswith("ltx_links_") and txt_path.suffix == ".txt")
        self.assertTrue(csv_path.read_bytes().startswith(b"\xef\xbb\xbf"))  # UTF-8 BOM

        rows = self._rows(csv_path)
        self.assertEqual(list(rows[0].keys()), ltx_export.CSV_FIELDS)
        # 发行日期倒序：mD(12-23) → mB(12-21) → mA(12-20)；同片按 created_at 倒序
        self.assertEqual([r["movie_id"] for r in rows], ["mD", "mD", "mB", "mA", "mA"])
        self.assertEqual(rows[0]["link_type"], "magnet")
        self.assertEqual(rows[0]["link"], "magnet:?xt=urn:btih:" + H_D)
        self.assertEqual(rows[0]["size_mb"], "250")
        self.assertEqual(rows[1]["link"], "ed2k://|file|DDD-004_restoredLTX模型.mp4|400|HASHD|/")
        self.assertEqual(rows[2]["link"], "ed2k://|file|BBB-002_restored.mp4|300|HASHB|/")
        self.assertEqual(rows[3]["link"], "magnet:?xt=urn:btih:" + H_A)
        self.assertEqual(rows[4]["link"], "ed2k://|file|AAA-001_LTX.mp4|100|HASH1|/")
        self.assertEqual(rows[0]["number"], "DDD-004")
        self.assertEqual(rows[0]["title"], "紧贴字母片")
        self.assertEqual(rows[0]["created_at"], "2025-06-01")
        self.assertEqual(rows[0]["source"], "app")

        txt_lines = txt_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(txt_lines, [r["link"] for r in rows])
        joined = "\n".join(txt_lines)
        self.assertNotIn("CCC-003", joined)  # 误匹配不导出
        self.assertNotIn(H_B, joined)        # 普通磁力不导出
        self.assertNotIn("FFF-006", joined)  # 无 LTX 不导出
        self.assertNotIn("EEE-005", joined)  # 标签无链接不混入
        self.assertNotIn("%20LTX", joined)  # ed2k 扩展名后的 %20LTX 已清理

    def test_one_per_movie_type_and_prefer(self):
        out = self.tmp / "out"
        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, one_per_movie=True, quiet=True)
        self.assertEqual((st["links"], st["movies"]), (3, 3))
        self.assertTrue(st["one_per_movie"])
        rows = self._rows(Path(st["files"][0]))
        self.assertEqual({r["movie_id"]: r["link_type"] for r in rows},
                         {"mA": "magnet", "mB": "ed2k", "mD": "magnet"})
        self.assertEqual([r["movie_id"] for r in rows], ["mD", "mB", "mA"])

        st = ltx_export.export_ltx_links(
            self.db_path, out_dir=out, one_per_movie=True, prefer="ed2k", quiet=True)
        rows = self._rows(Path(st["files"][0]))
        self.assertEqual({r["movie_id"]: r["link_type"] for r in rows},
                         {"mA": "ed2k", "mB": "ed2k", "mD": "ed2k"})
        self.assertEqual(st["by_type"], {"magnet": 0, "ed2k": 3})

        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, link_type="magnet", quiet=True)
        self.assertEqual((st["links"], st["movies"]), (2, 2))
        self.assertEqual(st["by_type"], {"magnet": 2, "ed2k": 0})
        self.assertEqual({r["movie_id"] for r in self._rows(Path(st["files"][0]))}, {"mA", "mD"})

        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, link_type="ed2k", quiet=True)
        self.assertEqual((st["links"], st["movies"]), (3, 3))
        self.assertEqual(st["by_type"], {"magnet": 0, "ed2k": 3})

    def test_since_until_and_format(self):
        out = self.tmp / "out"
        # since 含当天
        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, since="2026-12-10", quiet=True)
        self.assertEqual(st["links"], 2)
        self.assertEqual({r["movie_id"] for r in self._rows(Path(st["files"][0]))}, {"mA"})
        # until 含当天：2026-12-10 及之前（含 mD 的 2024/2025 历史两条）
        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, until="2026-12-10", quiet=True)
        self.assertEqual(st["links"], 4)
        self.assertEqual({r["movie_id"] for r in self._rows(Path(st["files"][0]))}, {"mA", "mB", "mD"})
        # 区间（mA 只留 12-10 的 ed2k）
        st = ltx_export.export_ltx_links(
            self.db_path, out_dir=out, since="2026-12-01", until="2026-12-10", quiet=True)
        self.assertEqual(st["links"], 2)
        self.assertEqual([r["link_type"] for r in self._rows(Path(st["files"][0]))], ["ed2k", "ed2k"])

        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, fmt="txt", quiet=True)
        self.assertEqual([Path(p).suffix for p in st["files"]], [".txt"])
        st = ltx_export.export_ltx_links(self.db_path, out_dir=out, fmt="csv", quiet=True)
        self.assertEqual([Path(p).suffix for p in st["files"]], [".csv"])

    def test_report_unmatched_and_validation(self):
        out = self.tmp / "out"
        st = ltx_export.export_ltx_links(
            self.db_path, out_dir=out, report_unmatched=True, quiet=True)
        up = Path(st["unmatched_file"])
        self.assertTrue(up.is_file())
        self.assertEqual(up.name, "ltx_tagged_without_ltx_links.csv")
        urows = self._rows(up)
        self.assertEqual(len(urows), 1)
        r = urows[0]
        self.assertEqual((r["movie_id"], r["number"], r["title"], r["magnet_count"]),
                         ("mE", "EEE-005", "标签无链接片", "1"))
        self.assertIn("EEE-005-C.torrent", r["candidates"])
        self.assertIn("magnet:?xt=urn:btih:" + H_E, r["candidates"])

        # 不带 --report-unmatched 不生成清单文件
        out2 = self.tmp / "out2"
        st = ltx_export.export_ltx_links(self.db_path, out_dir=out2, quiet=True)
        self.assertEqual(st["unmatched_file"], "")
        self.assertFalse((out2 / "ltx_tagged_without_ltx_links.csv").exists())

        for kw in ({"fmt": "json"}, {"link_type": "ftp"}, {"prefer": "ftp"},
                   {"since": "2026/01/01"}, {"until": "2026-02-30"},
                   {"since": "2026-12-20", "until": "2026-12-01"},
                   {"link_type": "magnet", "prefer": "ed2k"}):
            with self.assertRaises(ValueError):
                ltx_export.export_ltx_links(self.db_path, out_dir=out, quiet=True, **kw)
        with self.assertRaises(FileNotFoundError):
            ltx_export.export_ltx_links(self.tmp / "nope.db", quiet=True)

    def test_write_fallback_when_locked(self):
        out = self.tmp / "locked"
        real = ltx_export._write_csv
        calls: list[str] = []

        def fake(path, rows, fields):
            calls.append(path.name)
            if len(calls) == 1:
                raise PermissionError("busy")
            return real(path, rows, fields)

        with mock.patch.object(ltx_export, "_write_csv", side_effect=fake):
            st = ltx_export.export_ltx_links(self.db_path, out_dir=out, fmt="csv", quiet=True)
        stamp = date.today().strftime("%Y%m%d")
        self.assertEqual(calls, [f"ltx_links_{stamp}.csv", f"ltx_links_{stamp}_2.csv"])
        csv_path = Path(st["files"][0])
        self.assertEqual(csv_path.name, f"ltx_links_{stamp}_2.csv")
        self.assertTrue(csv_path.is_file())
        self.assertEqual(len(self._rows(csv_path)), 5)

    def test_cli_main_and_tool_module(self):
        out = self.tmp / "cli_out"
        rc = ltx_export.main(["--db", str(self.db_path), "--out-dir", str(out), "--quiet"])
        self.assertEqual(rc, 0)
        self.assertEqual(len(list(out.glob("ltx_links_*.csv"))), 1)
        self.assertEqual(len(list(out.glob("ltx_links_*.txt"))), 1)

        out2 = self.tmp / "cli_out2"
        rc = ltx_export.main(["--db", str(self.db_path), "--out-dir", str(out2),
                              "--one-per-movie", "--prefer", "magnet", "--format", "txt", "--quiet"])
        self.assertEqual(rc, 0)
        self.assertEqual(list(out2.glob("ltx_links_*.csv")), [])
        lines = next(out2.glob("ltx_links_*.txt")).read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 3)

        rc = ltx_export.main(["--db", str(self.db_path), "--since", "bad"])
        self.assertEqual(rc, 2)
        rc = ltx_export.main(["--db", str(self.tmp / "nope.db"), "--quiet"])
        self.assertEqual(rc, 2)

        tools_dir = str(ROOT / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import export_ltx_links
        self.assertIs(export_ltx_links.export_ltx_links, ltx_export.export_ltx_links)
        self.assertIs(export_ltx_links.main, ltx_export.main)


if __name__ == "__main__":
    unittest.main()
