#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""avbook/images.py —— 封面/缩略图/预览图/头像代理：拉取 CDN 图片、XOR 解码、磁盘缓存。

javdb 的 CDN（tp.mllsh.com / tp.spfcas.com）返回的 jpg 实为「首字节=单字节 XOR 密钥，
其余字节逐字节 XOR 该密钥」的混淆 JPEG；c0.jdbstatic.com 返回明文 JPEG。
这里统一解码成标准图片再返回给浏览器，并按 URL 哈希缓存到 data/site_cache/img/。
"""
from __future__ import annotations
import logging
import hashlib
import os
import threading
import time
import urllib.parse
from collections import OrderedDict
from pathlib import Path
import requests
from avbook import paths

logger = logging.getLogger(__name__)

def _default_cache_dir() -> Path:
    return paths.env_img_cache_dir()

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://javdb.com/",
}

ALLOWED_EXACT = {"tp.mllsh.com", "tp.spfcas.com"}
ALLOWED_SUFFIX = (".jdbstatic.com",)

PLACEHOLDER_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="215" viewBox="0 0 320 215">'
    '<rect width="320" height="215" fill="#e9ecf1"/>'
    '<text x="160" y="108" fill="#9aa1ad" font-size="14" text-anchor="middle" '
    'font-family="sans-serif">暂无图片</text></svg>'
).encode("utf-8")
PLACEHOLDER_CT = "image/svg+xml"


def is_placeholder(data: bytes, content_type: str) -> bool:
    """是否为抓取失败时返回的占位图（真实图片经魔数识别，不会解出 SVG）。"""
    return content_type == PLACEHOLDER_CT and data == PLACEHOLDER_SVG


_sess_local = threading.local()
_sem = threading.Semaphore(8)

_MEM_MAX = 240
_NEG_MAX = 512


class _ImageCacheState:
    """单个磁盘缓存目录对应的进程内缓存（内存命中缓存 + 失败负缓存）。"""

    __slots__ = ("mem", "neg")

    def __init__(self) -> None:
        self.mem: "OrderedDict[str, tuple[bytes, str]]" = OrderedDict()
        self.neg: "dict[str, float]" = {}


_states_lock = threading.Lock()
_states: "OrderedDict[str, _ImageCacheState]" = OrderedDict()
_STATES_MAX = 8


def _state_for(cd: Path) -> _ImageCacheState:
    """按缓存目录隔离进程内缓存，避免不同 AppContext/测试实例互相串图。"""
    key = str(cd.expanduser().resolve())
    with _states_lock:
        st = _states.get(key)
        if st is None:
            st = _ImageCacheState()
            _states[key] = st
            while len(_states) > _STATES_MAX:
                _states.popitem(last=False)
        else:
            _states.move_to_end(key)
        return st


def _session() -> requests.Session:
    s = getattr(_sess_local, "s", None)
    if s is None:
        s = requests.Session()
        s.trust_env = False  # 不走环境变量里的 HTTP_PROXY
        s.headers.update(HEADERS)
        _sess_local.s = s
    return s


def _magic_ct(b: bytes) -> "str | None":
    if len(b) < 12:
        return None
    if b[:2] == b"\xff\xd8":
        return "image/jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if b[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "image/webp"
    if b[:2] == b"BM":
        return "image/bmp"
    if b[4:8] == b"ftyp":
        return "image/avif"
    return None


def decode_image(raw: bytes) -> "tuple[bytes | None, str | None]":
    """明文图片直接返回；混淆图片按「首字节 XOR 密钥」解码后返回。"""
    if not raw:
        return None, None
    ct = _magic_ct(raw)
    if ct:
        return raw, ct
    if len(raw) > 32:
        key = raw[0]
        dec = bytes(b ^ key for b in raw[1:])
        ct = _magic_ct(dec)
        if ct:
            return dec, ct
    return None, None


def validate_url(u: str) -> "str | None":
    """只允许 javdb 图片 CDN 域名，避免成为任意 URL 代理。"""
    if not u:
        return None
    u = u.strip()
    if u.startswith("//"):
        u = "https:" + u
    parts = urllib.parse.urlsplit(u)
    if parts.scheme not in ("http", "https"):
        return None
    host = (parts.hostname or "").lower()
    if not (host in ALLOWED_EXACT or host.endswith(ALLOWED_SUFFIX)):
        return None
    # 统一走 https
    if parts.scheme == "http":
        u = urllib.parse.urlunsplit(("https", parts.netloc, parts.path, parts.query, ""))
    return u


def _swap_host(u: str, new_host: str, prefix: str = "") -> str:
    parts = urllib.parse.urlsplit(u)
    return urllib.parse.urlunsplit(("https", new_host, prefix + parts.path, parts.query, ""))


def _candidates(u: str) -> "list[str]":
    parts = urllib.parse.urlsplit(u)
    host = (parts.hostname or "").lower()
    path = parts.path or ""
    out = [u]
    if host == "tp.mllsh.com":
        out.append(_swap_host(u, "tp.spfcas.com"))
        if path.startswith("/rhe951l4q/"):
            out.append(urllib.parse.urlunsplit(
                ("https", "c0.jdbstatic.com", path[len("/rhe951l4q"):], parts.query, "")))
    elif host == "tp.spfcas.com":
        out.append(_swap_host(u, "tp.mllsh.com"))
        if path.startswith("/rhe951l4q/"):
            out.append(urllib.parse.urlunsplit(("https", "c0.jdbstatic.com", path[len("/rhe951l4q"):], parts.query, "")))
    elif host.endswith(".jdbstatic.com"):
        if path.startswith("/covers/") or path.startswith("/samples/") or path.startswith("/small_covers/") or path.startswith("/avatars/"):
            out.append(urllib.parse.urlunsplit(("https", "tp.mllsh.com", "/rhe951l4q" + path, parts.query, "")))
            out.append(urllib.parse.urlunsplit(("https", "tp.spfcas.com", "/rhe951l4q" + path, parts.query, "")))
    # 去重保序
    seen = set()
    res = []
    for x in out:
        if x not in seen:
            seen.add(x)
            res.append(x)
    return res


def _disk_path(u: str, cache_dir: Path) -> Path:
    h = hashlib.sha1(u.encode("utf-8")).hexdigest()
    return cache_dir / h[:2] / f"{h}.bin"


def _mem_get(st: _ImageCacheState, u: str):
    with _states_lock:
        hit = st.mem.get(u)
        if hit is not None:
            st.mem.move_to_end(u)
            return hit
    return None


def _mem_put(st: _ImageCacheState, u: str, data: bytes, ct: str) -> None:
    with _states_lock:
        st.mem[u] = (data, ct)
        st.mem.move_to_end(u)
        while len(st.mem) > _MEM_MAX:
            st.mem.popitem(last=False)


def _neg_hit(st: _ImageCacheState, u: str) -> bool:
    now = time.time()
    with _states_lock:
        ts = st.neg.get(u)
        if ts and ts > now:
            return True
        if ts:
            st.neg.pop(u, None)
    return False


def _neg_put(st: _ImageCacheState, u: str, secs: int = 120) -> None:
    now = time.time()
    with _states_lock:
        if len(st.neg) >= _NEG_MAX:
            for k in [k for k, exp in st.neg.items() if exp <= now]:
                st.neg.pop(k, None)
            while len(st.neg) >= _NEG_MAX:
                st.neg.pop(next(iter(st.neg)))
        st.neg[u] = now + secs


def _get_follow(sess, url: str, max_redirects: int = 3):
    """手动跟随重定向，并校验每一跳仍在图片域名白名单内（避免白名单域名 302 到任意地址）。"""
    cur = url
    for _ in range(max_redirects + 1):
        resp = sess.get(cur, timeout=(5, 15), allow_redirects=False)
        if resp.status_code in (301, 302, 303, 307, 308):
            loc = resp.headers.get("Location") or ""
            nxt = validate_url(urllib.parse.urljoin(cur, loc))
            if not nxt:
                return None
            cur = nxt
            continue
        return resp
    return None


def fetch_image(u: str, cache_dir: "Path | str | None" = None) -> "tuple[bytes, str]":
    """拉取并解码图片，返回 (bytes, content_type)；失败返回占位 SVG。cache_dir 为显式磁盘缓存目录。"""
    cd = Path(cache_dir).expanduser() if cache_dir else _default_cache_dir()
    u = validate_url(u) or ""
    if not u:
        return PLACEHOLDER_SVG, PLACEHOLDER_CT
    st = _state_for(cd)

    hit = _mem_get(st, u)
    if hit is not None:
        return hit

    dp = _disk_path(u, cd)
    try:
        if dp.exists():
            raw = dp.read_bytes()
            ct = _magic_ct(raw)
            if ct:
                _mem_put(st, u, raw, ct)
                return raw, ct
    except OSError as exc:
        logger.debug('图片磁盘缓存读取失败: %s', exc)

    if _neg_hit(st, u):
        return PLACEHOLDER_SVG, PLACEHOLDER_CT

    sess = _session()
    last_err = ""
    for cand in _candidates(u):
        for attempt in (0, 1):
            try:
                with _sem:
                    resp = _get_follow(sess, cand)
                if resp is None:
                    last_err = "重定向目标不在白名单"
                    break
                if resp.status_code == 200 and resp.content:
                    img, ct = decode_image(resp.content)
                    if img and ct:
                        _mem_put(st, u, img, ct)
                        tmp = None
                        try:
                            cd.mkdir(parents=True, exist_ok=True)
                            dp.parent.mkdir(parents=True, exist_ok=True)
                            # 唯一临时文件名：同一 URL 并发写不会互相覆盖
                            tmp = dp.with_name(
                                f"{dp.name}.{os.getpid()}.{threading.get_ident()}.{time.monotonic_ns()}.tmp")
                            tmp.write_bytes(img)
                            os.replace(tmp, dp)
                        except OSError as exc:
                            logger.warning('图片磁盘缓存写入失败: %s', exc)
                            if tmp is not None:
                                try:
                                    tmp.unlink(missing_ok=True)
                                except OSError:
                                    pass
                        return img, ct
                    last_err = "响应不是有效图片"
                else:
                    last_err = f"HTTP {resp.status_code}"
                    if resp.status_code in (403, 404):
                        break  # 换下一个候选域名，不重试
            except (requests.RequestException, OSError, ValueError) as exc:
                last_err = f"{type(exc).__name__}: {str(exc)[:60]}"
                logger.debug('图片拉取失败 %s: %s', cand, last_err)
    _neg_put(st, u)
    return PLACEHOLDER_SVG, PLACEHOLDER_CT
