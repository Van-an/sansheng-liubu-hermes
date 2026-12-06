#!/usr/bin/env python3
"""
三省六部 v4.0 · 结构化可观测性指标引擎
======================================

设计灵感：
- LangSmith / OpenAI Tracing: 每步结构化追踪
- LangGraph: 状态驱动的指标收集
- Anthropic: 简单实用，不过度工程化

在任务流程的每个关键节点记录结构化指标，任务完成后自动生成流水线级报告。

用法:
  # 记录指标
  python3 metrics.py record <task_id> <stage> <metric_name> <value>
  python3 metrics.py record_batch <task_id> <stage> <json_payload>

  # 查询
  python3 metrics.py report <task_id>          # 单任务流水线报告
  python3 metrics.py summary [--days 30]       # 全局统计摘要
  python3 metrics.py stages <task_id>          # 阶段耗时分解
  python3 metrics.py pipeline-stats            # 流水线模板效率排行
"""

import json
import os
import sys
import pathlib
from datetime import datetime, timedelta, timezone
from typing import Optional

METRICS_FILE = os.environ.get(
    'SANSHENG_METRICS',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'metrics.json')
)

# Stage definitions for pipeline tracking
PIPELINE_STAGES = [
    "triage",          # 太子: 消息分拣
    "planning",        # 中书省: 方案起草
    "plan_guardrail",  # guardrail: plan_complete
    "review",          # 门下省: 审议
    "review_guardrail",# guardrail: review_approved
    "hitl",            # HITL: 人工审批
    "dispatch",        # 尚书省: 派发
    "execution",       # 六部: 执行
    "handoff",         # 六部: 横向移交
    "deliver_guardrail",# guardrail: after_deliver
    "audit",           # 都察院: 审计
    "audit_guardrail", # guardrail: before_audit
    "report",          # 中书省: 回奏
]

STAGE_ORDER = {name: i for i, name in enumerate(PIPELINE_STAGES)}

def load_metrics():
    if os.path.exists(METRICS_FILE):
        with open(METRICS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"tasks": {}, "aggregates": {}}

def save_metrics(data):
    os.makedirs(os.path.dirname(METRICS_FILE), exist_ok=True)
    with open(METRICS_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def record_metric(task_id, stage, metric_name, value):
    """记录一条指标"""
    data = load_metrics()
    if task_id not in data["tasks"]:
        data["tasks"][task_id] = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "stages": {},
            "events": []
        }
    task = data["tasks"][task_id]
    if stage not in task["stages"]:
        task["stages"][stage] = {}
    task["stages"][stage][metric_name] = value
    task["events"].append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "stage": stage,
        "metric": metric_name,
        "value": value
    })
    save_metrics(data)

def record_batch(task_id, stage, payload):
    """批量记录指标"""
    data = load_metrics()
    if task_id not in data["tasks"]:
        data["tasks"][task_id] = {
            "created_at": datetime.now(timezone.utc).isoformat(),
            "stages": {},
            "events": []
        }
    task = data["tasks"][task_id]
    if stage not in task["stages"]:
        task["stages"][stage] = {}
    for k, v in payload.items():
        task["stages"][stage][k] = v
        task["events"].append({
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "stage": stage,
            "metric": k,
            "value": v
        })
    save_metrics(data)

