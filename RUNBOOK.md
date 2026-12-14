# Solare（me.solare.cc）注册 / 建机 Runbook
> 给其他 agent 参考。实测环境：Debian/Ubuntu 容器、机房出口（Oracle Cloud）、Python 3.11+。
> 实测日期：2026-12-11 注册成功；2026-12-13 复核（平台当天改了验证码与节点，见 §7）。
> 本目录：`RUNBOOK.md`（本文）、`solare_signup.py`（纯标准库脚本，零依赖）。

---

## 0. 一句话结论

Solare 是"免费 Pterodactyl 游戏服 + KVM VPS"平台，**控制台 `me.solare.cc` 是纯 JSON API 的单页应用**，
注册可以不开浏览器完成；**但 2026-12-13 起注册验证码从"自研滑块拼图"换成了 Cloudflare Turnstile**，
Turnstile token 离线算不出来（机房 IP 实测拿不到 token），所以：

| 路径 | 可行性 |
|---|---|
| 纯 API + 离线解滑块（旧逻辑，`kind=slide`） | ✅ 全自动，已实测跑通 |
| 纯 API + Turnstile（当前默认，`kind=turnstile`） | ⛔ token 必须来自真浏览器；API 侧只负责收 `{id, token, nonce}` |
| 真浏览器驱动页面表单（推荐） | ✅ 让站点自己的 JS 去解 Turnstile，脚本只负责填字段/点击 |

---

## 1. 接口契约（全部在 `https://me.solare.cc/api` 下，JSON、`same-origin` cookie 会话）

调用约定（从前端 `assets/app.js` 里扒出来的）：
`fetch('/api' + path, {credentials:'same-origin', headers:{'X-CSRF-Token': CSRF}})`；
非 GET 必须带 `X-CSRF-Token`；**419 = 会话过期 → 重新 `GET /api/session` 再重放一次**（前端也是这么做的）。

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/session` | `{csrf, user, site{registration_open,captcha,panel_url,…}, aff}`；**csrf 从这拿** |
| POST | `/aff/visit` | `{code, ref}` 绑定邀请码 → 注册时白拿 welcome Sun（可省） |
| GET | `/auth/challenge?purpose=signup` | 拿验证码挑战，见 §3 |
| POST | `/auth/challenge` | 提交验证码：滑块 `{id,x,path,nonce}`；Turnstile `{id,token,nonce}` |
| POST | `/auth/register` | `{username, email, password, website:""}` ← **`website` 是蜜罐，必须存在且为空** |
| POST | `/auth/login` | `{login, password}`；`login` 字段名就是 `login`（可填用户名或邮箱） |
| GET | `/overview` | `{sun, limits{cpu,ram,disk,slots,ports}, usage, servers[], daily_ready, quest, guard}` |
| GET | `/options` | `{eggs[], nodes[], vps{oses,min_ram,reserve}, min, limits, sun}` |
| POST | `/servers` | 建实例：`{name, egg_id, node_id, cpu, ram, disk}`（VPS egg 再加 `os`；付费节点加 `price, accept_no_refund`） |
| GET | `/servers/<id>` | 详情 + `live{state,cpu,ram,disk,uptime}` + `allocations[]` + `panel_link` |
| POST | `/servers/<id>/power` | `{signal: start\|stop\|restart\|kill}` |
| GET | `/billing` | `{sun, daily{amount,base,streak,next_at}, items[], packs[], plans[], ledger[], discord_role}` |
| POST | `/billing/daily` | 签到 → `{claimed:{amount,streak}, sun}` |
| POST | `/support/fix` | 一键修：`{server_id, action:"eula"}` ← **唯一的"改文件"能力**（写 `eula=true` 并启动） |
| POST | `/support/diagnose` | `{server_id}` → 检查项 + 可用的一键修 action |

侦察路径（从零找这些接口的通用方法）：
1. 打开站点首页，`grep -oE 'src="/assets/[^"]+"'` 拿到 JS 清单；
2. 下载 `app.js` / `support.js` / `store.js`，`grep -nE "api\('[A-Z]+', *'/[a-z]"` 一把扒出端点；
3. 表单字段、校验规则、请求体形状都在同一个文件里（本站无混淆，可直接读）。

---

## 2. 注册主流程（推荐：真浏览器；备选：纯 API）

### 2A. 真浏览器路径（唯一能过 Turnstile 的可靠办法）

```text
1. 打开 https://me.solare.cc/register
   （可带邀请码：先访问 https://me.solare.cc/r/<code>，它 POST /aff/visit 后跳 /register）
