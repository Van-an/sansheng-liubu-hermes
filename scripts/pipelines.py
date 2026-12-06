#!/usr/bin/env python3
"""
三省六部 v4.0 · 声明式流水线模板引擎
====================================

设计灵感：
- CrewAI Flows API: 声明式流水线定义
- LangGraph StateGraph: 显式状态转换
- OpenAI Swarm: 简单 handoff 原语

将常见任务类型的流水线定义为可复用模板，消除中书省每次手动设计流水线。
模板支持：串行阶段、并行阶段、条件分支、依赖声明、自动 guardrail 注入。

用法:
  python3 pipelines.py list                                    # 列出所有模板
  python3 pipelines.py show <template>                         # 查看模板详情
  python3 pipelines.py apply <template> <task_id> [--level 甲]  # 应用模板到任务
  python3 pipelines.py create <name> <json_payload>            # 创建新模板
"""

import json
import os
import sys
import pathlib
from typing import Optional

PIPELINES_FILE = os.environ.get(
    'PIPELINES_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'pipelines.json')
)

# ─── Built-in Pipeline Templates ───

DEFAULT_PIPELINES = {
    "stock-analysis": {
        "name": "A股单标/多标分析",
        "description": "完整投资分析流水线：数据采集→审查→报告→审计",
        "applicable_levels": ["甲", "乙"],
        "estimated_duration": "30-60分钟",
        "pipeline": {
            "stage_1": {
                "name": "数据采集",
                "mode": "serial",
                "departments": ["户部"],
                "output": "{task_id}_户部数据.json",
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_2": {
                "name": "量化审查",
                "mode": "serial",
                "departments": ["刑部"],
                "depends_on": "stage_1",
                "output": "{task_id}_刑部审查报告.txt",
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_3": {
                "name": "报告撰写",
                "mode": "serial",
                "departments": ["礼部"],
                "depends_on": "stage_2",
                "output": "{task_id}_投资分析报告.docx",
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_4": {
                "name": "审计",
                "mode": "serial",
                "departments": ["都察院"],
                "depends_on": "stage_3",
                "output": "{task_id}_都察院审计报告.txt",
                "guardrail": "before_audit",
                "timeout": 600
            }
        },
        "handoff_allowed": ["户部→礼部", "刑部→礼部"]
    },
    "code-review": {
        "name": "代码审查",
        "description": "代码质量审查+安全扫描+修复验证",
        "applicable_levels": ["甲", "乙"],
        "estimated_duration": "20-40分钟",
        "pipeline": {
            "stage_1": {
                "name": "并行审查",
                "mode": "parallel",
                "departments": ["刑部", "兵部"],
                "output": ["{task_id}_刑部审查报告.txt", "{task_id}_兵部安全报告.txt"],
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_2": {
                "name": "修复验证",
                "mode": "serial",
                "departments": ["工部"],
                "depends_on": "stage_1",
                "output": "{task_id}_修复记录.txt",
                "guardrail": "after_deliver",
                "timeout": 600
            }
        },
        "handoff_allowed": ["刑部→工部", "兵部→工部"]
    },
    "deployment": {
        "name": "部署上线",
        "description": "生产环境部署：构建→安全审查→部署→验证",
        "applicable_levels": ["甲", "甲+"],
        "estimated_duration": "40-90分钟",
        "pipeline": {
            "stage_1": {
                "name": "安全检查",
                "mode": "serial",
                "departments": ["兵部"],
                "output": "{task_id}_兵部安全报告.txt",
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_2": {
                "name": "部署执行",
                "mode": "serial",
                "departments": ["工部"],
                "depends_on": "stage_1",
                "output": "{task_id}_部署日志.txt",
                "guardrail": "after_deliver",
                "timeout": 900,
                "sandbox_level": "high"
            },
            "stage_3": {
                "name": "部署后验证",
                "mode": "serial",
                "departments": ["刑部"],
                "depends_on": "stage_2",
                "output": "{task_id}_刑部验证报告.txt",
                "guardrail": "after_deliver",
                "timeout": 600
            }
        },
        "handoff_allowed": ["刑部→工部", "兵部→工部"]
    },
    "data-report": {
        "name": "数据分析报告",
        "description": "纯数据分析→报表生成（跳过刑部审查，适合轻量分析）",
        "applicable_levels": ["乙"],
        "estimated_duration": "15-30分钟",
        "pipeline": {
            "stage_1": {
                "name": "数据采集分析",
                "mode": "serial",
                "departments": ["户部"],
                "output": "{task_id}_户部数据.json",
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_2": {
                "name": "报告生成",
                "mode": "serial",
                "departments": ["礼部"],
                "depends_on": "stage_1",
                "output": "{task_id}_报告.md",
                "guardrail": "after_deliver",
                "timeout": 600
            }
        },
        "handoff_allowed": ["户部→礼部"]
    },
    "system-audit": {
        "name": "系统全面审计",
        "description": "安全+性能+合规三维审查",
        "applicable_levels": ["甲"],
        "estimated_duration": "40-70分钟",
        "pipeline": {
            "stage_1": {
                "name": "三维并行审查",
                "mode": "parallel",
                "departments": ["刑部", "兵部", "工部"],
                "output": [
                    "{task_id}_刑部审查报告.txt",
                    "{task_id}_兵部安全报告.txt",
                    "{task_id}_工部性能报告.txt"
                ],
                "guardrail": "after_deliver",
                "timeout": 900
            },
            "stage_2": {
                "name": "整合报告",
                "mode": "serial",
                "departments": ["礼部"],
                "depends_on": "stage_1",
                "output": "{task_id}_审计综合报告.docx",
                "guardrail": "after_deliver",
                "timeout": 600
            }
        },
        "handoff_allowed": ["刑部→工部", "兵部→工部"]
    },
    "daily-signal": {
        "name": "每日量化信号",
        "description": "每日信号生成流水线：数据更新→信号计算→推送",
        "applicable_levels": ["乙"],
        "estimated_duration": "10-20分钟",
        "pipeline": {
            "stage_1": {
                "name": "数据更新+信号计算",
                "mode": "serial",
                "departments": ["户部"],
                "output": "{task_id}_户部数据.json",
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_2": {
                "name": "信号审查",
                "mode": "serial",
                "departments": ["刑部"],
                "depends_on": "stage_1",
                "output": "{task_id}_刑部审查报告.txt",
                "guardrail": "after_deliver",
                "timeout": 600
            },
            "stage_3": {
                "name": "报告推送",
                "mode": "serial",
                "departments": ["礼部"],
                "depends_on": "stage_2",
                "output": "{task_id}_每日信号报告.md",
                "guardrail": "after_deliver",
                "timeout": 300
            }
        },
        "handoff_allowed": ["户部→礼部"]
    }
}

