# 素材库复刻与持续更新方案

> 基线：`zinan92/park-studio` v0.6.1 的 `bundled_catalog`（2026-12-11 快照）
> 本目录：`material-vault/`，已全量落地，`manifest.json` 为校验凭证

---

## 0. 已完成：全量素材落地

| 项 | 数量 |
|---|---|
| 条目合计 | **2,656** |
| 静态资产 | **1,177 文件 / 65.6 MB** |
| 数据集 | 5 份 JSON / 2.8 MB |

| 数据集 | 条数 | 主来源 | 许可 |
|---|---|---|---|
| `video-cases.json` | 1,922 | guanmo-ai / yihui-dev | **全部 UNSPECIFIED**（仅可引用+跳原帖） |
| `image-styles.json` | 352 | yang0/handraw-style 282 + EvoLinkAI 70 | MIT + 署名 / CC0 |
| `motions.json` | 157 | Vincentwei1021/video-shotcraft | 上游 Apache-2.0，数据未标注 |
| `make.json` | 124 | lemomo-ai 51 + 未标 37 + 仓库不公开 35 | MIT·CC BY / 部分不可商用 |
| `motion-styles.json` | 101 | gongnyang 83 + mg-styles 18 | MIT |

`manifest.json` 记录每份数据集的条数、字节数、sha256、来源分布、许可分布，以及 4 个静态目录的文件数/体积/文件名指纹。复刻后**先核对 manifest**，才能确认"全部素材"确实搬全了。

---

## 1. 关键事实：本地这份已经过期

| 来源 | 本地快照 | 上游当前 | 缺口 |
|---|---|---|---|
| guanmo-ai/awesome-ai-motion | 1,219 条 | README 自报 **2,129 个作品** | **约 -910** |
| yang0/handraw-style | 282 条 | STYLES.md 标 **372 种**（v1.9.13） | **-90** |
| video-shotcraft | 157 张卡 | 2026-12-09 仍在提交 | 未知（需解析目录） |

上游三个仓库的最近提交：guanmo 2026-11-15（`补充49条动效案例`）、handraw 2026-11-27、shotcraft 2026-12-09。**上游活跃，快照必然持续落后。** 这就是需要自动更新的直接原因。

---

## 2. 网络通道实测（2026-12-11，本机）

选方案前必须先看这张表——它直接决定哪些方案在本机能跑。

| 通道 | 状态 | 说明 |
|---|---|---|
| `api.github.com` | ✅ 200 | 未认证 **60 次/小时**；认证后 5,000 |
| `git clone` / `ls-remote` | ❌ | `CONNECT tunnel failed 502` / `Empty reply` |
| `raw.githubusercontent.com` | ❌ 000 | 无响应 |
| `cdn.jsdelivr.net` | ❌ 000 | 主域不通 |
| `fastly/gcore/testingcf.jsdelivr.net` | ✅ 206/200 | fastly **支持真 range**，最省流量 |
| `gitee.com` | ✅ 200 | 可作镜像备选 |

**两个硬结论**：
1. **本机不能 clone 上游仓库** → 任何"git submodule / vendor 原始文件"方案在本机不可行，只能在 CI 侧做。
2. **`contents` API 对 >1 MB 文件不返回内容**（实测 `content: ""`、`encoding: "none"`）。`cases.json` 5.9 MB、`index.json` 3.5 MB 必须走 `git/blobs`（实测 30 KB/s，8 MB 约 4.5 分钟）或 jsDelivr range。

**字段可直映射（好消息）**：上游 `cases.json` 自带中文——`title`/`summary`/`category` 已是中文，与本地 JSON 同源，**不需要翻译层**：

| 上游 `cases.json`（schemaVersion 2） | 本地 `video-cases.json` |
|---|---|
| `title` / `titleEn` | `title` / `en` |
| `summary` / `summaryEn` | `sum` / `sum_en` |
| `category` | `cat` |
| `author` / `handle` | `author` / `author_name` |
| `source` / `url` | `via` / `post` |
| `publishedAt` / `durationSeconds` | `at` / `secs` |
| `prompt` / `cover` | `prompt` / `cover` |
| — | 新增可用：`stage`、`evidenceQuote`、`media`、`videoCount`、`checkedAt`、`status` |