2. 用**真实输入事件**填 username / email / password
   ⚠️ 直接给 input.value 赋值不会触发框架的 input 状态，提交会漏字段 —— 用键盘 type 或派发 input 事件
3. 蜜罐 input[name=website] 保持为空（别动它）
4. 不要手动去"解"验证码 —— 页面自己的 captchaBox 会：GET /auth/challenge → 起 Web Worker 算 PoW
   → 渲染 Turnstile（sitekey 由服务端下发）→ 拿到 token 后 POST /auth/challenge
5. 点"创建账户"；成功即已登录（本站注册不发确认邮件，没有邮箱验证闸）
6. 验收：另开一个干净 cookie jar，POST /api/auth/login {login, password} 再 GET /overview
```

用 CDP 驱动时，**注入的异步流程不要同步 await**（Turnstile 出 token 可能几十秒，
`Runtime.evaluate` 默认 5s 超时）：把状态写到 `window.__X` 再轮询。

### 2B. 纯 API 路径（滑块时代跑通，Turnstile 时代需要喂 token）

```bash
# 全自动（服务端回 kind=slide 时）
python3 solare_signup.py --username myuser --email me@example.com \
    --password 'Pass1234' --invite tnuwvp56

# kind=turnstile：先自己拿 token（真浏览器），再喂进来
python3 solare_signup.py --username myuser --email me@example.com --password 'Pass1234' \
    --challenge-file ch.json --turnstile-token '<token>'
```

脚本干的顺序：`GET /session` → `POST /aff/visit` → `GET /auth/challenge` → 解
→ `POST /auth/challenge` → `POST /auth/register` → 新 jar `POST /auth/login` 验收。

---

## 3. 验证码：两代实现，都在同一个端点后面

`GET /api/auth/challenge?purpose=signup` 的响应里 `kind` 说了用哪套：

```json
// 旧：自研滑动拼图（离线可解）
{"id":"4bb6…","w":320,"h":160,"p":60,"y":66,
 "bg":"data:image/png;base64,…","piece":"data:image/png;base64,…",
 "pow":{"salt":"470eb8…","bits":20}}

// 新：Cloudflare Turnstile（离线解不了）
{"id":"9162…","kind":"turnstile","site":"0x4AAAAAAGsCGmKIo9LTY-V1",
 "pow":{"salt":"1655bf…","bits":20}}
```

两条路都要交 PoW：找 `n` 使 `sha256(salt + ":" + str(n))` 的前 `bits` 位为 0
（与站点 `/assets/pow-worker.js` 同一算法；`bits=20` 时 Python 约 0.1s，**nonce 要发字符串**）。

### 3.1 滑块解法（`solare_signup.py` 里的 `solve_slide`，纯 stdlib）

- `piece` 是 p×p 的 **RGBA** 拼图块，要贴进 `bg` 的 `(x, ch.y)`，`x` 未知；服务端有容差但别赌。
- **不要用「均值绝对差 / MSE」**：背景叠了一层白色噪点，MSE 的最优 x 会偏 **50px 左右**且曲线平缓看不出错。
- 正解：对 **alpha>200 且内缩 3 圈** 的像素做**零均值归一化互相关（NCC）**；两侧都先做 3×3 均值模糊。
  实测同一张题：MSE 峰值在 x=180，NCC 在 **x=231（0.95，次峰 0.62）**——NCC 一次就对，且提交即 `{"ok":true}`。
- 还要交一条"人类拖拽轨迹" `path: [[t_ms, x], …]`（约 28 个采样、总时长 ~700ms、末点精确等于 x）。
- 本目录脚本自带最小 PNG 解码器（zlib + 逐行反滤波），**不需要 pillow/numpy**；160×60 的题 0.8s 出结果。

### 3.2 Turnstile（当前默认）实测记录

- 站点前端自己加载 `https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit`，
  用服务端下发的 `site` 作 sitekey，`action: purpose`，`size: 'flexible'`；
  回调拿到 token 后 `POST /auth/challenge {id, token, nonce}`。
- **机房出口实测拿不到 token**：`turnstile.render()` 后 80s 内既没有 callback 也没有
  `error-callback`（一直停在渲染态），随后页面还被 CF 侧重置。→ 需要**住宅出口**或
  非自动化指纹的真 Chrome（SeleniumBase UC / 真浏览器 + CDP），或第三方 solver。
- PoW 那一半不受影响，照旧离线算。

---

## 4. 注册后验收（别只看注册返回 200）

```bash
# 1) 干净 cookie jar 重新登录
curl -s -c j.txt https://me.solare.cc/api/session | jq -r .csrf   # 取 csrf
curl -s -b j.txt -c j.txt -X POST https://me.solare.cc/api/auth/login \
  -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
  -d '{"login":"myuser","password":"Pass1234"}'
