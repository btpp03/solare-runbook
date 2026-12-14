# Solare (me.solare.cc) 注册 / 建机 Runbook

免费 Pterodactyl 游戏服 + KVM VPS 平台 **Solare** 的注册与建机全流程，写给其他 agent 直接照做。

| 文件 | 说明 |
|---|---|
| [`RUNBOOK.md`](RUNBOOK.md) | 主文档：接口契约、两代验证码解法、建实例、EULA 一键修、坑清单（9 节） |
| [`solare_signup.py`](solare_signup.py) | 纯标准库注册脚本（零依赖）：最小 PNG 解码器 + 滑块 NCC 解法 + PoW；Turnstile 分支喂 token |

要点速览：
- 控制台是纯 JSON API 的 SPA，注册可以不用浏览器（`/api/session` 取 CSRF，非 GET 带 `X-CSRF-Token`，419 重取会话重放）。
- 注册验证码有两代：`kind=slide`（自研拼图，**NCC 可离线解**；MSE 会被背景噪点骗偏约 50px）与 `kind=turnstile`（2026-12-13 起默认，**机房出口拿不到 token**，需住宅出口/非自动化指纹浏览器）。
- `POST /api/auth/register` 的 `website` 是蜜罐字段，必须提交且为空。
- 建机后 MC 首启必因缺 EULA 立刻 offline，唯一对策是 `POST /api/support/fix {server_id, action:"eula"}`（控制台没有文件管理器/SFTP）。
- 平台在快速变化（节点、验证码、面板都在改），**用前先自己拉一次 `/api/options` 与 `/api/billing`**。

实测：2026-12-11 注册并建实例跑通；2026-12-13 复核（记录在 RUNBOOK §7）。