---

## 3. 四个可选方案

### 方案 A：GitHub Actions 定时生产（云端跑，你只读成品）

**适用**：想要"设完就不管"，接受把抓取逻辑放进 GitHub 仓库；项目本身不联网取数。

**实现思路**
1. 建你自己的仓库 `materials-vault`，放 `sync/sync.py` + `data/catalog/*.json`
2. `.github/workflows/sync.yml`：`cron: 0 3 * * 1`（每周一 03:00）
3. 流程：读上次 commit sha → 只处理变更文件 → 各源 `_normalize_*()` 归一 → 校验（schema/去重/许可非空）→ commit 回 `data/catalog/`
4. 你的应用只从自己仓库读，或从 Pages 拉的静态 JSON

**优点**
- CI runner 直连 `raw.githubusercontent.com`，**绕开本机全部网络限制**（这是最大价值）
- 无人值守、有日志、失败有邮件；可加 PR 审核环节
- 天然增量：`checkedAt` 戳 + 上游 sha 比对

**缺点**
- 多一个仓库和 Actions 依赖；抓取逻辑要维护在云上
- 图片资产进 git 会让仓库膨胀（65 MB，且上游还在涨）

**限制**
- 免费额度 2,000 min/月，每周一次 2–3 min 完全够
- **案例类封面/视频不能镜像**（见第 4 节合规），只能存 URL
- 上游 `schemaVersion` 变化时 workflow 会静默产出空数据 → 必须加"条数环比骤降 >20% 则失败"的护栏

---

### 方案 B：本机计划任务（Windows 任务计划 / launchd）

**适用**：数据不想出本机；项目就是本地跑（park-studio 本身就是本地优先）；能接受偶尔因关机漏跑。

**实现思路**
1. `sync/sync.py`：走 `api.github.com`（配 `GITHUB_TOKEN` 到 5,000/h）+ jsDelivr fastly range 拉大文件
2. Windows 任务计划程序：每天 03:00 或开机后触发，`pythonw sync.py --quiet`
3. 产出写回 `material-vault/catalog/`，写 `sync.log`，失败重试 1 次后放弃并记录

**优点**
- 零云依赖；数据全程本地；可直接写进项目目录
- 复用已有的用户级 PATH / 环境变量体系（park-studio 已建好的那套）
- 调试方便，改一行立刻能跑

**缺点**
- 本机网络实测**只能走 API 通道**：5.9 MB 的 `cases.json` 走 blobs API 约 4.5 min/次，走 jsDelivr 需分块 range
- 关机即不跑；网络抖动会漏更

**限制**
- 未配 token 时 60 次/h，7 个源 + 分块 range 很容易打满 → **必须配 `GITHUB_TOKEN`**
- 大文件无 `content` 返回这个坑要自己处理（blobs API 或 range 分块），不能用 `contents`

---

### 方案 C：订阅式差量（生产端 + 消费端分离）

**适用**：你的项目要长期存在、多处部署（本机 + 服务器 + 给他人用），不想每次全量搬 65 MB。

**实现思路**
1. 远端托管一个 `manifest.json`（几十 KB）：每条 `{id, ver, sha, assets[]}`
2. 应用启动/每日首次：拉 manifest → 比对本地 `appliedVersion` → 只下载新增/变更条目
3. 本地 SQLite 存 `appliedVersion` + 条目表；命中则不请求

**优点**
- 消费端开销极小（日常几十 KB）；首次全量后基本只增量
- 天然支持离线：manifest 缓存 + 本地条目可兜底
- 适合多端：本机、服务器共用同一份远端

**缺点**
- **依赖生产端存在**（A 或 B 之一必须先跑起来），否则 manifest 无人更新
- 多一层版本语义设计（条目级 ver 怎么算、删除怎么表达）

