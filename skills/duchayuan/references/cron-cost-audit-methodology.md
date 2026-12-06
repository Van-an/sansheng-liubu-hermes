# Cron LLM 成本诊断方法

> 2026-06-24 实战：都察院 cron 每天烧 ~¥5，根源是每5分钟跑一次 LLM。

## 三步诊断法

### 第一步：列出所有 cron job，区分 LLM vs 脚本

```bash
# 用 cronjob action=list 或 hermes cron list 查看
# 关键字段: no_agent (true=纯脚本零费用, false=走LLM花钱)
# prompt_preview 非空 = 走 LLM
# script 非空 + no_agent=true = 纯脚本零费用
```

### 第二步：计算 LLM job 的日均消耗

```bash
# 从 agent.log 提取该 job 的所有 API call
grep "cron_<job_id>" ~/.hermes/logs/agent.log | grep "API call"

# 每条日志格式:
# API call #N: model=X provider=Y in=15649 out=245 total=15894 latency=3.6s cache=15488/15594 (99%)
#
# in=输入token, out=输出token, total=总token, cache=缓存命中

# 每24小时跑多少次 = 86400 / (schedule_interval_seconds)
# 日均 input tokens ≈ 单次input × 每天次数
# 日均 output tokens ≈ 单次output × 每天次数
# 日均费用 = input/1M × input单价 + output/1M × output单价
```

### 第三步：判断是否可脚本化

问三个问题：
1. **LLM 做的判断是规则化的吗？** 如果只是 `if output contains X then alert`，完全可以脚本化。
2. **检测逻辑在 Python 里还是在 LLM 脑子里？** 如果脚本已经有 `format_report()` 返回 None 表示无告警，LLM 只是传话筒。
3. **告警渠道 LLM 参与必要吗？** 飞书 Webhook 是 HTTP POST + JSON，脚本直接 `urllib` 发就行。

三个问题都是 YES → 切 `no_agent=true`。

## 实测案例：都察院 8d2aeab31773

```
频率: 每5分钟 = 288次/天
模型: deepseek-v4-pro
单次: ~17K input + ~600 output (2-3 API calls)
缓存: 79-100% 命中
日均: ~4.9M input + ~170K output ≈ ¥5/天
```

agent.log 证据（2026-06-24）：
```
23:00 API #1: in=15649 cache=15616/15649 (100%) out=327
23:00 API #2: in=19717 cache=15616/19717 (79%) out=379
→ 总 2 API calls, 35K tokens, 耗时 7.3s
→ 返回 [SILENT]（无告警，但钱照花）
23:05 下一轮又开始了，完全一样
```

## 脚本化步骤

1. 在监控脚本中添加推送逻辑（webhook/飞书卡片）
2. 确保脚本无告警时 stdout 为空（silent-on-success）
3. 创建 symlink: `ln -sf <实际路径> ~/.hermes/scripts/<文件名>`
4. 更新 cron: `no_agent=true`, `script=<文件名> --args`, `skills=[]`

## 扩展：审计所有 cron job 的成本

```bash
# 一次性脚本
for job_id in $(hermes cron list --json | jq -r '.[].job_id'); do
  count=$(grep "cron_${job_id}" ~/.hermes/logs/agent.log | grep "API call" | wc -l)
  echo "$job_id: $count API calls in log"
done
```
