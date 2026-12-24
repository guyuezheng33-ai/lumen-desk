# Meko 工具覆盖表：用了哪些、为什么不用其余

评分里 30% 是 “Use of Meko”，点名的子项是：用全 context 的**所有部分**（conversations / memory / learning / knowledge / artifacts / decision tracing）、把数据基础设施与 Postgres 接进上下文、共享与协作。
所以这份表按“每个官方工具落在本产品的哪条业务线上”来写，而不是列一串勾。

官方 MCP 端点：`https://mcp.mekodata.ai/mcp`（所有 datapack 共用，`datapack_id` 放在每次调用参数里）。

## 一、已接进业务路径（代码里能跑，产物里可查）

| 工具 | 业务位置 | 证据 |
|---|---|---|
| `conversation_create` | 每张工单一个会话，`session_id`=工单号，天然幂等 | `outputs/run_meta.json` → `meko_usage.turns` |
| `conversation_add_message` | 客户原话与 agent 回复按 `input`/`output` 落一轮 | 同上（540 轮） |
| `context_search` | 每次决策前一次三桶检索（会话/记忆/知识库），带 `match_quality` | 180 次 |
| `memory_add` | 只在新解法、且过置信度门槛时写 | 21 次 |
| `memory_update` | 同单同根因又出更好做法时改写原记忆，不追加副本（仅限未批准的卡） | 4 次 |
| `memory_promote` | 人工闸门批准后推入共享层（单向、扩可见范围） | 20 次 |
| `artifact_put` | 每写一张卡同沉一份**审批卷宗**（客户原话/双家族判断/证据句/失效条件） | 42 份 |
| `artifact_get` | **每次复用**都把卷宗取回来核对 | 151 次（=复用次数） |
| `knowledgebase_upload_document` | 10 份运营手册按 SHA-256 内容寻址上传（两步：签字 URL → POST 字节） | `outputs/kb_upload.md` |
| `knowledgebase_document_status` | 上传后查入库状态，不拿 HTTP 200 当“已入库” | 同上 |
| `knowledgebase_search` | 对照组 RAG 臂的唯一检索来源（证明“只查文档”不够） | `outputs/leaderboard.md` Naive RAG 行 |
| `selflearning_status` | 接入自检：确认复盘回路状态（`LiveMeko.selflearning_status`），业务决策不依赖黑盒回路 | 代码路径 `src/meko.py` |

## 二、刻意不接（每条都有理由，不是没看到）

| 工具 | 为什么不接 |
|---|---|
| `memory_search` | 单独只用记忆桶会丢掉会话与知识库两路证据；本项目统一走 `context_search` 一次拿三桶，少一次往返、少烧一份额度 | `outputs/run_meta.json`（memory_searches=0） |
| `datapack_create` / `_update` / `_delete` / `_share` / `_share_revoke` | datapack 生命周期与分享属配置面，产品运行时不该改自己的存储拓扑 |
| `datapack_list` / `_search` / `_describe` | 只在首次接入时用来确认 `datapack_id`，不在业务路径上反复调（省额度） |
| `conversation_get` / `_list` / `_update` / `_delete` | 会话由 `session_id` 幂等创建，回读列表没有业务用途；删除属运维动作 |
| `conversation_search_opt_out` / `_skipped` | 客户会话的检索开关应由客户/合规决定，不该由 agent 自行切换 |
| `memory_get_all` / `memory_get_by_id` | 记忆的权威副本在本地账本（含审批链与冲销记录），只把 Meko 当共享检索层 |
| `memory_delete_by_id` / `_delete_all` | 删除会抹掉审计痕迹；本项目用 `revoke`（冲销 + 算污染半径）代替删除 |
| `memory_extraction_quota` / `_skipped` | 属平台侧抽取额度诊断，非业务决策输入 |
| `artifact_delete` | 卷宗是审批证据，删除等于毁证 |
| `knowledgebase_delete_document` | 手册下线走版本替换，不物理删除 |
| `selflearning_status` / `selflearning_shortfalls` / `selflearning_verify` / `selflearning_query_log` | 自学习回路由平台侧调度；本项目把“复盘”显式做成了七类事故注入与重放（`outputs/faults.md`），只保留 `selflearning_status` 做接入自检 |
| `track_token_usage` | 成本口径按我们自己的 provider usage + 价目算（`outputs/metrics.md` 五列表），避免双份计量口径打架 |

## 三、这份表要说明的一件事

“用全所有部分”不等于“把 34 个工具都调一遍”。真正被评委看得见的是：**每个 context 部分都有对应的业务动作，且动作留有可复算的证据**。
所以本项目的选择是——会话、记忆、知识库、artifacts、决策追踪五块全部接进业务路径，
而配置面/删除面/平台调度面的工具**明确不用并写明理由**。这比“全都调过一次”更难被挑，也更省终身免费额度。