def get_report(task_id):
    """生成单任务流水线报告"""
    data = load_metrics()
    if task_id not in data["tasks"]:
        print(f"任务 {task_id} 无指标数据")
        return
    task = data["tasks"][task_id]
    stages = task["stages"]

    print(f"\n{'='*60}")
    print(f"  📊 三省六部 · 流水线指标报告")
    print(f"  任务ID: {task_id}")
    print(f"  创建时间: {task['created_at'][:19]}")
    print(f"  事件总数: {len(task['events'])}")
    print(f"{'='*60}")

    # Stage timeline
    print(f"\n  ⏱ 阶段耗时:")
    total_latency = 0.0
    stage_latencies = {}
    for stage in PIPELINE_STAGES:
        if stage in stages and 'latency_seconds' in stages[stage]:
            lat = float(stages[stage]['latency_seconds'])
            stage_latencies[stage] = lat
            total_latency += lat

    if stage_latencies:
        max_name_len = max(len(s) for s in stage_latencies)
        for stage in PIPELINE_STAGES:
            if stage in stage_latencies:
                lat = stage_latencies[stage]
                bar = '█' * min(int(lat / max(1, total_latency/50)), 50)
                print(f"  {stage:<{max_name_len}} {lat:>7.1f}s  {bar}")

        print(f"  {'─' * (max_name_len + 50)}")
        print(f"  {'总计':<{max_name_len}} {total_latency:>7.1f}s")

    # Guardrail stats
    print(f"\n  🛡 Guardrail 统计:")
    guardrail_stages = ["plan_guardrail", "review_guardrail", "deliver_guardrail", "audit_guardrail"]
    for stage in guardrail_stages:
        if stage in stages:
            gs = stages[stage]
            passed = gs.get("passed", "N/A")
            bypassed = gs.get("bypassed", "N/A")
            print(f"  {stage:<25} pass={passed}  bypass={bypassed}")

    # Token usage
    print(f"\n  💰 资源消耗:")
    total_tokens_in = 0
    total_tokens_out = 0
    for stage_name, stage_data in stages.items():
        if 'tokens_in' in stage_data:
            total_tokens_in += int(stage_data.get('tokens_in', 0))
            total_tokens_out += int(stage_data.get('tokens_out', 0))
    if total_tokens_in > 0:
        print(f"  Token 输入: {total_tokens_in:,}")
        print(f"  Token 输出: {total_tokens_out:,}")
        print(f"  Token 总计: {total_tokens_in + total_tokens_out:,}")

    # Handoff stats
    handoff_count = 0
    for stage_name, stage_data in stages.items():
        if 'handoff_count' in stage_data:
            handoff_count += int(stage_data.get('handoff_count', 0))
    if handoff_count > 0:
        print(f"\n  🔀 Handoff: {handoff_count} 次横向移交")

    # Recommendations
    print(f"\n  💡 效率洞察:")
    insights = []
    for stage, lat in stage_latencies.items():
        if lat > 300:
            insights.append(f"  ⚠️ {stage} 耗时 {lat:.0f}s，考虑优化或并行化")
    if total_latency > 3600:
        insights.append(f"  ⚠️ 总耗时 {total_latency/60:.0f} 分钟，超过1小时SLA")
    if not insights:
        insights.append(f"  ✅ 所有阶段耗时正常，流水线运行高效")
    for ins in insights:
        print(ins)

    print()

def get_summary(days=30):
    """全局统计摘要"""
    data = load_metrics()
    tasks = data["tasks"]
    if not tasks:
        print("暂无指标数据")
        return

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    recent_tasks = {tid: t for tid, t in tasks.items() if t["created_at"] >= cutoff}

    print(f"\n{'='*60}")
    print(f"  📊 三省六部 · 全局指标摘要 (近{days}天)")
    print(f"{'='*60}")
    print(f"  任务总数: {len(recent_tasks)}")

    # Average latency per pipeline
    total_lat = 0
    count_lat = 0
    guardrail_stats = {"pass": 0, "fail": 0, "bypass": 0}
    total_tokens = 0

    for tid, task in recent_tasks.items():
        stages = task["stages"]
        for stage_name, stage_data in stages.items():
            if 'latency_seconds' in stage_data:
                total_lat += float(stage_data['latency_seconds'])
                count_lat += 1
            if 'passed' in stage_data:
                guardrail_stats["pass"] += 1 if stage_data["passed"] else 0
                guardrail_stats["bypass"] += 1 if stage_data.get("bypassed") else 0
            if 'tokens_in' in stage_data:
                total_tokens += int(stage_data.get('tokens_in', 0)) + int(stage_data.get('tokens_out', 0))

    if count_lat > 0:
        print(f"  平均阶段耗时: {total_lat/count_lat:.1f}s")
        print(f"  总计算时间: {total_lat/3600:.1f}h")

    print(f"  Guardrail: {guardrail_stats['pass']}通过 {guardrail_stats['bypass']}绕行")
    print(f"  Token 消耗: {total_tokens:,}")

    # Pipeline type distribution
    pipeline_types = {}
    for tid, task in recent_tasks.items():
        stages = list(task["stages"].keys())
        key = "→".join([s for s in PIPELINE_STAGES if s in stages])
        pipeline_types[key] = pipeline_types.get(key, 0) + 1

    print(f"\n  流水线模式分布:")
    for pipeline, count in sorted(pipeline_types.items(), key=lambda x: -x[1])[:5]:
        print(f"  [{count}次] {pipeline}")

    print()

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    cmd = sys.argv[1]

    if cmd == "record":
        task_id, stage, metric_name, value = sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5]
        record_metric(task_id, stage, metric_name, value)
        print(f"✅ 已记录 {task_id}/{stage}/{metric_name} = {value}")

    elif cmd == "record_batch":
        task_id, stage, json_str = sys.argv[2], sys.argv[3], sys.argv[4]
        payload = json.loads(json_str)
        record_batch(task_id, stage, payload)
        print(f"✅ 已批量记录 {task_id}/{stage}: {len(payload)} 项")

    elif cmd == "report":
        get_report(sys.argv[2])

    elif cmd == "summary":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 30
        get_summary(days)

    elif cmd == "pipeline-stats":
        summary_days = int(sys.argv[2]) if len(sys.argv) > 2 else 30
        get_summary(summary_days)

    else:
        print(f"未知命令: {cmd}")
        print(__doc__)