def load_pipelines():
    if os.path.exists(PIPELINES_FILE):
        with open(PIPELINES_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

def save_pipelines(data):
    os.makedirs(os.path.dirname(PIPELINES_FILE), exist_ok=True)
    with open(PIPELINES_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def list_pipelines():
    """列出所有可用模板"""
    builtin = DEFAULT_PIPELINES
    custom = load_pipelines()
    all_pipelines = {**custom, **builtin}  # custom overrides builtin

    print(f"\n{'='*60}")
    print(f"  📋 三省六部 · 流水线模板库")
    print(f"{'='*60}\n")

    for key, tmpl in sorted(all_pipelines.items()):
        tag = "[内置]" if key in DEFAULT_PIPELINES else "[自定义]"
        stages_count = len(tmpl["pipeline"])
        dep_count = sum(1 for s in tmpl["pipeline"].values() for _ in s.get("departments", []))
        print(f"  {tag} {key}")
        print(f"    {tmpl['name']} · {tmpl['estimated_duration']} · {stages_count}阶段/{dep_count}部门")
        print(f"    适用: {','.join(tmpl['applicable_levels'])}级")
        print()

def show_pipeline(template_name):
    """查看模板详情"""
    builtin = DEFAULT_PIPELINES
    custom = load_pipelines()
    all_pipelines = {**custom, **builtin}

    if template_name not in all_pipelines:
        print(f"模板 '{template_name}' 不存在")
        print(f"可用模板: {', '.join(all_pipelines.keys())}")
        return

    tmpl = all_pipelines[template_name]

    print(f"\n{'='*60}")
    print(f"  📋 流水线模板: {template_name}")
    print(f"  {tmpl['name']}")
    print(f"  {tmpl['description']}")
    print(f"{'='*60}")
    print(f"  预估耗时: {tmpl['estimated_duration']}")
    print(f"  适用等级: {', '.join(tmpl['applicable_levels'])}")
    print(f"  允许横向移交: {', '.join(tmpl.get('handoff_allowed', []))}")
    print(f"\n  流水线阶段:")

    for stage_id, stage in tmpl["pipeline"].items():
        mode_icon = "⇉" if stage["mode"] == "parallel" else "→"
        deps = ", ".join(stage["departments"])
        depends = f" (依赖: {stage['depends_on']})" if "depends_on" in stage else ""
        sandbox = f" [sandbox:{stage.get('sandbox_level', 'none')}]" if "sandbox_level" in stage else ""
        print(f"  {stage['name']}: {mode_icon} {deps}{depends}{sandbox}")
        if isinstance(stage["output"], list):
            for o in stage["output"]:
                print(f"    └─ 产出: {o}")
        else:
            print(f"    └─ 产出: {stage['output']}")
    print()

def apply_pipeline(template_name, task_id, level="乙"):
    """应用模板，输出给中书省的流水线指导"""
    builtin = DEFAULT_PIPELINES
    custom = load_pipelines()
    all_pipelines = {**custom, **builtin}

    if template_name not in all_pipelines:
        print(f"模板 '{template_name}' 不存在")
        return

    tmpl = all_pipelines[template_name]
    pipeline = tmpl["pipeline"]

    output = []
    output.append(f"\n{'='*60}")
    output.append(f"  📋 流水线模板应用: {template_name} → {task_id}")
    output.append(f"  方案: {tmpl['name']}")
    output.append(f"  等级: {level}级")
    output.append(f"  预估耗时: {tmpl['estimated_duration']}")
    output.append(f"{'='*60}")

    # Generate execution plan
    output.append(f"\n  尚书省·派发计划:\n")

    for stage_id, stage in pipeline.items():
        mode = stage["mode"]
        deps = stage["departments"]
        depends = stage.get("depends_on", None)
        sandbox_level = stage.get("sandbox_level", "none")

        if mode == "parallel":
            output.append(f"  [{stage['name']}] 并行 → {', '.join(deps)}")
            for dep in deps:
                output.append(f"    delegate_task:")
                output.append(f"      goal: [{stage['name']}] {stage.get('description', '')}")
                output.append(f"      skill: {dep}")
                output.append(f"      sandbox: {sandbox_level}")
        else:
            output.append(f"  [{stage['name']}] 串行 → {', '.join(deps)}")
            for dep in deps:
                output.append(f"    delegate_task:")
                output.append(f"      goal: [{stage['name']}] {task_id}")
                output.append(f"      skill: {dep}")
                output.append(f"      sandbox: {sandbox_level}")

        if depends:
            output.append(f"      depends_on: {depends}")
        output.append("")

    # Guardrail injection points
    output.append(f"  🛡 Guardrail 注入点:")
    for stage_id, stage in pipeline.items():
        if "guardrail" in stage:
            output.append(f"    {stage['name']} 完成后 → guardrails.py check {stage['guardrail']} {task_id}")

    # Handoff matrix
    if tmpl.get("handoff_allowed"):
        output.append(f"\n  🔀 允许横向移交:")
        for h in tmpl["handoff_allowed"]:
            output.append(f"    {h}")

    # Metrics integration
    output.append(f"\n  📊 指标追踪:")
    for stage_id, stage in pipeline.items():
        output.append(f"    metrics.py record_batch {task_id} {stage_id} '{{\"status\":\"started\",\"departments\":{json.dumps(stage['departments'])}}}'")

    output.append("")
    print("\n".join(output))

    # Return as structured data for programmatic use
    return {
        "task_id": task_id,
        "template": template_name,
        "level": level,
        "pipeline": pipeline
    }

if __name__ == '__main__':
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(0)

    cmd = sys.argv[1]

    if cmd == "list":
        list_pipelines()

    elif cmd == "show":
        if len(sys.argv) < 3:
            print("用法: pipelines.py show <template>")
            sys.exit(1)
        show_pipeline(sys.argv[2])

    elif cmd == "apply":
        if len(sys.argv) < 4:
            print("用法: pipelines.py apply <template> <task_id> [--level 甲|乙]")
            sys.exit(1)
        level = sys.argv[4].replace("--level ", "") if len(sys.argv) > 4 else "乙"
        apply_pipeline(sys.argv[2], sys.argv[3], level)

    elif cmd == "create":
        if len(sys.argv) < 4:
            print("用法: pipelines.py create <name> <json_file>")
            sys.exit(1)
        name = sys.argv[2]
        with open(sys.argv[3], 'r', encoding='utf-8') as f:
            new_tmpl = json.load(f)
        custom = load_pipelines()
        custom[name] = new_tmpl
        save_pipelines(custom)
        print(f"✅ 模板 '{name}' 已创建")

    else:
        print(f"未知命令: {cmd}")
        print(__doc__)
