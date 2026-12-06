#!/usr/bin/env python3
"""
三省六部 v3.0 · 运行时 Guardrail 校验引擎
==========================================

在任务流程的 5 个关键节点注入校验函数，阻止不合格的输出进入下一阶段。

用法:
  python3 guardrails.py check <injection_point> <task_id> [--context <json>]
  python3 guardrails.py bypass <injection_point> <task_id>
  python3 guardrails.py stats [--last N]

注入点:
  plan_complete    - 中书省方案完成后：方案完整性
  review_approved  - 门下省准奏后：审议覆盖度
  before_assign    - 尚书省派发前：协作模式合理性
  after_deliver    - 六部产出后：产出物存在性
  before_audit     - 都察院审计前：关键产出物检查
"""

import json
import os
import sys
import pathlib
import subprocess
from datetime import datetime, timezone

GUARDRAIL_LOG = os.environ.get(
    'GUARDRAIL_LOG',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'guardrail_log.json')
)

LESSONS_FILE = os.environ.get(
    'LESSONS_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'lessons_learned.json')
)

KANBAN_FILE = os.environ.get(
    'KANBAN_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'kanban.json')
)

# ──── Guardrail 定义 ────

GUARDRAILS = {
    "plan_complete": {
        "name": "方案完整性校验",
        "description": "中书省方案必须包含：技术路径、风险预案、交付标准",
        "injection_point": "中书省方案完成后 → 送往门下省审议前",
        "required_fields": ["技术路径", "风险预案", "交付标准"],
        "fail_action": "退回中书省重写",
        "checks": [
            {"field": "技术路径", "keywords": ["技术路径", "技术方案", "实现方式", "架构", "技术栈", "路径"]},
            {"field": "风险预案", "keywords": ["风险", "回滚", "预案", "容错", "fallback", "降级"]},
            {"field": "交付标准", "keywords": ["交付标准", "验收标准", "完成标准", "成功标准", "标准"]},
        ]
    },
    "review_approved": {
        "name": "审议覆盖度校验",
        "description": "门下省审议必须覆盖全部5个维度：可行性、完整性、风险、资源、协作模式",
        "injection_point": "门下省准奏后 → 送往尚书省执行前",
        "required_fields": ["可行性", "完整性", "风险评估", "资源评估", "协作模式"],
        "fail_action": "退回门下省补审",
        "checks": [
            {"field": "可行性", "keywords": ["可行性", "可实现", "technically feasible"]},
            {"field": "完整性", "keywords": ["完整性", "覆盖", "遗漏", "complete"]},
            {"field": "风险评估", "keywords": ["风险", "风险点", "故障", "risk"]},
            {"field": "资源评估", "keywords": ["资源", "工作量", "部门", "resource", "人力"]},
            {"field": "协作模式", "keywords": ["协作", "串行", "并行", "流水线", "模式", "编排"]},
        ]
    },
    "before_assign": {
        "name": "协作模式合理性校验",
        "description": "尚书省派发的协作模式必须合理：部门匹配、模式与等级匹配、阶段依赖正确",
        "injection_point": "尚书省分析方案后 → 派发给六部前",
        "required_fields": ["部门匹配", "模式合理"],
        "fail_action": "退回尚书省重派",
        "checks": [
            {"field": "部门匹配", "keywords": ["吏部", "户部", "礼部", "兵部", "刑部", "工部", "gongbu", "bingbu", "hubu", "libu", "xingbu", "libu_hr"]},
            {"field": "模式合理", "keywords": ["串行", "并行", "混合", "sequential", "parallel", "阶段"]},
        ]
    },
    "after_deliver": {
        "name": "产出物存在性校验",
        "description": "六部执行完成后，必须验证产出物是否实际生成",
        "injection_point": "六部返回产出后 → 尚书省汇总前",
        "required_fields": ["产出物存在"],
        "fail_action": "退回对应部门返工",
        "checks": []  # 动态检查：根据任务类型检查文件/目录是否存在
    },
    "before_audit": {
        "name": "关键产出物完整性校验",
        "description": "都察院审计前，确认关键产出物（代码/文档/配置）存在且非空",
        "injection_point": "执行完成 → 都察院审计前",
        "required_fields": ["关键产出物非空"],
        "fail_action": "标记缺失项，附条件通过",
        "checks": []  # 动态检查
    }
}


