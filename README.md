# Gensokyo-NewQQ-Test-plugins

Gensokyo-NewQQ的CQ码与API测试插件（基于Nonebot2）

## 关联项目

[Gensokyo-NewQQ](https://github.com/Te-River/Gensokyo-NewQQ) —— 每个标准/扩展 CQ 码与扩展 API 都有对应测试插件。

## 一键全量测试：CQ-all_test

| 项目 | 说明 |
| --- | --- |
| 触发命令 | `alltest` / `完全测试`（**不是** `自动测试`——旧版插件 docstring 写错过，发「自动测试」不会有任何反应；2026-11-27a 已改正 docstring） |
| 权限 | 仅 SUPERUSERS（`.env` 里的 `SUPERUSERS=["QQ号"]`） |
| 场景 | 群聊 / 私聊均可触发，无需 @ |
| 覆盖 | 42 项：安全 8 + 需谨慎 4 + 群聊扩展 6 + 高风险 2 + 新增 API 9 + 新增 CQ 6 + 新增事件 4 + 破坏性跳过 3 |
| 产出 | 结束时回一条汇总报告（✅/⏭️/❌/⚠️ 环境受限 + 分组明细 + 编码/载荷自检 + 载荷指纹） |
| Phase 2 项 | 群公告 / suggest_prompt / @全体 / 单聊卡片 / 撤回幂等与 4 个新事件观测，依赖主仓 PR #77（未合并）构建；旧构建下相关项 ❌/⚠️ 属预期（报告明细已标注）；部分新增项在旧构建下可能显示 ✅（回执不反映渲染/下发），以人工与联调确认为准 |
| 自检 | 启动消息与报告头都打印「编码 / 载荷自检」：文件编码、emoji 探针、载荷指纹 —— 一眼分辨是不是旧/被转码的副本（见第 5 节） |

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

- 触发后，启动消息与报告头都会打印（sha1 是**文件**指纹，payload_sha1 是**载荷形态**指纹）：

  ```
  载荷: 2026-12-26c sha1=<10位> <插件文件的绝对路径>
  载荷指纹: rev=2026-12-26c file_sha1=<10位> payload_sha1=<10位>
  ```

- 与仓库核对（任一不符 = 旧载荷或加载了别的副本）：

  ```powershell
  git -C <本仓路径> rev-parse --short HEAD
  (Get-FileHash <本仓路径>\CQ-all_test\__init__.py -Algorithm SHA1).Hash.ToLower().Substring(0, 10)
  ```

- 为什么要两个指纹：文件被转码/重存会改 `file_sha1` 但不动载荷；反过来改了载荷，
  两个都会变。`payload_sha1` 由 stream/input_notify/card/group_info/文件 URL 这几条
  关键载荷的形态拼出来，所以「载荷改了没生效」也一眼看得出来。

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

### 5. 编码自检：一眼看出「旧副本 / 被转码副本」

2026-11-27 00:26 的真机报告长这样：

```
总计: 32 | ? 26 | ?? 3 | ? 0
```

emoji 被**逐字符替换成 `?`**（中文完好），而且**没有 ⚠️ 环境受限 栏、没有载荷指纹行**。
两条结论同时成立：那份插件是旧版（连 11-25 加的 ⚠️ 栏都没有），并且被 GBK/CP936 转过码
（一个 emoji 3~4 字节，落到 GBK 里没有对应字符，每个字节都变成 `?`）。
从那以后，插件在**启动消息**和**报告头**都打「编码 / 载荷自检」：

```
--- 🔎 编码 / 载荷自检 ---
文件: C:\path\plugins\CQ-all_test\__init__.py
编码: utf-8（无 BOM） | 严格 UTF-8 解码: 通过 | 换行: CRLF | 大小: 58633 B
Python: 3.12.10 | 默认编码: utf-8 | stdio: utf-8
emoji 探针: ✅ ⏭️ ❌ ⚠️ → 完整 ✔（源码 全中 / 内存 4/4）
载荷指纹: rev=2026-12-26c file_sha1=9821c4d90e payload_sha1=9e60fcc184
stream 载荷: [CQ:stream,type:start,qq:<虚拟号>]（冒号语法，start 必须带 qq；旧形态 type=…,data=… 两侧都不认）
同目录扫描: 48 个 .py，非 UTF-8 / 带 BOM: 0
结论: ✅ 部署副本正常（编码与载荷指纹都与本仓最新文件一致）
```

判据与后果：

| 自检项 | 含义 | 异常时的表现 |
| --- | --- | --- |
| 编码 / 严格 UTF-8 解码 | 源文件字节是不是规范 UTF-8（无 BOM） | 报告最前面挂「⚠️⚠️ 部署副本告警」并列出问题 |
| emoji 探针（源码 + 内存两路） | ✅⏭️❌⚠️ 在源码字节里、在内存常量里是否都在 | 内存那路掉了 = 正在跑的就是 `?` 版本，报告标「这份报告不能当回归结论」 |
| 载荷指纹 `payload_sha1` | stream/input_notify/card/group_info/文件 URL 的形态摘要 | 与仓库不一致 = 旧载荷 |
| 同目录扫描 | 顺带体检同级插件 `.py` 的编码 | 逐个列出非 UTF-8 / 带 BOM 的文件 |

另外，报告文本在返回前还会自检一遍：如果统计行里连 ✅⏭️❌⚠️ 都找不到（链路上还有别的地方
在转码），就在报告最前面额外加一条告警。

想单独体检整个仓（不必等机器人跑）：

```powershell
python tools/check_encoding.py          # 只体检，退出码 0 = 全部 UTF-8 无 BOM
python tools/check_encoding.py --fix    # 就地转成 UTF-8 无 BOM（默认留 .bak 备份）
```

`--fix` 只能救「非 UTF-8 / 带 BOM」；如果 emoji 已经被 `?` 替换掉，信息已丢失，
只能重新检出文件（脚本会直接说明并跳过）。

---

## CQ-all_test 报告图例说明（2026-11-25 修复）

### 计数一律按状态前缀判定

状态串是「固定前缀 + 可选原因」的形态，例如 `✅ 通过（event 无 message_id）`、
`❌ 失败: ActionFailed(Bot 1400: 参数校验失败)`。旧实现用 `== "✅ 通过"` / `== "❌ 失败"` 做等值比较，
带原因的状态串两边都不匹配，于是出现真实报告 `总计: 32 | ✅ 27 | ⏭️ 3 | ❌ 0` ——
27+3+0=30 ≠ 32，**2 条被静默吞掉**。现改为 `startswith` 前缀判定，并输出核对行：

```
总计: 32 | ✅ 24 | ⏭️ 3 | ❌ 0 | ⚠️ 环境受限 5
核对: ✅24+⏭️3+❌0+⚠️5 = 32 / 总计 32 → 一致 ✔
图例: ✅=通过 ⏭️=跳过 ❌=疑似回归失败（需排查） ⚠️=环境受限（上游错误码/本机缺依赖/外部 URL 不可达，不计入回归失败）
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

## `[CQ:stream]` 用例载荷形态（2026-11-27 纠正）

2026-11-27 00:26 的实机报告里，聊天窗口出现了一行字面量：

```
[CQ:stream,type=start,data={"content":"流式消息开始测试"}]
```

原因是**这个载荷形态两侧实现都不认**：

| 侧 | 取证 | 认的形态 |
| --- | --- | --- |
| Go | `handlers/cqcode.go:41` `streamPattern = \[CQ:stream,type:(\w+),qq:(\d+)\]`；`handlers/cqcode_pipeline.go:157` 只取 type/qq | `[CQ:stream,type:start,qq:12345]` |
| Rust | `crates/gensokyo-protocol/src/outbound.rs:1533` `stream_from_segment`：只取 `type`/`qq`，`qq` 必须纯数字 | 同上 |

所以插件载荷已改成合法形态（冒号分隔，**start 必须带 qq** —— Go 拿 qq 当 `streamCache` 的键）：

```
[CQ:stream,type:start,qq=<触发者虚拟号>]私聊流式消息测试
```

同时这三条断言从「回执成功」升级为：

1. **载荷形态本地合法** —— 用 `STREAM_CQ_RE` 校验；形态一退化（又写成 `type=…,data={…}`）直接 ❌，
   不用等用户在聊天窗口里看见那行字；
2. **回执成功** —— `retcode=0` / `status=ok`；
3. **回执里没有字面量 `[CQ:stream`** —— 服务端没认这条码时会把整段当正文发出，此时回执照样
   `retcode=0`，只断言「回执成功」就会被 ✅ 掩盖，所以必须查字面量。

人工确认方法：服务端日志应出现 `[CQ:stream] 首片发送成功, stream_msg_id=…`；
若回执 `message_id=0`，说明 SSE 上游没返回 id（Go 的降级路径），去看日志里的
`[CQ:stream] 首片发送失败`。

```text
用例名: 私聊流式消息 type=start
明细:   载荷: [CQ:stream,type:start,qq=10001]（start 必须带 qq）
        | 断言: 载荷合法 + 回执成功 + 回执无字面量 [CQ:stream
        | 回执: {"retcode":0,"status":"ok","data":{"message_id":…}}
        | 确认方法: 日志应有「[CQ:stream] 首片发送成功」
```

---

## 其余插件

各插件目录独立，触发词见对应 Gensokyo-NewQQ 文档页头部的「🧪 测试插件」链接。