**限制**
- manifest 必须有稳定托管（GitHub Pages / 对象存储 / gitee Pages）
- 首次全量仍是 65 MB；断点续传要自己做
- 素材删除/下架要设计 tombstone，否则旧条目永远删不掉

---

### 方案 D：人工 + AI 半自动（按需批量）

**适用**：素材质量/许可要求高；更新频率低（月级）；你愿意花 30 分钟过一遍。

**实现思路**
1. `sync/diff.py`：只输出"上游新增 N 条"清单（id + 原文 + 链接），不写库
2. AI 补中文摘要/分类（**在 park-studio 之外做**——它内部 AI 已按你的要求停用，不要在这条链路上依赖 `run_prompt`）
3. 人工勾选 → `sync/apply.py` 入库，同时写 `provenance`（来源/许可/署名）

**优点**
- 质量最高：中文摘要、分类、许可可逐条核
- 许可风险最低（2459 条 UNSPECIFIED 可人工判"只引用"）
- 无无人值守的隐性错误风险

**缺点**
- 不是自动，靠人触发
- 需要外部 AI 能力配合（会话式或本地模型），有额外成本

**限制**
- 增量大时（首次补 910 条）人工成本高 → 建议首次用脚本批量、后续才人工过
- 依赖人工节奏，容易停更

---

## 4. 四个方案对比

| 维度 | A 云端 CI | B 本机计划任务 | C 订阅差量 | D 人工+AI |
|---|---|---|---|---|
| 无人值守 | ✅ 完全 | ⚠️ 关机不跑 | ✅（依赖生产端） | ❌ |
| 本机网络限制 | **不受影响** | 受限（仅 API 通道） | 只读少量 manifest | 同 B |
| 增量能力 | ✅ sha/时间戳 | ✅ 同 | ✅ 条目级最强 | 手工 |
| 中文质量 | 直取上游中文 | 直取上游中文 | 直取 | **最高（可校）** |
| 许可可控 | 靠自动规则 | 靠自动规则 | 靠 manifest 标记 | **最强** |
| 首次落地成本 | 中（建仓库+workflow） | 低（一个脚本） | 高（生产+消费两端） | 最低 |
| 长期运维 | 低 | 中（本机环境漂移） | 中（两份契约） | 高（靠人） |
| 适合谁 | 长期项目、想省心 | 纯本地、个人用 | 多端/给他人用 | 许可敏感、低频 |

---

## 5. 五个绕不开的难点（换方案也躲不过）

### 5.1 媒体资产策略 —— 受许可硬约束

上游 `THIRD_PARTY.md` 明确：**MIT 只覆盖仓库自身代码/文档；第三方视频、音轨、封面、提示词、品牌素材不在 MIT 内；公开可见不等于授权转载/改作/商用/重新上传。**

因此：

| 类别 | 能不能镜像进你的库 | 正确做法 |
|---|---|---|
| `video-cases` 1,922 条 | ❌ 不能 | 只存原帖 URL + 你自己的中文摘要 + 署名，点击跳原帖 |
| `image-styles`（handraw 282） | ⚠️ MIT + **署名要求** | 可镜像，但必须保留作者署名与仓库链接 |
| `motion` / `make-previews` | ✅ 大部分可 | 逐条看 `lic`；35 条「仓库不公开」+ 37 条「没写许可」不可商用 |

**结论**：65.6 MB 里真正能自由分发的只有风格图与动效预览那一部分。案例类靠"外链 + 摘要"就够，反而零体积、零风险。

### 5.2 中文可得性不一致

| 源 | 中文情况 | 处理 |
|---|---|---|
| guanmo `cases.json` | ✅ 自带 `title`/`summary`/`category` 中文 | 直取 |
| handraw `STYLES.md` | ✅ 纯中文（另有 `STYLES_en.md`） | 解析 Markdown 表格 |
| video-shotcraft | ⚠️ 混杂（有 `README_CN`） | 按需取中文列 |
| gongnyang `index.json` | ❌ 只有 `ko` + `en` | **必须翻译**，否则此项只能留英文 |
| EvoLinkAI | ❌ 英文 | 同上 |