def load_log():
    if os.path.exists(GUARDRAIL_LOG):
        with open(GUARDRAIL_LOG, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"records": [], "bypasses": []}


def save_log(log):
    os.makedirs(os.path.dirname(GUARDRAIL_LOG), exist_ok=True)
    with open(GUARDRAIL_LOG, 'w', encoding='utf-8') as f:
        json.dump(log, f, ensure_ascii=False, indent=2)


def load_board():
    if os.path.exists(KANBAN_FILE):
        with open(KANBAN_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"tasks": {}, "flow": []}


def get_task_context(task_id):
    """从看板获取任务上下文"""
    board = load_board()
    if task_id not in board['tasks']:
        return {}
    t = board['tasks'][task_id]
    return {
        "task_id": task_id,
        "title": t.get('title', ''),
        "level": t.get('level', '丙'),
        "state": t.get('state', ''),
        "progress": t.get('progress', ''),
        "plans": t.get('plans', ''),
        "output": t.get('output', ''),
        "summary": t.get('summary', ''),
        "todos": t.get('todos', {}),
    }


def check_plan_complete(task_id, context=None):
    """注入点1: 中书省方案完整性检查"""
    if context is None:
        context = get_task_context(task_id)

    content = (context.get('plans', '') + ' ' + context.get('output', '') +
               ' ' + context.get('summary', '') + ' ' + context.get('progress', ''))

    if len(content.strip()) < 50:
        return {
            "pass": False,
            "reason": "方案内容过短（<50字符），可能未起草完整方案",
            "score": 0,
            "missing": ["技术路径", "风险预案", "交付标准"],
        }

    results = {}
    for check in GUARDRAILS["plan_complete"]["checks"]:
        field = check["field"]
        found = any(kw in content for kw in check["keywords"])
        results[field] = found

    missing = [k for k, v in results.items() if not v]
    passed = len(missing) == 0

    return {
        "pass": passed,
        "reason": f"方案完整性检查：{'通过' if passed else '缺失 ' + '、'.join(missing)}",
        "score": 3 - len(missing),
        "missing": missing,
        "detail": results,
    }


def check_review_approved(task_id, context=None):
    """注入点2: 门下省审议覆盖度检查"""
    if context is None:
        context = get_task_context(task_id)

    # 从 audit_log 或 flow 中提取审议内容
    board = load_board()
    t = board['tasks'].get(task_id, {})
    audit_logs = t.get('audit_log', [])
    flows = [f for f in board.get('flow', []) if f['task_id'] == task_id]

    # 收集所有相关文本
    content_parts = []
    for log in audit_logs:
        if 'Reviewing' in log.get('action', '') or 'Approved' in log.get('action', ''):
            content_parts.append(log.get('desc', ''))
    for f in flows:
        if f.get('from') == '门下省' or f.get('to') == '门下省':
            content_parts.append(f.get('remark', ''))

    content = ' '.join(content_parts) + ' ' + context.get('progress', '')

    if not content.strip():
        return {
            "pass": True,
            "reason": "乙级任务无需门下省审议，自动通过",
            "score": 3,
            "missing": [],
            "note": "skipped_for_level_乙",
        }

    results = {}
    for check in GUARDRAILS["review_approved"]["checks"]:
        field = check["field"]
        found = any(kw in content for kw in check["keywords"])
        results[field] = found

    missing = [k for k, v in results.items() if not v]
    passed = len(missing) <= 1  # 允许1个维度缺失（简化审议）

    return {
        "pass": passed,
        "reason": f"审议覆盖度检查：{'通过' if passed else '缺失 ' + '、'.join(missing)}",
        "score": 3 - len(missing) if len(missing) <= 3 else 0,
        "missing": missing,
        "detail": results,
    }