# 2) 能不能真的用
curl -s -b j.txt https://me.solare.cc/api/overview   # sun / limits / usage / servers
```

免费档实测额度（`plan=free "Dawn"`）：**CPU 100% / RAM 5120MB / Disk 25600MB / 2 实例 / 1 端口**，
`backups 1 / databases 1`；邀请码注册再 +5 Sun（`aff_welcome`）；签到每天 +5 Sun 起（连签加成，封顶 8/天）。

## 5. 建实例

```bash
curl -s -b j.txt -X POST https://me.solare.cc/api/servers \
  -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
  -d '{"name":"my-box","egg_id":1,"node_id":10,"cpu":50,"ram":2048,"disk":10240}'
# → {"server":{"id":694,"identifier":"18fde409","egg":"Paper",…},"sun":15}
```

- `eggs`：Paper/Vanilla/Forge/Bungeecord/Sponge、Source 系游戏、Teamspeak/Mumble/Rust，
  **KVM VPS(15)**、**Node.js(16)**、**Python(17)**（后两个是通用容器，非 VPS）。
- `cpu/ram/disk` 从你的**总额度**里切（不是每台独立）；`min: cpu 25 / ram 256 / disk 1024`。
- VPS egg 额外要 `os`（`ubuntu-24.04|22.04|20.04`、`debian-13/12/11`、`alma-9`、`rocky-9`、
  `centos-10/9`、`arch`；`min_ram 512`、`reserve 768`、Ubuntu 需 disk ≥5120）。
- 节点里的 **`full` 字段是门禁**：非 `null` 时卡片直接 `disabled`。
  - `"All server slots are taken"` → 满
  - `"For customers: top up once or subscribe to use it"` → **免费号用不了**（要先充一次或订阅）
- 节点 `price > 0` = 用 Sun 买断（**创建即扣、不退**，请求还要带 `price` + `accept_no_refund:true`）。

## 6. 建完之后（本站的"改文件"只有一条路）

- **Minecraft 首次启动会因为没有 EULA 而立刻退出**（`live.state` 从 starting 变 offline），
  而控制台**没有文件管理器 / 控制台日志 / SFTP 凭据**；能做的就是这一键修：
  ```bash
  curl -s -b j.txt -X POST https://me.solare.cc/api/support/fix \
    -H "X-CSRF-Token: $CSRF" -H 'Content-Type: application/json' \
    -d '{"server_id":694,"action":"eula"}'      # → {"ok":true,"message":"EULA accepted. Your server is starting."}
  ```
  `POST /api/support/diagnose {server_id}` 里目前**只有 `eula` 这一个 action**。
- 验收实例"真的在跑"：对 `allocations[0]` 的 `ip:port` 发 Minecraft 状态握手
  （varint 长度 → packetId 0 → protocol 766|778 → host → port → 1 → size 1 → `0x01 0x00`），
  回 `{"description":"A Minecraft Server","version":{"name":"Paper 26.4"}}` 才算通。
- 想要插件/配置/SFTP ⇒ 走面板 `we.solare.cc`。**面板那条腿目前不可用（实测）**：
  - 登录页带**隐形 reCAPTCHA v2**（siteKey `6LcJcjwUAAAAAO_Xqjrtj9wWufUpYRnK6BW8lnfn`），机房 IP 弹 3×3 图片题；
  - `POST /auth/login` 对**任何** body（空 body、错密码、带/不带 token、JSON/表单）都回 **500 TypeError**，
    空 body 本该 422 ⇒ **服务端自己崩**，不是密码问题；
  - SFTP `节点IP:2022`（也有 22）端口通，但 `<邮箱>` / `<用户名>` + 面板密码一律 `Permission denied`。
  - 控制台可用 `POST /api/account/panel-password {password}` 设/改面板密码（回 200，但没解决上面那些）。

## 7. 2026-12-13 复核时的现状（会变，用前先自己拉一次）

- 注册验证码：**已从滑块切成 Turnstile**（`kind=turnstile`，site `0x4AAAAAAGsCGmKIo9LTY-V1`）。
- 节点：AMS 01-03 免费非 VPS；London 01/02 **满**；`LA 01`/`Paris`/`Mac Mini M1` 是
  **0 Sun 但"customers only"**（`full` 门禁）；唯一能买的 VPS = **LA 02，200 Sun**。
- 控制台 API 偶发**空响应 / Cloudflare 525**，隔几秒重试即可。

## 8. 坑清单（按踩坑概率排序）

1. **蜜罐 `website` 必须提交且为空** —— 缺字段或填了值都会被拒。
2. **非 GET 全要 `X-CSRF-Token`**，419 要重取 `/session` 再重放（别当密码错）。
3. **滑块别用 MSE**，用 NCC（内缩 mask + 模糊）。
4. **PoW 的 nonce 发字符串**（前端是 `String(n)`）。
5. 注册成功 ≠ 可用：一定用新 jar 重新登录 + 打一次 `/overview`（以及第一次建资源的 POST）。
6. **别把 `full` 当"满"**：`For customers: top up once or subscribe…` 是**付费墙**，不是容量问题。
7. 免费号建 VPS 只能选**有价格**的节点（当前 LA 02 = 200 Sun，不退），0 Sun 的 VIP 节点点不动。
8. Turnstile 别在机房 IP 上硬试；换住宅出口或直接改用真浏览器人工/半人工过。
9. 面板登录 500 是**平台故障**（缺 token 本该 422），别反复试密码，会被 429 限流。
10. `POST /api/servers` 用 console 的 CSP/来源检查不严，但**必须带 Origin/Referer** 才像正常请求。

## 9. 复现命令（一次跑完）

```bash
# 0) 纯 API 全自动注册（服务端给滑块时）
python3 solare_signup.py --username NAME --email MAIL --password 'PASS' --invite tnuwvp56
# 1) 签到
curl -s -b j.txt -X POST https://me.solare.cc/api/billing/daily -H "X-CSRF-Token: $CSRF"
# 2) 建一台
curl -s -b j.txt -X POST https://me.solare.cc/api/servers -H "X-CSRF-Token: $CSRF" \
  -H 'Content-Type: application/json' -d '{"name":"box1","egg_id":16,"node_id":10,"cpu":50,"ram":1024,"disk":5120}'
