#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tools/make_favicon.py —— 生成站点 favicon（ico + svg）。

设计：主色 #3273dc 圆角方块 + 白色书封 + 蓝色播放三角（AvBook = 书 + 播放）。
用法：
  .venv\\Scripts\\python.exe tools\\make_favicon.py
  .venv\\Scripts\\python.exe tools\\make_favicon.py --preview 256 --out-preview preview.png
"""
from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
STATIC = ROOT / "avbook" / "static"

PRIMARY = (50, 115, 220, 255)   # #3273dc
WHITE = (255, 255, 255, 255)

ICO_SIZES = [(16, 16), (32, 32), (48, 48), (64, 64)]

# 与 favicon.svg 同一套坐标（256 画布）
SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256">
  <rect x="8" y="8" width="240" height="240" rx="52" fill="#3273dc"/>
  <rect x="52" y="44" width="152" height="168" rx="18" fill="#ffffff"/>
  <rect x="88" y="44" width="8" height="168" fill="#3273dc"/>
  <polygon points="124,92 184,128 124,164" fill="#3273dc"/>
</svg>
"""


def render(size: int) -> Image.Image:
    """在 4 倍超采样画布上绘制，再缩到目标尺寸，边缘更平滑。"""
    s = size * 4
    k = s / 256.0
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def sc(v: float) -> int:
        return round(v * k)

    # 背景圆角方块
    d.rounded_rectangle([sc(8), sc(8), sc(248), sc(248)], radius=sc(52), fill=PRIMARY)
    # 白色书封
    d.rounded_rectangle([sc(52), sc(44), sc(204), sc(212)], radius=sc(18), fill=WHITE)
    # 书脊（蓝色竖线）
    d.rectangle([sc(88), sc(44), sc(96), sc(212)], fill=PRIMARY)
    # 播放三角
    d.polygon([(sc(124), sc(92)), (sc(184), sc(128)), (sc(124), sc(164))], fill=PRIMARY)

    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", type=int, default=0, help="额外输出一张 PNG 预览（指定边长）")
    ap.add_argument("--out-preview", default="", help="PNG 预览输出路径")
    args = ap.parse_args()

    big = render(256)
    ico = STATIC / "favicon.ico"
    big.save(ico, format="ICO", sizes=ICO_SIZES)
    svg = STATIC / "favicon.svg"
    svg.write_text(SVG, encoding="utf-8")

    print(f"[ok] {ico}  ({ico.stat().st_size} bytes, sizes={ICO_SIZES})")
    print(f"[ok] {svg}  ({svg.stat().st_size} bytes)")

    if args.preview:
        out = Path(args.out_preview) if args.out_preview else ROOT / "favicon-preview.png"
        render(args.preview).save(out, format="PNG")
        print(f"[ok] preview -> {out}")


if __name__ == "__main__":
    main()