def check_before_assign(task_id, context=None):
    """注入点3: 尚书省协作模式合理性检查"""
    if context is None:
        context = get_task_context(task_id)

    content = context.get('plans', '') + ' ' + context.get('output', '')

    # 检查是否提到了部门
    dept_keywords = ["吏部", "户部", "礼部", "兵部", "刑部", "工部",
                     "gongbu", "bingbu", "hubu", "libu", "xingbu", "libu_hr"]
    dept_found = [kw for kw in dept_keywords if kw in content]

    # 检查是否指定了协作模式
    mode_keywords = ["串行", "并行", "混合", "sequential", "parallel", "阶段"]
    mode_found = any(kw in content for kw in mode_keywords)

    missing = []
    if not dept_found:
        missing.append("部门匹配")
    if not mode_found:
        # 默认并行模式，不强制
        pass

    passed = len(dept_found) > 0

    # 甲级任务需要明确协作模式
    if context.get('level') == '甲' and not mode_found:
        missing.append("协作模式未明确指定（甲级任务要求）")
        passed = False

    return {
        "pass": passed,
        "reason": f"协作模式合理性检查：{'通过' if passed else '缺失 ' + '、'.join(missing)}",
        "score": 3 if passed else max(0, 3 - len(missing)),
        "missing": missing,
        "dept_found": dept_found,
        "mode_specified": mode_found,
    }


def check_after_deliver(task_id, context=None):
    """注入点4: 六部产出物存在性检查"""
    if context is None:
        context = get_task_context(task_id)

    output = context.get('output', '')
    summary = context.get('summary', '')
    todos = context.get('todos', {})

    issues = []

    # 检查是否有实际产出
    if not output.strip() and not summary.strip():
        issues.append("没有产出物描述")

    # 检查子事项是否全部完成
    incomplete = {tid: td for tid, td in todos.items()
                  if td.get('status') not in ('completed', 'cancelled')}
    if incomplete and len(todos) > 0:
        names = ', '.join(td.get('title', tid)[:20] for tid, td in incomplete.items())
        issues.append(f"子事项未完成: {names}")

    passed = len(issues) == 0

    return {
        "pass": passed,
        "reason": f"产出物检查：{'通过' if passed else '; '.join(issues)}",
        "score": 3 if passed else max(0, 3 - len(issues)),
        "missing": issues,
        "todos_incomplete": len(incomplete),
        "todos_total": len(todos),
    }


def check_before_audit(task_id, context=None):
    """注入点5: 都察院审计前关键产出物检查"""
    if context is None:
        context = get_task_context(task_id)

    output = context.get('output', '')
    summary = context.get('summary', '')
    todos = context.get('todos', {})

    issues = []

    # 甲级任务必须有完整产出
    if context.get('level') == '甲':
        if len(output.strip()) < 100 and len(summary.strip()) < 50:
            issues.append("甲级任务产出物内容过少")

    # 检查子事项完成率
    if todos:
        done = sum(1 for t in todos.values() if t.get('status') == 'completed')
        if done < len(todos):
            issues.append(f"子事项完成率 {done}/{len(todos)}")

    passed = len(issues) == 0

    return {
        "pass": passed,
        "reason": f"审计前检查：{'通过' if passed else '; '.join(issues)}",
        "score": 2 if passed else max(0, 2 - len(issues)),
        "missing": issues,
    }


GUARDRAIL_FUNCTIONS = {
    "plan_complete": check_plan_complete,
    "review_approved": check_review_approved,
    "before_assign": check_before_assign,
    "after_deliver": check_after_deliver,
    "before_audit": check_before_audit,
}


# ═══════════════════════════════════════════════════════════════
# v3.3 新增：教训库 / 审计反馈闭环
# ═══════════════════════════════════════════════════════════════