自动更新时要把"无中文"标成 `zh_missing: true`，UI 回落原文，别硬塞机翻。

### 5.3 上游 schema 漂移

`cases.json` 已是 `schemaVersion: 2`，字段名与本地旧 schema 不同（`titleEn` vs `en`）。**每次同步必须校验 `schemaVersion`，不认识就停下报错**，不能静默产出空库。

### 5.4 图片文件名约定

本地约定是**文件名 = 条目 id**（`_find_asset` 按 `.webp/.jpg/.png` 优先级探测），上游是 `styles/<编号>.webp`。同步脚本要做 id ↔ 上游文件名的映射表，否则新条目全部缺图。

### 5.5 许可字段当前没进 API

`materials.py` 归一后的 12 字段**不含 `lic`**，UI 看不到署名与许可。复刻时建议在 schema 里加 `source{repo,url,author,license,attributionRequired}`，详情页强制展示——**这是对外分发前的阻断项**。

---

## 6. 推荐组合

> **生产端 A + 消费端 C + 质量闸门 D**

- **A 生产**：GitHub Actions 每周生成统一 schema 快照（绕开本机网络，无人值守）
- **C 消费**：应用只读 manifest 做条目级增量（多端友好，日常零开销）
- **D 闸门**：许可/署名有变更或新增量 >50 条时，CI 开 PR 由你过一眼再合并

不想开 GitHub 仓库的最简路径：**B + C-轻量**（本机每天跑一次，写出 manifest 供应用读），功能等价，代价是本机网络慢、关机漏跑。

**不建议**：`git submodule` 直接跟上游——本机 clone 不通，且要在运行时解析 3 种异构格式（md 表格 / 5.9 MB json / 目录树），上游一改结构就崩。

---

## 7. 若选 A，需要交付的文件

```
materials-vault/
├── sync/
│   ├── sources/           # 每源一个适配器
│   │   ├── guanmo_cases.py        # cases.json → video-cases
│   │   ├── handraw_styles.py      # STYLES.md → image-styles
│   │   ├── shotcraft_shots.py     # references/ 目录树 → motions
│   │   ├── gongnyang_index.py     # index.json → motion-styles（含 zh_missing）
│   │   ├── evo_image.py           # → image-styles
│   │   └── lemomo_make.py         # styles/<slug> → make
│   ├── normalize.py       # 统一 schema + 字段映射 + 校验
│   ├── manifest.py        # 生成/比对 manifest（条目级 ver/sha）
│   └── sync.py            # 编排：拉取 → 归一 → 校验 → 落盘
├── data/catalog/          # 产出（当前 5 份 JSON）
├── data/static/           # 仅镜像可分发资产（风格图/动效预览）
├── .github/workflows/sync.yml
└── manifest.json          # 校验凭证（已有）
```

护栏必须包含 4 条：
1. `schemaVersion` 不认识 → 失败退出
2. 条数环比下降 >20% → 失败退出
3. 许可为 UNSPECIFIED 的条目 → 打标不进"可商用"池
4. 单条缺 `id` 或 `title` → 跳过并计数，超阈值告警

---

## 8. 实现状态（ACD 已落地）

```
material-vault/
├── sync/
│   ├── net.py           通道层：contents → jsDelivr range → git/blobs 三级回退 + sha 缓存
│   ├── schema.py        统一 schema、四条护栏、按 id 合并
│   ├── manifest.py      条目级 hash 的 manifest 生成与差量
│   ├── sync.py          编排 CLI（--check / --review / --accept / --dry-run / --all）
│   └── sources/
│       ├── handraw.py   ✅ 已实跑
│       └── guanmo.py    ✅ 映射完成（schemaVersion 2 硬校验）
├── client/pull.py       C 端消费：manifest 比对 + 资产增量 + 内容校验
├── .github/workflows/sync.yml   A 端：每周一 03:00，有待审条目就开 PR
├── staging/             D 闸门产出：pending-*.json + REVIEW-*.md
└── reports/             每次同步的结构化报告
```

