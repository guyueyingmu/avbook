"""
纯格式化与图片/番号 URL 辅助函数（无数据层依赖）。
"""
from __future__ import annotations
import html
import urllib.parse
from .constants import TYPE_KIND

def esc(x) -> str:
    return html.escape("" if x is None else str(x), quote=True)

def fmt_num(n) -> str:
    try:
        return f"{int(n):,}"
    except (TypeError, ValueError):
        return "0"

def fmt_size(mb) -> str:
    try:
        mb = int(mb or 0)
    except (TypeError, ValueError):
        return ""
    if mb <= 0:
        return ""
    if mb >= 1024:
        return f"{mb / 1024:.2f}GB"
    return f"{mb}MB"

def guess_thumb(mid: str) -> str:
    return f"https://tp.mllsh.com/rhe951l4q/small_covers/{mid[:2].lower()}/{mid}.jpg"

def guess_cover(mid: str) -> str:
    return f"https://tp.mllsh.com/rhe951l4q/covers/{mid[:2].lower()}/{mid}.jpg"

def thumb_of(m: dict) -> str:
    return m.get("thumb_url") or m.get("cover_url") or guess_thumb(m.get("id") or "")

def cover_of(m: dict) -> str:
    return m.get("cover_url") or m.get("thumb_url") or guess_cover(m.get("id") or "")

def img_url(u: str) -> str:
    if not u:
        return ""
    return "/img?u=" + urllib.parse.quote(u, safe="")

def stars(score) -> str:
    try:
        s = float(score or 0)
    except (TypeError, ValueError):
        s = 0.0
    pct = max(0.0, min(100.0, s / 5.0 * 100.0))
    return f'<span class="stars" style="--pct:{pct:.0f}%">★★★★★</span>'

def tags_path(t) -> str:
    try:
        t = int(t)
    except (TypeError, ValueError):
        t = 0
    k = TYPE_KIND.get(t, "")
    return "/tags" + ("/" + k if k else "")

def video_code_of(number: str, number_letter: str = "") -> str:
    """番号前缀（对应目标站 /video_codes/{code}，如 SKMJ-833 → SKMJ）。"""
    letter = (number_letter or "").strip()
    if letter:
        return letter
    num = (number or "").strip()
    if "-" in num:
        return num.split("-", 1)[0]
    if "_" in num:
        return num.split("_", 1)[0]
    return num