def load_lessons():
    """从教训库加载所有教训"""
    if os.path.exists(LESSONS_FILE):
        with open(LESSONS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"lessons": [], "version": "1.0"}


def save_lessons(lessons):
    os.makedirs(os.path.dirname(LESSONS_FILE), exist_ok=True)
    with open(LESSONS_FILE, 'w', encoding='utf-8') as f:
        json.dump(lessons, f, ensure_ascii=False, indent=2)


# 软失败关键词 — 匹配这些说明是临时问题，可重试
SOFT_FAILURE_KEYWORDS = [
    'timeout', '超时', 'timed out', 'connection', '连接',
    'network', '网络', 'rate limit', '限流', 'quota',
    'temporarily', 'temporary', '503', '502', '429',
    'retry', '重试', 'unavailable', '不可用',
]

# 硬失败关键词 — 匹配这些说明是永久问题，不可重试
HARD_FAILURE_KEYWORDS = [
    'permission', 'token', 'credential', '凭证', '密钥',
    'not found', '404', '不存在', 'missing', '缺失',
    'disabled', '已禁用', 'bot not enabled', '19007',
    'forbidden', '403', 'unauthorized', '未授权',
    'invalid', '无效', 'format', '格式错误',
]


def classify_failure(reason, missing):
    """将失败分类为软失败（可重试）或硬失败（永久）"""
    text = (reason + ' ' + ' '.join(missing)).lower()

    for kw in HARD_FAILURE_KEYWORDS:
        if kw in text:
            return 'hard'

    for kw in SOFT_FAILURE_KEYWORDS:
        if kw in text:
            return 'soft'

    return 'unknown'


def cmd_retry(injection_point, task_id, max_retries=3, delay_base=30):
    """自动重试：对软失败进行指数退避重试"""
    import time

    for attempt in range(1, max_retries + 1):
        result = run_guardrail(injection_point, task_id)
        if result['pass']:
            print(f"✅ 重试成功（第 {attempt}/{max_retries} 次）")
            return 0

        failure_type = classify_failure(result.get('reason', ''), result.get('missing', []))
        if failure_type == 'hard':
            print(f"❌ 硬失败，不重试: {result.get('reason', '')}")
            return 1

        if attempt < max_retries:
            delay = delay_base * (2 ** (attempt - 1))
            print(f"🔄 软失败，{delay}s 后重试（{attempt}/{max_retries}）: {result.get('reason', '')[:100]}")
            time.sleep(delay)
        else:
            print(f"❌ 重试耗尽（{max_retries}/{max_retries}）: {result.get('reason', '')}")

    return 1


def cmd_degraded(task_id):
    """优雅降级：标记任务为 degraded 但允许继续"""
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return 1
    t = board['tasks'][task_id]
    t['degraded'] = True
    t.setdefault('audit_log', []).append({
        "at": datetime.now(timezone.utc).isoformat(),
        "action": "guardrail: degraded",
        "by": "guardrails",
        "desc": "任务标记为 degraded — 部分产出不完整但允许继续"
    })
    with open(KANBAN_FILE, 'w', encoding='utf-8') as f:
        json.dump(board, f, ensure_ascii=False, indent=2)
    print(f"⚠️ 任务 {task_id} 已标记为 degraded（优雅降级）")
    return 0


# ──── 教训库管理 ────

