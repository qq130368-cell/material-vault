# material-vault

视觉素材库镜像与自动同步。聚合多个设计素材站的结构化目录 + 静态资产，按条目级 hash 做差量更新，上游变更经人工闸门审核后才合入 main。

## 目录

| 路径 | 作用 |
| --- | --- |
| `catalog/` | 5 份结构化目录 JSON（image-styles / motion-styles / motions / make / video-cases） |
| `static/` | 素材静态资产，文件名 = 条目 id |
| `manifest.json` | 全量索引：每条目 sha256 + 来源 + 许可，客户端据此做增量拉取 |
| `sync/` | 同步引擎：源适配器、schema 护栏、manifest 生成、CLI |
| `client/` | 客户端拉取（比对 manifest → 只下变化资产） |
| `staging/` | 待人工审核清单 |
| `reports/` | 每轮同步报告 |
| `.github/workflows/sync.yml` | 每周一 03:00 UTC 自动同步 |

## 自动更新流程（A+C+D）

1. **A 云端 CI** — GitHub Actions 定时跑 `sync/sync.py --all`，拉取上游最新数据
2. **人工闸门** — 有变更时开 PR，需人工 `--accept` 后合并；无变更则直推 main
3. **C 客户端差量** — `client/pull.py` 比对 manifest，只下载 sha 变化的资产

## 本地使用

```bash
python sync/sync.py --check          # 只检查上游是否有更新
python sync/sync.py --all --dry-run  # 演练，不落盘
python sync/sync.py --all            # 全量同步（写入 staging 待审）
python sync/sync.py --accept <id>    # 人工审核通过，合入 catalog
python sync/sync.py --manifest       # 重建 manifest.json
```

## 配置

| 变量 | 用途 |
| --- | --- |
| `MATERIALS_GH_TOKEN` | GitHub Actions 内用 PAT 调 API（未认证 60 次/h → 认证 5000 次/h） |

## 许可

各素材条目保留其原始来源与许可信息，见 `manifest.json` 每条的 `via` / `license` 字段。转载前请核对上游许可。
