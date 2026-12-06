# 三省六部 · Hermes 版

把 [cft0808/edict](https://github.com/cft0808/edict) 的多智能体分工搬进 Hermes：**11 个 skill + 9 个 Python 脚本**。

原版跑在 OpenClaw 上，用 React 看板做观测；这一版跑在 Hermes 里，用文件 + CLI + 飞书做观测。

```
皇上 → 太子(分拣) → 中书省(规划) → 门下省(审议·可封驳) → 尚书省(派发) → 六部(执行) → 回奏
```

## 相对原版加了什么

| 组件 | 管哪一步 | 出处 |
|---|---|---|
| HITL 人工审批 | 甲+ 任务停下来等人批，30 分钟超时自动拒绝 | LangGraph |
| 六部横向交接 | 派活之后可直接交活，单任务最多 3 次 | Swarm |
| Guardrail | 5 个校验点，运行时拦截不合格产出 | Swarm |
| Checkpoint | Frozen 之后从断点恢复 | LangGraph |
| 专案小组 | `complex` 标记或 3+ 部门，临时组队 | AutoGen |
| Task Card | 带签名的消息信封 | Google A2A |
| Sandbox | shell / subprocess / Docker 三级执行 | Devin · AutoGen |
| 都察院 | 实时 tracing + 五维审计（满分 12） | 本项目新增 |

另外：状态从 12 个扩到 14 个（`HITL_Waiting`、`Resuming`），任务分级加了甲+，新增 5 个 flag（`require-approval`、`complex`、`sandbox`、`urgent`、`dry-run`）。

原版的 React 军机处看板（7891 端口、10 个面板、热切换模型）**没有移植**，这一版只有文件 + CLI + 飞书。

## 目录

```
skills/            11 个角色，每个一个 SKILL.md
  taizi  zhongshu  menxia  shangshu
  libu_hr  hubu  libu  bingbu  xingbu  gongbu
  duchayuan/      ← 监察角色，替换原版「早朝官」
scripts/           9 个脚本，共 4,716 行
  kanban.py  guardrails.py  handoff.py  task_card.py
  duchayuan_monitor.py  nested_agent.py  pipelines.py
  metrics.py  sandbox.py
config.json        框架配置（超时阈值、HITL 触发条件、guardrail 注入点等）
agent_cards.json   11 张 Agent 能力卡
```

## 安装

```bash
git clone https://github.com/Van-an/sansheng-liubu-hermes.git
cd sansheng-liubu-hermes

mkdir -p ~/.hermes/sansheng/scripts
cp -r skills/* ~/.hermes/skills/
cp scripts/*.py ~/.hermes/sansheng/scripts/
cp config.json agent_cards.json ~/.hermes/sansheng/

python3 ~/.hermes/sansheng/scripts/kanban.py list     # 能打印空看板就装好了
```

数据文件（`kanban.json`、`handoffs.json`、`checkpoints/` 等）第一次运行时自动创建。

## 已知问题（请先读这段再用）

1. **都察院的飞书告警链路是断的。** `skills/duchayuan/SKILL.md` 里写的 `--feishu-bot-api` 参数，脚本里不存在（原样执行会 `exit=2`）；`duchayuan_monitor.py` 只认 4 个参数；定时任务处于关闭状态；仓库另有一个能用的 `send_feishu_bot.py`，但监察脚本没有调用它。
2. **五维审计从未在真实任务上跑出过分数。** 满分 12 分是评分表定义，不是实测结果。
3. **没有完整跑通过一个甲级任务**，也没有与原版做过同一任务的 A/B 对照。
4. `--level` 在太子文档给的那条建单命令里会被写进状态字段，导致后续归档失败——这是文档与脚本的一处不一致，尚未修。

上面四条都来自 2026-12 的一次自审，工程债清单在 `skills/duchayuan/references/duchayuan-monitor-field-notes.md`。

## 出处与许可

角色分工、状态机、审核流程沿用 [cft0808/edict](https://github.com/cft0808/edict)（MIT）。本版新增的 8 个组件、都察院角色与全部 Python 脚本为本项目原创，同样以 MIT 发布，见 `LICENSE`。