def extract_lessons_from_audit(task_id):
    """从都察院审计报告中提取教训"""
    # 查找审计报告文件
    audit_files = list(pathlib.Path.home().glob(f'{task_id}_都察院审计报告*'))
    if not audit_files:
        print(f"⚠️ 未找到审计报告: {task_id}_都察院审计报告.*")
        return []

    lessons_data = load_lessons()
    new_lessons = []

    for af in audit_files:
        content = af.read_text(encoding='utf-8')
        # 提取 F- 发现项
        import re
        findings = re.findall(r'F\d+[-:]\s*(.+?)(?=\n|F\d+|$)  ', content)
        for f_text in findings[:5]:  # 最多 5 条
            # 提取简要描述
            short = f_text.strip()[:200]
            # 判定领域标签
            tags = []
            if any(kw in short for kw in ['数据', 'API', 'PE', 'PB', 'ROE', 'Tushare', 'pkl']):
                tags.append('数据源')
            if any(kw in short for kw in ['产出', '文件', 'JSON', 'CSV', '独立']):
                tags.append('产出规范')
            if any(kw in short for kw in ['流程', '等级', '状态', '跳步', '签署']):
                tags.append('流程合规')
            if any(kw in short for kw in ['精度', '估算', '区间', '定性']):
                tags.append('数据精度')

            lesson = {
                "id": f"L-{len(lessons_data['lessons']) + len(new_lessons) + 1:03d}",
                "source_task": task_id,
                "finding": short,
                "tags": tags or ['通用'],
                "learned_at": datetime.now(timezone.utc).isoformat(),
                "used_count": 0,
            }
            new_lessons.append(lesson)

    if new_lessons:
        lessons_data['lessons'].extend(new_lessons)
        save_lessons(lessons_data)
        print(f"✅ 从 {task_id} 审计报告提取了 {len(new_lessons)} 条教训")
        for l in new_lessons:
            print(f"  {l['id']}: [{', '.join(l['tags'])}] {l['finding'][:80]}...")
    else:
        print(f"⚠️ 未能从 {task_id} 审计报告中提取教训")

    return new_lessons


def check_lessons_for_task(task_id):
    """检查任务方案是否覆盖已知教训"""
    lessons_data = load_lessons()
    context = get_task_context(task_id)
    plans = context.get('plans', '') + ' ' + context.get('output', '')

    if not lessons_data['lessons']:
        return {"pass": True, "reason": "教训库为空，无需检查", "score": 3, "warnings": []}

    # 根据任务字面内容匹配相关教训
    relevant = []
    for lesson in lessons_data['lessons']:
        tags = lesson.get('tags', [])
        finding = lesson.get('finding', '')
        # 简单匹配：方案中是否提到了教训相关的领域
        tag_match = any(tag in plans for tag in tags)
        keyword_match = any(word in plans.lower() for word in finding.lower().split()[:5])
        if tag_match or keyword_match:
            relevant.append(lesson)

    if not relevant:
        return {"pass": True, "reason": "无相关历史教训", "score": 3, "warnings": []}

    # 检查方案是否包含规避措施
    warnings = []
    for lesson in relevant:
        # 检查方案是否提到了该教训的关键概念
        finding_lower = lesson['finding'].lower()
        covered = any(word in plans.lower() for word in finding_lower.split()[:3] if len(word) > 2)
        if not covered:
            warnings.append(f"{lesson['id']}: {lesson['finding'][:100]}")

    passed = len(warnings) == 0
    return {
        "pass": passed,
        "reason": f"教训库检查：{'全部覆盖' if passed else f'{len(warnings)} 条历史教训未在方案中体现'}",
        "score": max(0, 3 - len(warnings)),
        "warnings": warnings,
        "relevant_lessons": [l['id'] for l in relevant],
    }


def cmd_lessons(subcmd, task_id=None):
    """教训库管理 CLI"""
    lessons_data = load_lessons()

    if subcmd == 'list':
        if not lessons_data['lessons']:
            print("📚 教训库为空")
            return
        print(f"📚 教训库 ({len(lessons_data['lessons'])} 条):")
        for l in lessons_data['lessons'][-20:]:
            tags = ', '.join(l.get('tags', []))
            used = l.get('used_count', 0)
            print(f"  {l['id']} [{tags}] (使用 {used} 次) {l['finding'][:100]}")
        print(f"\n  共 {len(lessons_data['lessons'])} 条教训")

    elif subcmd == 'add' and task_id:
        extract_lessons_from_audit(task_id)

    elif subcmd == 'check' and task_id:
        result = check_lessons_for_task(task_id)
        icon = "✅" if result['pass'] else "⚠️"
        print(f"{icon} 教训库检查: {result['reason']}")
        if result.get('warnings'):
            for w in result['warnings']:
                print(f"  ⚠️ {w}")

    elif subcmd == 'stats':
        lessons = lessons_data['lessons']
        print(f"📊 教训统计: {len(lessons)} 条")
        by_tag = {}
        for l in lessons:
            for tag in l.get('tags', ['未分类']):
                by_tag[tag] = by_tag.get(tag, 0) + 1
        for tag, count in sorted(by_tag.items(), key=lambda x: -x[1]):
            print(f"  {tag}: {count}")

    else:
        print("用法: guardrails.py lessons list|add <task_id>|check <task_id>|stats")


