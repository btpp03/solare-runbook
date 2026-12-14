#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Solare (me.solare.cc) 注册 —— 纯标准库，零第三方依赖。

覆盖两条验证码路径（服务端用 `kind` 字段告诉你是哪条）：
  * kind == "slide"      自研滑动拼图：**离线可解**（本文件内置纯 Python PNG 解码 + NCC 模板匹配）
  * kind == "turnstile"  Cloudflare Turnstile：**离线解不了**，必须真浏览器出 token，
                         用 --turnstile-token / --turnstile-token-file 把 token 喂进来

用法（滑块路径，全自动）：
    python3 solare_signup.py --username myuser --email me@example.com \
        --password 'Pass1234' --invite tnuwvp56

用法（Turnstile 路径，token 由真浏览器给）：
    python3 solare_signup.py --username myuser --email me@example.com \
        --password 'Pass1234' --challenge-file ch.json --turnstile-token T \
        [--challenge-id ID]

不传 --challenge-file 时脚本自己 GET /api/auth/challenge（此时会打印 kind；若为 turnstile
会提示你该给什么，然后退出）。

实测：2026-12-11 用滑块路径注册成功；2026-12-13 起服务端改回/改成 Turnstile（site key 从响应里读）。
详见同目录 RUNBOOK.md。
"""
import argparse
import base64
import hashlib
import http.cookiejar
import json
import random
import struct
import sys
import time
import urllib.error
import urllib.request
import zlib

BASE = "https://me.solare.cc"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class ApiError(Exception):
    def __init__(self, msg, status=None, data=None):
        super().__init__(msg)
        self.status = status
        self.data = data


class Solare:
    def __init__(self, base=BASE):
        self.base = base.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None

    def req(self, method, path, body=None, retry_419=True):
        headers = {"Accept": "application/json", "User-Agent": UA}
        data = None
        if method != "GET":
            headers["X-CSRF-Token"] = self.csrf or ""
            headers["Origin"] = self.base
            headers["Referer"] = self.base + "/register"
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        rq = urllib.request.Request(self.base + "/api" + path, data=data,
                                    headers=headers, method=method)
        try:
            with self.opener.open(rq, timeout=30) as resp:
                raw = resp.read()
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.HTTPError as e:
            raw = e.read()
            try:
                payload = json.loads(raw)
            except Exception:
                payload = {"raw": raw[:300].decode("utf-8", "replace")}
            if e.code == 419 and retry_419:          # 会话过期：刷新 CSRF 重打一次
                self.session()
                return self.req(method, path, body, retry_419=False)
            raise ApiError(payload.get("error") or f"HTTP {e.code}", e.code, payload)

    def session(self):
        s = self.req("GET", "/session")
        self.csrf = s["csrf"]
        return s

    def aff_visit(self, code):
        return self.req("POST", "/aff/visit", {"code": code, "ref": ""})

    def challenge(self, purpose="signup"):
        return self.req("GET", "/auth/challenge?purpose=" + purpose)

    def submit_challenge(self, cid, nonce, token=None, x=None, path=None):
        body = {"id": cid, "nonce": str(nonce)}
        if token is not None:
            body["token"] = token                  # Turnstile 分支
        else:
            body["x"] = x                          # 滑块分支
            body["path"] = path
        return self.req("POST", "/auth/challenge", body)

    def register(self, username, email, password):
        return self.req("POST", "/auth/register", {
            "username": username, "email": email,
            "password": password, "website": "",   # 蜜罐必须为空
        })

    def login(self, login, password):
        return self.req("POST", "/auth/login", {"login": login, "password": password})


# ============================================================ pure-python PNG
def png_decode(data):
    """最小 PNG 解码器：8bit、非隔行、color type 0/2/4/6 → (w, h, channels, bytes)"""
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "not a PNG"
    pos, idat, hdr = 8, b"", None
    while pos < len(data):
        (ln,) = struct.unpack(">I", data[pos:pos + 4])
        typ = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            hdr = struct.unpack(">IIBBBBB", body)
        elif typ == b"IDAT":
            idat += body
        elif typ == b"IEND":
            break
    w, h, depth, ctype, comp, filt, inter = hdr
    assert depth == 8 and inter == 0, f"unsupported png depth={depth} interlace={inter}"
    ch = {0: 1, 2: 3, 4: 2, 6: 4}[ctype]
    raw = zlib.decompress(idat)
    stride = w * ch
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]; p += 1
        line = bytearray(raw[p:p + stride]); p += stride
        if f == 1:
            for i in range(ch, stride):
                line[i] = (line[i] + line[i - ch]) & 0xFF
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif f == 3:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif f == 4:
            for i in range(stride):
                a = line[i - ch] if i >= ch else 0
                b = prev[i]
                c = prev[i - ch] if i >= ch else 0
                pa, pb, pc = abs(b - c), abs(a - c), abs(a + b - 2 * c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                line[i] = (line[i] + pr) & 0xFF
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, ch, bytes(out)


def data_uri_bytes(uri):
    return base64.b64decode(uri.split(",", 1)[1])


def box_blur(w, h, ch, px, rad=1):
    """3x3 均值模糊——用来压掉背景上的白噪点（这一步是保命的关键）。"""
    out = bytearray(len(px))
    for y in range(h):
        for x in range(w):
            for c in range(ch):
                s = n = 0
                for dy in (-rad, 0, rad):
                    yy = y + dy
                    if yy < 0 or yy >= h:
                        continue
                    for dx in (-rad, 0, rad):
                        xx = x + dx
                        if xx < 0 or xx >= w:
                            continue
                        s += px[(yy * w + xx) * ch + c]
                        n += 1
                out[(y * w + x) * ch + c] = s // n
    return bytes(out)


def solve_slide(ch, debug=False):
    """滑块拼图：piece(p×p, 带 alpha) 要贴进 bg 的 (x, ch['y'])，返回 x。

    ⚠️ 别用「均值绝对差」——背景叠了白色噪点，那个度量会被骗到偏 50px 还看不出来。
       对**内缩后的不透明像素**做零均值归一化互相关（NCC）才干净（实测峰值 0.95 vs 次峰 0.62）。
    """
    w, h, chn, bg = png_decode(data_uri_bytes(ch["bg"]))
    pw, ph, pch, pcs = png_decode(data_uri_bytes(ch["piece"]))
    p, y = int(ch["p"]), int(ch["y"])
    assert pw == p and ph == p and pch == 4, "piece 不是 p×p RGBA"

    # 不透明像素 → 内缩（去掉拼图边缘抗锯齿）
    mask = [[pcs[(yy * pw + xx) * 4 + 3] > 200 for xx in range(pw)] for yy in range(ph)]
    for _ in range(3):
        mask = [[mask[yy][xx] and all(
            mask[yy + dy][xx + dx] for dy in (-1, 0, 1) for dx in (-1, 0, 1)
            if 0 <= yy + dy < ph and 0 <= xx + dx < pw)
            for xx in range(pw)] for yy in range(ph)]
    pts = [(yy, xx) for yy in range(ph) for xx in range(pw) if mask[yy][xx]]

    bl = box_blur(w, h, chn, bg)          # 背景降噪
    pl = box_blur(pw, ph, pch, pcs)       # 素材同口径处理
    reg = [pl[(yy * pw + xx) * 4 + c] for (yy, xx) in pts for c in range(3)]
    pv = [0.0] * (len(pts) * 3)
    mean_p = sum(reg) / len(reg)
    for i, v in enumerate(reg):
        pv[i] = v - mean_p
    den_p = sum(v * v for v in pv) ** 0.5

    best = (-2.0, 0)
    for x in range(0, w - p + 1):
        vals = []
        for (yy, xx) in pts:
            base = ((y + yy) * w + (x + xx)) * chn
            vals.append(bl[base]); vals.append(bl[base + 1]); vals.append(bl[base + 2])
        mean_r = sum(vals) / len(vals)
        num = den_r = 0.0
        for i, v in enumerate(vals):
            rv = v - mean_r
            num += pv[i] * rv
            den_r += rv * rv
        score = num / (den_p * den_r ** 0.5) if den_r else -1.0
        if score > best[0]:
            best = (score, x)
    if debug:
        print(f"    slide: best x={best[1]} ncc={best[0]:.3f} (masked px {len(pts)})",
              file=sys.stderr)
    return best[1]


def human_path(x, n=28):
    """伪造人类拖拽轨迹 [[t_ms, x], ...]；最后一点必须精确等于 x。"""
    out, t = [[0, 0]], 0
    for i in range(1, n + 1):
        t += random.randint(18, 34)
        out.append([t, x if i == n else int(round(x * (i / n) ** 0.85 + random.uniform(-1.5, 1.5)))])
    return out


def solve_pow(salt, bits):
    """sha256(f'{salt}:{n}') 前 bits 位为 0（与站点 /assets/pow-worker.js 一致）。"""
    prefix = (salt + ":").encode()
    mask = 0xFFFFFFFF if bits >= 32 else (~(0xFFFFFFFF >> bits)) & 0xFFFFFFFF
    n = 0
    while True:
        if int.from_bytes(hashlib.sha256(prefix + str(n).encode()).digest()[:4], "big") & mask == 0:
            return n
        n += 1


# =================================================================== driver
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=BASE)
    ap.add_argument("--username", required=True)
    ap.add_argument("--email", required=True)
    ap.add_argument("--password", required=True, help="≥8 位")
    ap.add_argument("--invite", default="")
    ap.add_argument("--challenge-file", help="已保存的 /api/auth/challenge 响应 JSON（可复用同一挑战）")
    ap.add_argument("--turnstile-token", default="", help="kind=turnstile 时必给")
    a = ap.parse_args()

    c = Solare(a.base)
    s = c.session()
    print(f"[1] session ok · registration_open={s['site']['registration_open']} "
          f"captcha={s['site']['captcha']} csrf={c.csrf[:10]}…")
    if not s["site"]["registration_open"]:
        sys.exit("注册已关闭")

    if a.invite:
        try:
            print("[2] 邀请码:", c.aff_visit(a.invite).get("aff"))
        except ApiError as e:
            print("[2] 邀请码失败（不影响注册）:", e)

    if a.challenge_file:
        ch = json.load(open(a.challenge_file))
    else:
        ch = c.challenge()
        print(f"[3] challenge kind={ch.get('kind')} id={ch.get('id')}")
    kind = ch.get("kind", "slide")
    nonce = solve_pow(ch["pow"]["salt"], ch["pow"]["bits"])
    print(f"     PoW nonce={nonce}")

    if kind == "turnstile":
        if not a.turnstile_token:
            print(f"     ⚠️ 这是 Turnstile（site={ch.get('site')}），必须真浏览器出 token。\n"
                  f"        打开 {a.base}/register，在 DevTools 里跑：\n"
                  f"        turnstile.render(document.body, {{sitekey:'{ch.get('site')}',"
                  f" action:'signup', callback: t => window.__T = t}})\n"
                  f"        拿到 token 后： --turnstile-token <token> --challenge-file <ch.json>")
            sys.exit(3)
        print("[4] 提交 challenge:",
              c.submit_challenge(ch["id"], nonce, token=a.turnstile_token))
    else:
        x = solve_slide(ch, debug=True)
        print("[4] 提交 challenge:",
              c.submit_challenge(ch["id"], nonce, x=x, path=human_path(x)))

    r = c.register(a.username, a.email, a.password)
    print("[5] 注册成功:", json.dumps(r.get("user"), ensure_ascii=False))

    v = Solare(a.base)                      # 全新 cookie jar 验收
    v.session()
    v.login(a.username, a.password)
    ov = v.req("GET", "/overview")
    print(f"[6] 重新登录验收 ok：sun={ov['sun']} limits={ov['limits']} servers={len(ov['servers'])}")


if __name__ == "__main__":
    main()
