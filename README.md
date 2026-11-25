# Gensokyo-NewQQ-Test-plugins

Gensokyo-NewQQ的CQ码与API测试插件（基于Nonebot2）

## 关联项目

[Gensokyo-NewQQ](https://github.com/Te-River/Gensokyo-NewQQ) —— 每个标准/扩展 CQ 码与扩展 API 都有对应测试插件。

## 一键全量测试：CQ-all_test

| 项目 | 说明 |
| --- | --- |
| 触发命令 | `alltest` / `完全测试`（**不是** `自动测试`——旧版插件 docstring 写错过，发「自动测试」不会有任何反应） |
| 权限 | 仅 SUPERUSERS（`.env` 里的 `SUPERUSERS=["QQ号"]`） |
| 场景 | 群聊 / 私聊均可触发，无需 @ |
| 覆盖 | 32 项：安全 8 + 需谨慎 4 + 群聊扩展 6 + 高风险 2 + 新增 API 5 + 新增 CQ 4 + 破坏性跳过 3 |
| 产出 | 结束时回一条汇总报告（✅/⏭️/❌/⚠️ 环境受限 + 分组明细 + 载荷指纹） |

---

## 部署：让插件真的跑起来（必读）

### 1. 插件目录必须被 nonebot 实际加载

- nonebot 只加载**插件加载目录**下的包：`bot.py` 中的 `nonebot.load_plugins("src/plugins")`，或
  `pyproject.toml` 的 `[tool.nonebot] plugins = ["..."]`。把整个 `CQ-all_test` 目录（含 `__init__.py`）
  放进该目录，目录名保持与本仓一致（**带连字符**）。
- 判据：启动日志出现 `Succeeded to load plugin "CQ-all_test"`。没这一行就说明根本没加载，
  发 `alltest` 也不会有反应。
- 常见坑：只拷了 `__init__.py` 没建目录 / 目录名改成了 `CQ_all_test` / 配置里漏加插件名。

### 2. 改完必须重载或重启，否则仍跑旧载荷

- nonebot2 **不会**监视已加载插件文件的变更：`git pull`、手改文件之后不重载，进程里跑的还是内存里的旧模块。
- 重载方式（任选其一）：聊天发 `nonebot reload`（需 reloader 插件）；nonebot CLI 交互里按 `r`；
  直接结束进程重新 `nb run`。
- 2026-11-25 真机就踩了这个坑：日志里 card 带畸形键 `" thumbnail"`、input_notify 带正文尾巴、
  文件 URL 还是 `example.com` —— 全是修复**之前**的旧载荷，白跑一轮。

### 3. 30 秒确认「bot 到底在跑哪份文件」

- 触发后，启动消息与报告头都会打印一行：

  ```
  载荷: 2026-11-25c sha1=<10位> <插件文件的绝对路径>
  ```

- 与仓库核对（任一不符 = 旧载荷或加载了别的副本）：

  ```powershell
  git -C <本仓路径> rev-parse --short HEAD
  (Get-FileHash <本仓路径>\CQ-all_test\__init__.py -Algorithm SHA1).Hash.ToLower().Substring(0, 10)
  ```

### 4. 排查重复副本（同一台机器不要有两份 CQ-all_test）

- 一个人容易踩的坑：机器人运行目录里放了一份，git 工作副本是另一份；你改的是工作副本，
  nonebot 加载的是运行目录那份 —— 表现就是「改了完全没效果」。
- 找同名插件目录（按根目录定向扫，比 `dir /s` 全盘扫快且不会被目录联接卡死）：

  ```powershell
  foreach ($d in 'C:\Dev','C:\Users','C:\ProgramData') {
    Get-ChildItem -LiteralPath $d -Directory -Recurse -Force -ErrorAction SilentlyContinue |
      Where-Object { $_.Name -in @('CQ-all_test','Gensokyo-NewQQ-Test-plugins') } |
      ForEach-Object { $_.FullName }
  }
  ```

- **本机排查结论（2026-11-25）**：

  | 检查 | 结果 |
  | --- | --- |
  | 磁盘 | 只有 `C:`，**`D:` 不存在**（`D:\Nonebot` 无从谈起） |
  | `C:\Dev`（Amia / Gsk / MizukiSync / pjsk / rust-target） | 命中 `CQ-all_test` 仅本仓 `C:\Dev\Gsk\Gensokyo-NewQQ-Test-plugins\CQ-all_test` |
  | `C:\Amia`、`C:\inetpub`、`C:\ProgramData` | 无命中 |
  | 桌面 / 文档 / 下载 | 无命中 |
  | nonebot 运行环境 | 本机默认 Python 3.12 与 3 个 venv **均未安装 nonebot** |

  → 结论：**本机没有第二份 CQ-all_test 副本需要同步**。反过来说，11-25 那次跑出旧载荷的
  nonebot 实例并不在本机（本机连 nonebot 都没装），它跑在另一台机器/另一个环境上：
  要让修复生效，必须把本仓更新（`git pull` 或拷贝 `CQ-all_test`）同步到**那台**机器，
  再按第 2 节重载/重启，并用第 3 节的载荷 sha1 复核。

---

## CQ-all_test 报告口径（2026-11-25 修复）

### 计数一律按状态前缀判定

状态串是「固定前缀 + 可选原因」的形态，例如 `✅ 通过（event 无 message_id）`、
`❌ 失败: ActionFailed(Bot 1400: 参数校验失败)`。旧实现用 `== "✅ 通过"` / `== "❌ 失败"` 做等值比较，
带原因的状态串两边都不匹配，于是出现真实报告 `总计: 32 | ✅ 27 | ⏭️ 3 | ❌ 0` ——
27+3+0=30 ≠ 32，**2 条被静默吞掉**。现改为 `startswith` 前缀判定，并输出核对行：

```
总计: 32 | ✅ 24 | ⏭️ 3 | ❌ 0 | ⚠️ 环境受限 5
核对: ✅24+⏭️3+❌0+⚠️5 = 32 / 总计 32 → 一致 ✔
口径: ✅=通过 ⏭️=跳过 ❌=疑似回归失败（需排查） ⚠️=环境受限（上游错误码/本机缺依赖/外部 URL 不可达，不计入回归失败）
```

恒等式 `✅ + ⏭️ + ❌ + ⚠️ == 总计` 必须成立；不成立会直接在报告里打出 `不一致 ✘`。

### 「环境受限」单列，不计入 ❌

以下失败属于上游/本机限制，已被单独归入 ⚠️ 并在专段列出原因，避免误判为回归：

| 原因 | 触发用例 |
| --- | --- |
| `40034122` 召回消息超出可召回时间区间 | send_private_msg_wakeup 文件 key |
| `40034138` 引用消息越权 / 跨会话 | [CQ:reply] 段模式无重复、私聊图文混合 |
| `11253` 应用无该接口访问权限（bot 未内邀） | get_group_member_blacklist、get_panel_list |
| 本机缺 ffmpeg / pts（silk 编解码不可用）或 `data/voice/voice.mp3` 缺失 | 消息段模式 record |
| 外部 URL 不可直链下载（404 / 下载失败 / 超时） | 文件类用例（安全#8、群聊扩展#4）、video |

判定来源：用例显式声明的 `env_hint`，或对状态/明细文本的关键字自动识别（见 `ENV_LIMIT_RULES`）。
⚠️ 项仍会打印原始错误文本，人工复核一眼可见。

### 文件类用例的 URL 必须是真能直连的资源

`TEST_FILE_URL` 两代都是假失败来源：

1. 原始 `https://example.com/test.txt` —— 占位地址，必然 404 / QQ 侧「富媒体文件下载失败」；
2. 上一版改成 `raw.githubusercontent.com` 的 readme.md —— 本机实测 HEAD 20s 超时（该域名国内容易不可达）。

现默认 `https://www.qq.com/robots.txt`（text/plain、73 B、腾讯自有域名，本机实测 200），
文件名 `gensokyo-test.txt`；备选 `https://www.baidu.com/robots.txt`（2814 B）、
`https://www.bing.com/robots.txt`（2676 B）。要换内网/自建直链，用 `.env`：

```dotenv
GENSOKYO_TEST_FILE_URL=https://your.host/test.txt
```

---

## 其余插件

各插件目录独立，触发词见对应 Gensokyo-NewQQ 文档页头部的「🧪 测试插件」链接。