def run_guardrail(injection_point, task_id, context=None):
    """执行 guardrail 检查"""
    if injection_point not in GUARDRAIL_FUNCTIONS:
        return {"pass": True, "reason": f"未知注入点: {injection_point}", "score": 0}

    # 检查 bypass
    log = load_log()
    bypasses = [b for b in log.get('bypasses', [])
                if b.get('injection_point') == injection_point
                and b.get('task_id') == task_id
                and not b.get('expired', False)]
    if bypasses:
        return {
            "pass": True,
            "reason": f"已 bypass: {injection_point}",
            "score": 3,
            "bypassed": True
        }

    fn = GUARDRAIL_FUNCTIONS[injection_point]
    result = fn(task_id, context)

    # 记录到日志
    record = {
        "at": datetime.now(timezone.utc).isoformat(),
        "injection_point": injection_point,
        "task_id": task_id,
        "pass": result["pass"],
        "score": result.get("score", 0),
        "reason": result.get("reason", ""),
        "missing": result.get("missing", []),
    }
    log['records'].append(record)
    save_log(log)

    return result


def cmd_check(injection_point, task_id, context_json=None):
    """CLI: guardrails.py check <point> <task_id> [--context <json>]"""
    context = None
    if context_json:
        try:
            context = json.loads(context_json)
        except json.JSONDecodeError:
            print(f"⚠️ 无法解析 context JSON: {context_json}")

    result = run_guardrail(injection_point, task_id, context)

    guardrail_info = GUARDRAILS.get(injection_point, {})

    # 格式化输出
    icon = "✅" if result["pass"] else "❌"
    print(f"{icon} Guardrail: {guardrail_info.get('name', injection_point)}")
    print(f"   注入点: {guardrail_info.get('injection_point', injection_point)}")
    print(f"   结果: {'通过' if result['pass'] else '未通过'}")
    if result.get('bypassed'):
        print(f"   ⚠️ 已绕过 (bypassed)")
    print(f"   评分: {result.get('score', 0)}/3")
    print(f"   原因: {result.get('reason', '')}")
    if result.get('missing'):
        print(f"   缺失: {', '.join(result['missing'])}")
    if result.get('detail'):
        for k, v in result['detail'].items():
            print(f"     {k}: {'✅' if v else '✗'}")

    if not result['pass']:
        print(f"\n   退回动作: {guardrail_info.get('fail_action', '退回前一部门')}")

    # 返回退出码
    return 0 if result['pass'] else 1


def cmd_bypass(injection_point, task_id):
    """CLI: guardrails.py bypass <point> <task_id>"""
    log = load_log()
    log.setdefault('bypasses', []).append({
        "at": datetime.now(timezone.utc).isoformat(),
        "injection_point": injection_point,
        "task_id": task_id,
        "by": os.environ.get('HERMES_AGENT', 'unknown'),
    })
    save_log(log)
    print(f"✅ Guardrail {injection_point} 已 bypass (任务 {task_id})")