| 命令 | 作用 |
|---|---|
| `python -m sync.sync --check --source handraw` | 只查上游 sha，零下载 |
| `python -m sync.sync --source handraw --review` | 新增条目进 staging，catalog 不动（**D 闸门**） |
| `python -m sync.sync --accept handraw` | 补齐 `name` 后合入 catalog |
| `python -m sync.sync --all --manifest` | A 端 CI 用，全量同步 + 重建 manifest |
| `python -m client.pull --base <URL> --vault .` | C 端拉差量 |

### 实跑记录（2026-12-12 00:00–00:22）

**已经真的跑起来了，不是样例。**

| 数据集 | 同步前 | 同步后 | 变化 |
|---|---|---|---|
| `video-cases` | 1,922 | **2,470** | +548（全部自带中文标题与摘要，0 条需人工） |
| `image-styles` | 352 | **443** | +91（上游 372 种全量补齐） |
| `motion-styles` / `motions` / `make` | 101 / 157 / 124 | 不变 | 适配器待写 |
| **合计** | 2,656 | **3,295** | **+639** |

过程与机制验证：
- `handraw`：上游 372 条全解析，9 个分类的解析条数与章节自报**逐一相等**，本地 282 条全部被上游覆盖（`上游缺本地有 = 0`）。先走 `--review` 进 staging，补完 91 个中文名后 `--accept` 合入——**D 闸门全程拦住了未经审核的写入**。
- `guanmo`：上游 `cases.json` 5.9 MB，jsDelivr 分块 3 分 29 秒拉完，`schemaVersion` 校验通过，解析 **2,129 条**（与上游 README 自报完全一致），与本地交集 1,581 条、新增 548 条。
- 增量生效：第二次同步命中 sha 缓存，**零下载**。
- C 端客户端三次实测：首拉全量 63.9 MB → 第二次 **0 流量全 skip** → 第三次只下 **2 个变更文件（0.1 MB）**。

### 三条实测结论（会影响你的预期）

1. **21 条上游没写核心特征**（`hd-fc-001/032/033`、`hd-fe-062/064/067` 等）。这些条目 `sum` 回落为「英文名（上游未提供特征描述）」、`prompt` 回落为参考来源，`needsReview` 多记一项 `sum`。
2. **本地 282 条里有 119 条 `sum` 被原作者改写过**，不是简单截取首段。例：`hd-fa-007` 上游特征「狂躁钢笔、断裂墨线、细长人体…」→ 本地「狂乱的断裂墨线画细长人体，动作和五官都很夸张。」机械截取只能覆盖 163 条。**新增条目的文风会与旧的略有差异**——要统一就靠 D 闸门润色，不接受就直接入库。
3. **id 用分类内编号，不是 `(#NNN)` 全局序号**。`FA-036` 的全局序号是 `#229`，本地 id 是 `hd-fa-036`。写映射时踩过这个坑。
4. **本机直连 `git clone` 与 `raw.githubusercontent` 完全不通**（502 / 000）。这不是配置问题，是网络事实——所以 A 端 CI 不是"更优雅的选择"，而是**大文件同步的唯一可靠通道**。若只用 B 端（本机计划任务），每次都要靠 jsDelivr 分块，5.9 MB 要 3.5 分钟且中途易断（实测失败过一次，11 分钟白跑）。

### C 端传输粒度的真实限制

数据集是**单文件 JSON**，所以传输粒度只能是整文件；条目级 hash 的作用是「判断要不要拉这份文件」+「哪些条目是新的」（供 UI 标"新增"），**做不到只传新增条目**。资产是独立文件，才真正做到条目级增量。别指望改 manifest 设计能绕过这点——除非拆成一条一文件（那样 2,470 个 HTTP 请求更糟）。