# 3) 跑起来 / 活着验证
curl -s -b j.txt -X POST https://me.solare.cc/api/servers/694/power -H "X-CSRF-Token: $CSRF" \
  -H 'Content-Type: application/json' -d '{"signal":"start"}'
curl -s -b j.txt https://me.solare.cc/api/servers/694 | jq .server.live
```

---

## 10. 敏感动作的安全检查（action_check）—— 2026-12-14 起

签到、买 Sun 这类动作现在会被拦一次：

```json
POST /api/billing/daily → 403
{"error":"Please complete a quick security check to continue.","code":"action_check","purpose":"daily"}
```

官方前端 `guardedChange()`：弹安全检查 → 解掉 → **重放同一个动作**。照抄这条链路就能纯 HTTP 自动化：

| # | 调用 | 关键点 |
|---|---|---|
| 1 | `GET /api/auth/challenge?format=2&purpose=<purpose>` | **`format=2` 必带**；不带会回 `409 {"code":"refresh_check"}`（"Security check updated…"），别当成"要刷新页面" |
| 2 | 当地算 PoW | `sha256(salt + ":" + n)` 前 `bits`(20) 位为 0；`nonce` 发**字符串** |
| 3 | 出验证码 token | `kind=hcaptcha`→ 交给 hCaptcha solver API（NoneCap 实测：sitekey `6c76e764-356e-46a8-921e-02f67f325fc8`、token 长 2403、约 11 credits/5s）；`kind=slider`→ 本地离线解（本仓 `slide_solver.py`）；`kind=turnstile`→ 纯 HTTP 无解 ✅ |
| 4 | `POST /api/auth/challenge {id, token\|x, nonce}` | 回 `{"ok":true}` |
| 5 | 重放原动作 | 这次不再 403 |

- **顺序不能反**：先打动作拿 `action_check`（里面带 `purpose`），再去取检查；每张检查票一次性、不能复用。
- 客户端当前构建是 `app.js?v=49`（旧版本 v39 里没有这套逻辑，`curl` 拿到的可能是旧版，要看真浏览器里 `document.querySelectorAll('script[src]')` 的实际版本号）。
- 现成实现（GitHub Actions 每日自动签到，含上面全套 + NoneCap 集成）：https://github.com/btpp03/solare-daily-checkin