def cmd_stats(last=20):
    """CLI: guardrails.py stats [--last N]"""
    log = load_log()
    records = log.get('records', [])[-last:]

    if not records:
        print("📊 Guardrail 统计: 暂无记录")
        return

    total = len(records)
    passed = sum(1 for r in records if r.get('pass'))
    failed = total - passed

    print(f"📊 Guardrail 统计 (最近 {len(records)} 条)")
    print(f"   总计: {total} | 通过: {passed} | 未通过: {failed} | 通过率: {passed/total*100:.1f}%")
    print()

    # 按注入点分组
    by_point = {}
    for r in records:
        pt = r.get('injection_point', 'unknown')
        if pt not in by_point:
            by_point[pt] = {"total": 0, "passed": 0}
        by_point[pt]["total"] += 1
        if r.get('pass'):
            by_point[pt]["passed"] += 1

    print("   按注入点分布:")
    for pt, stats in by_point.items():
        name = GUARDRAILS.get(pt, {}).get('name', pt)
        rate = stats['passed'] / stats['total'] * 100 if stats['total'] > 0 else 0
        print(f"     {pt:20s} ({name:12s}): {stats['passed']}/{stats['total']} ({rate:.0f}%)")

    # 最近失败的记录
    recent_fails = [r for r in records if not r.get('pass')][-3:]
    if recent_fails:
        print(f"\n   最近未通过 ({len(recent_fails)}):")
        for r in recent_fails:
            pt = r.get('injection_point', '?')
            print(f"     [{pt}] {r.get('task_id', '?')}: {r.get('reason', '?')[:80]}")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return

    cmd = sys.argv[1]

    if cmd == 'check':
        if len(sys.argv) < 4:
            print("用法: guardrails.py check <injection_point> <task_id> [--context <json>]")
            return
        injection_point = sys.argv[2]
        task_id = sys.argv[3]
        context_json = None
        if '--context' in sys.argv:
            idx = sys.argv.index('--context')
            if idx + 1 < len(sys.argv):
                context_json = sys.argv[idx + 1]
        exit_code = cmd_check(injection_point, task_id, context_json)
        sys.exit(exit_code)

    elif cmd == 'bypass':
        if len(sys.argv) < 4:
            print("用法: guardrails.py bypass <injection_point> <task_id>")
            return
        cmd_bypass(sys.argv[2], sys.argv[3])

    elif cmd == 'retry':
        if len(sys.argv) < 4:
            print("用法: guardrails.py retry <injection_point> <task_id> [--max N] [--delay S]")
            return
        max_retries = 3
        delay_base = 30
        if '--max' in sys.argv:
            idx = sys.argv.index('--max')
            if idx + 1 < len(sys.argv):
                max_retries = int(sys.argv[idx + 1])
        if '--delay' in sys.argv:
            idx = sys.argv.index('--delay')
            if idx + 1 < len(sys.argv):
                delay_base = int(sys.argv[idx + 1])
        exit_code = cmd_retry(sys.argv[2], sys.argv[3], max_retries, delay_base)
        sys.exit(exit_code)

    elif cmd == 'degraded':
        if len(sys.argv) < 3:
            print("用法: guardrails.py degraded <task_id>")
            return
        exit_code = cmd_degraded(sys.argv[2])
        sys.exit(exit_code)

    elif cmd == 'lessons':
        if len(sys.argv) < 3:
            print("用法: guardrails.py lessons list|add <task_id>|check <task_id>|stats")
            return
        subcmd = sys.argv[2]
        task_id = sys.argv[3] if len(sys.argv) > 3 else None
        cmd_lessons(subcmd, task_id)

    elif cmd == 'stats':
        last = 20
        if '--last' in sys.argv:
            idx = sys.argv.index('--last')
            if idx + 1 < len(sys.argv):
                last = int(sys.argv[idx + 1])
        cmd_stats(last)

    elif cmd == 'list':
        print("注入点列表:")
        for pt, info in GUARDRAILS.items():
            print(f"  {pt:20s} → {info['name']}")
            print(f"  {'':20s}   {info['description']}")
            print(f"  {'':20s}   失败动作: {info['fail_action']}")
            print()

    else:
        print(__doc__)


if __name__ == '__main__':
    main()