### 还没做的

| 项 | 状态 | 原因 |
|---|---|---|
| ~~`shotcraft` / `gongnyang` / `evo` / `lemomo` 四个适配器~~ | **已完成（2026-12-12）** | 见下方「四源适配器落地」 |
| 资产镜像 | 不计划 | 见 5.1，案例封面不可分发；风格图本身上游也不提供（`static/styles` 里全是 `gi-` 条目，handraw 的 `hd-` 条目本来就没图） |
| `guanmo` 里 1,581 条"变更"的逐条确认 | 建议抽查 | 差异大多是上游真实更新（补了时长/封面/prompt、改写标题分类），少数是 `via` 保源逻辑 |

### 四源适配器落地（2026-12-12）

四个源全部实现，上游结构逐个探明后的解析规则：

| 源 | 上游形状 | 解析产物 | 入库策略 |
|---|---|---|---|
| `shotcraft` | `references/shots/{10 类}/*.md`，YAML frontmatter 五字段 | **124 卡**（`id = name`） | 0 新增 / 124 更新 |
| `gongnyang` | `index.json` 3.4MB，`effects[637]` 带 `render` 标记 | **128 条**（只收 `render=done`，`id = aim-{slug}`） | 45 待审 |
| `evo` | `cases/{7 类}.md` + `_zh-CN.md` 中译 | **758 条**（`id = gi-{N:03d}-{slug(英文标题)}`） | 595 待审（本地 70 / 上游 758 是精选制） |
| `lemomo` | `styles/{99 个}/*/style.json` | **99 条**（`id = lemo-{slug}`） | 48 待审 |

三个关键坑（都已绕过）：

1. **`evo` 的 Case 编号是分类内序号，不是全局唯一**。同一个 `Case 5` 在 7 个文件里各有一条。所以 `id` 必须带标题 slug，且不能用编号做跨文件匹配。
2. **`evo` 的英文版与中文版条数不同步**（966 vs 884），且中文版标题已中文化。解法：以英文文件为准取编号/标题/prompt，用 `(分类, Case号)` 到中文文件里取 `name`，命中率 103/758，其余交闸门。
3. **`evo` 的 prompt 代码块前插了 `<!-- Case N: 标题 -->` 版权注释**，导致第一个代码块是空的。解法：遍历块内全部代码块取最长者，再剥注释。

配套改造：

- `net.py` 新增 **raw 通道**（`raw_text` / `fetch_many` / `tree` / `head_sha`）。`raw.githubusercontent` 在 12-12 恢复 200，不消耗 API 配额。配额耗尽时 `tree` 自动回退到 codeload tarball 流式读文件名，`fetch_text` 自动回退 raw。
- `sync.py` 支持多文件适配器（`collect()` 协议），并新增 **D 闸门默认开启**：新增条目不再直接写 `catalog`，而是进 `staging/pending-*.json` + `REVIEW-*.md`；已有条目的更新直推 main。
- `motions` 数据集原本无 `id` 字段，按 `name` 回填（157 条 name 唯一），否则每次同步都会把全部条目当新增。
- `_keep` 机制：适配器声明哪些字段「以本地人工值为准」（中文名 / 中文摘要 / mp4 资产 / 人工筛选的 refs），上游空值或外语值不会覆盖。

### 你需要做的两件事

1. **建一个 GitHub 仓库**（把 `material-vault/` 推上去），加 secret `MATERIALS_GH_TOKEN`（PAT，`public_repo` 即可把配额从 60/h 提到 5000/h）。`sync.yml` 已就位，每周一 03:00 自动跑。**catalog 更新直推 main，待审条目单独开 PR**（已有待审 PR 时不再重复开）。
2. **审待审清单**：当前 `staging/` 有 3 份 —— `image-styles` 595 条、`motion-styles` 45 条、`make` 48 条。可①手工起名，②让我在一次会话里批量生成后 `--accept`（这 91 条就是这么补的），③`--force` 直接用英文名占位。


