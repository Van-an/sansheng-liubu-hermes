#!/usr/bin/env python3
"""
都察院 · 实时监察引擎 v3.3
==========================
持续扫描 kanban.json 中所有活跃任务，执行 5 项实时监察检查。
设计为 cron job 脚本（每 5 分钟运行），也支持手动触发。

用法:
  python3 duchayuan_monitor.py              # 扫描所有活跃任务
  python3 duchayuan_monitor.py --task JJC-xxx  # 单任务扫描
  python3 duchayuan_monitor.py --mark-frozen   # 自动冻结超时任务
  python3 duchayuan_monitor.py --json          # JSON 输出（供程序消费）
  python3 duchayuan_monitor.py --help

5 项监察检查:
  1. 状态跳步检测 — 甲级任务跳过必要环节（如 Drafting→Assigning 跳过 Reviewing）
  2. 签署缺失检测 — Task Card 缺少必要部门签署
  3. 超时冻结 — 状态停留超过阈值，自动标记 Frozen
  4. Handoff 超限 — 横向 handoff 超过 3 次
  5. Checkpoint 缺失 — 执行超 30 分钟未保存 checkpoint
"""

import json
import os
import sys
import pathlib
import urllib.request
from datetime import datetime, timedelta, timezone

HOME = pathlib.Path.home()
SANSHENG_DIR = HOME / '.hermes' / 'sansheng'
KANBAN_FILE = os.environ.get('KANBAN_FILE', str(SANSHENG_DIR / 'kanban.json'))
CONFIG_FILE = os.environ.get('SANSHENG_CONFIG', str(SANSHENG_DIR / 'config.json'))
CARDS_DIR = os.environ.get('CARDS_DIR', str(SANSHENG_DIR / 'cards'))

# 非终态（需要监察的状态）
TERMINAL_STATES = {'Done', 'Archived', 'Cancelled'}
ACTIVE_STATES = {'Created', 'Drafting', 'Reviewing', 'Approved', 'Rejected',
                 'Assigning', 'Executing', 'HITL_Waiting', 'Auditing', 'Resuming'}

# 甲级任务必须经历的环节（按顺序）
REQUIRED_FLOWS_JIA = [
    ('中书省', '门下省'),   # 必须经过门下审议
    ('中书省', '尚书省'),   # 必须经过尚书执行
]

# 超时阈值（秒）
DEFAULT_TIMEOUTS = {
    'Drafting': 1800,     # 30 分钟
    'Reviewing': 900,     # 15 分钟
    'Assigning': 600,     # 10 分钟
    'Executing': 7200,    # 2 小时
    'Auditing': 3600,     # 1 小时
    'HITL_Waiting': 1800, # 30 分钟
}


def load_board():
    if os.path.exists(KANBAN_FILE):
        with open(KANBAN_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"tasks": {}, "flow": []}


def save_board(board):
    os.makedirs(os.path.dirname(KANBAN_FILE), exist_ok=True)
    with open(KANBAN_FILE, 'w', encoding='utf-8') as f:
        json.dump(board, f, ensure_ascii=False, indent=2)


def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def get_timestamp():
    return datetime.now(timezone.utc).isoformat()


def parse_time(iso_str):
    try:
        dt = datetime.fromisoformat(iso_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def now_utc():
    return datetime.now(timezone.utc)


def get_task_cards(task_id):
    """获取某任务的所有 Task Card"""
    cards = []
    if os.path.isdir(CARDS_DIR):
        for fname in os.listdir(CARDS_DIR):
            if fname.endswith('.json') and task_id in fname:
                card_path = os.path.join(CARDS_DIR, fname)
                try:
                    with open(card_path, 'r', encoding='utf-8') as f:
                        cards.append(json.load(f))
                except (json.JSONDecodeError, IOError):
                    pass
    return cards


class MonitorFindings:
    """收集监察发现"""
    def __init__(self, task_id):
        self.task_id = task_id
        self.findings = []
        self.alerts = []

    def add(self, category, severity, message):
        self.findings.append({
            "category": category,
            "severity": severity,  # warning, critical, info
            "message": message,
        })
        if severity in ('critical', 'warning'):
            self.alerts.append(f"[{severity}] {category}: {message}")

    @property
    def has_critical(self):
        return any(f['severity'] == 'critical' for f in self.findings)

    @property
    def has_warnings(self):
        return any(f['severity'] == 'warning' for f in self.findings)

    def __len__(self):
        return len(self.findings)


def check_state_jumps(task, flows):
    """检查1: 状态跳步检测"""
    findings = MonitorFindings(task['id'])
    level = task.get('level', '丙')

    if level not in ('甲', '甲+'):
        return findings  # 只有甲级需要检查

    # 甲级任务必须有门下省审议环节
    task_flows = [f for f in flows if f.get('task_id') == task['id']]
    flow_pairs = [(f.get('from', ''), f.get('to', '')) for f in task_flows]

    has_menxia = any(pair in flow_pairs for pair in [('中书省', '门下省'), ('门下省', '中书省')])
    has_shangshu = any(pair in flow_pairs for pair in [('中书省', '尚书省')])
    has_duchayuan = any(pair in flow_pairs for pair in [('中书省', '都察院'), ('都察院', '中书省')])

    state = task.get('state', '')
    audit_logs = task.get('audit_log', [])

    if not has_menxia and state in ('Assigning', 'Executing', 'Auditing', 'Done'):
        # 已经到了下游但没走过门下省
        findings.add('状态跳步', 'critical',
                     f'甲级任务未经过门下省审议即进入 {state}，缺少 review_approved guardrail')

    if not has_shangshu and state in ('Auditing', 'Done'):
        findings.add('状态跳步', 'critical',
                     f'甲级任务未经过尚书省执行即进入 {state}')

    # 等级矛盾：kanban level vs 实际流程
    if level in ('甲', '甲+'):
        if not (has_menxia or has_shangshu):
            state_changes = [a for a in audit_logs if 'state_change' in a.get('action', '')]
            if len(state_changes) >= 2:
                findings.add('等级矛盾', 'warning',
                             '甲级任务未检测到门下省或尚书省流转记录，可能存在等级与实际流程不一致')

    return findings


def check_signatures(task):
    """检查2: 签署缺失检测"""
    findings = MonitorFindings(task['id'])
    level = task.get('level', '丙')

    required_signers = {
        '甲+': ['中书省', '门下省'],
        '甲': ['中书省', '门下省'],
        '乙': ['中书省'],
    }.get(level, [])

    if not required_signers:
        return findings

    cards = get_task_cards(task['id'])

    if not cards:
        # 甲/乙级任务应该有 Task Card
        if level in ('甲', '甲+'):
            findings.add('签署缺失', 'critical',
                         f'{level}级任务缺少 Task Card，无法验证签署链')
        elif level == '乙':
            findings.add('签署缺失', 'warning',
                         '乙级任务缺少 Task Card')
        return findings

    for card in cards:
        signers = card.get('signers', card.get('signed_by', []))
        if isinstance(signers, list):
            signed_orgs = [s.get('org', s) if isinstance(s, dict) else s for s in signers]
        else:
            signed_orgs = []

        missing = [s for s in required_signers if s not in signed_orgs]
        if missing:
            findings.add('签署缺失', 'warning',
                         f'Task Card {card.get("id", "?")} 缺少签署: {", ".join(missing)}')

    return findings


def check_timeout(task, mark_frozen=False):
    """检查3: 超时检测"""
    config = load_config()
    timeouts = {**DEFAULT_TIMEOUTS, **config.get('timeout', {})}
    total_sla = timeouts.get('total_sla', 14400)

    findings = MonitorFindings(task['id'])
    now = now_utc()
    state = task.get('state', '')

    if state in TERMINAL_STATES:
        return findings

    updated = parse_time(task.get('updated_at', ''))
    created = parse_time(task.get('created_at', ''))

    # 状态级超时
    if updated:
        stale_seconds = (now - updated).total_seconds()
        threshold = timeouts.get(state, 3600)

        # urgent 任务超时减半
        flags = task.get('flags', task.get('special_flags', ''))
        if 'urgent' in str(flags):
            threshold = threshold // 2

        if stale_seconds > threshold:
            stale_min = int(stale_seconds // 60)
            findings.add('超时', 'critical',
                         f'状态 {state} 已持续 {stale_min} 分钟（阈值 {threshold//60} 分钟）')

            if mark_frozen:
                # 写回 kanban
                board = load_board()
                if task['id'] in board['tasks']:
                    t = board['tasks'][task['id']]
                    if t.get('state') not in TERMINAL_STATES:
                        t['state'] = 'Frozen'
                        t['updated_at'] = get_timestamp()
                        t.setdefault('audit_log', []).append({
                            "at": get_timestamp(),
                            "action": "auto_frozen: 都察院实时监察 — 状态超时",
                            "by": "duchayuan_monitor",
                            "desc": f"{state} 已持续 {stale_min} 分钟，自动冻结"
                        })
                        save_board(board)
                        findings.add('自动冻结', 'critical',
                                     f'已将任务 {task["id"]} 标记为 Frozen')

    # 总 SLA 超时
    if created and state not in TERMINAL_STATES:
        total_elapsed = (now - created).total_seconds()
        if total_elapsed > total_sla:
            total_h = int(total_elapsed // 3600)
            findings.add('超时', 'critical',
                         f'任务总耗时 {total_h} 小时，超过 SLA {total_sla//3600} 小时')

    return findings


def check_handoff_limits(task):
    """检查4: Handoff 超限"""
    findings = MonitorFindings(task['id'])

    handoff_file = os.environ.get(
        'HANDOFF_FILE',
        str(SANSHENG_DIR / 'handoffs.json')
    )

    if not os.path.exists(handoff_file):
        return findings

    try:
        with open(handoff_file, 'r', encoding='utf-8') as f:
            hf_data = json.load(f)
    except (json.JSONDecodeError, IOError):
        return findings

    task_handoffs = [
        h for h in hf_data.get('handoffs', {}).values()
        if h.get('task_id') == task['id']
    ]

    if len(task_handoffs) > 3:
        findings.add('Handoff超限', 'warning',
                     f'任务已发起 {len(task_handoffs)} 次 Handoff（上限 3 次）')

    # 检查是否有 pending 过久的 handoff
    now = now_utc()
    for h in task_handoffs:
        if h.get('status') == 'pending':
            created_h = parse_time(h.get('created_at', ''))
            if created_h:
                pending_min = (now - created_h).total_seconds() / 60
                if pending_min > 30:
                    findings.add('Handoff超时', 'warning',
                                 f'Handoff {h.get("id", "?")} 已 pending {int(pending_min)} 分钟')

    return findings


def check_checkpoint_missing(task):
    """检查5: Checkpoint 缺失"""
    findings = MonitorFindings(task['id'])
    state = task.get('state', '')

    if state in TERMINAL_STATES | {'Created', 'HITL_Waiting'}:
        return findings

    updated = parse_time(task.get('updated_at', ''))
    if not updated:
        return findings

    now = now_utc()
    elapsed_min = (now - updated).total_seconds() / 60

    # 执行超过 30 分钟但 2 小时内无新 checkpoint → 提醒
    last_checkpoint = task.get('last_checkpoint', '')
    if not last_checkpoint and elapsed_min > 30:
        findings.add('Checkpoint缺失', 'warning',
                     f'任务已执行 {int(elapsed_min)} 分钟但从未保存 checkpoint')

    # 有 checkpoint 但太旧
    if last_checkpoint:
        audit_logs = task.get('audit_log', [])
        ckpt_actions = [a for a in audit_logs if 'checkpoint' in a.get('action', '')]
        if ckpt_actions:
            last_ckpt_time = parse_time(ckpt_actions[-1].get('at', ''))
            if last_ckpt_time:
                since_ckpt = (now - last_ckpt_time).total_seconds() / 60
                if since_ckpt > 60:  # 1 小时无新 checkpoint
                    findings.add('Checkpoint过期', 'warning',
                                 f'最近 checkpoint 已过 {int(since_ckpt)} 分钟')

    return findings


def monitor_task(task, flows, mark_frozen=False):
    """对单个任务执行全部 5 项检查"""
    all_findings = []

    for check_fn in [check_state_jumps, check_signatures, check_timeout,
                     check_handoff_limits, check_checkpoint_missing]:
        if check_fn == check_timeout:
            result = check_fn(task, mark_frozen=mark_frozen)
        else:
            result = check_fn(task) if check_fn != check_state_jumps else check_fn(task, flows)
        all_findings.append(result)

    return all_findings


def monitor_all(mark_frozen=False):
    """扫描所有活跃任务"""
    board = load_board()
    tasks = board['tasks']
    flows = board.get('flow', [])

    active_tasks = [
        t for t in tasks.values()
        if t.get('state', '') not in TERMINAL_STATES
    ]

    all_results = {}
    total_alerts = 0

    for task in active_tasks:
        findings = monitor_task(task, flows, mark_frozen=mark_frozen)
        all_results[task['id']] = findings

        # 写 audit_log
        t = tasks[task['id']]
        for fg in findings:
            if fg.findings:
                total_alerts += len(fg.alerts)
                t.setdefault('audit_log', []).append({
                    "at": get_timestamp(),
                    "action": f"duchayuan_monitor: 发现 {len(fg.findings)} 项",
                    "by": "duchayuan_monitor",
                    "desc": "; ".join(fg.alerts[:3])[:300],
                })

    # 如果有 audit_log 写入，保存看板
    if total_alerts > 0 or mark_frozen:
        save_board(board)

    return all_results, total_alerts


def format_report(all_results, total_alerts):
    """格式化输出报告"""
    if total_alerts == 0:
        return None  # 无问题，静默

    lines = ["🛡️ 都察院 · 实时监察报告", f"时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ""]

    for task_id, findings_list in all_results.items():
        task_alerts = []
        for fg in findings_list:
            task_alerts.extend(fg.alerts)

        if not task_alerts:
            continue

        lines.append(f"📋 {task_id}")
        for alert in task_alerts[:10]:  # 每个任务最多 10 条
            lines.append(f"  {alert}")
        lines.append("")

    lines.append(f"共 {total_alerts} 条告警 | {'--mark-frozen 未启用，超时任务未冻结' if 'mark_frozen' not in sys.argv else '超时任务已自动冻结'}")
    lines.append("─" * 50)

    return "\n".join(lines)


def send_feishu_alert(all_results, total_alerts, webhook_url, mark_frozen):
    """发送飞书卡片告警。只推送 critical 级别告警。"""
    now_str = datetime.now().strftime('%Y-%m-%d %H:%M')

    # 收集 critical 告警
    critical_tasks = {}
    for task_id, findings_list in all_results.items():
        criticals = []
        for fg in findings_list:
            for f in fg.findings:
                if f['severity'] == 'critical':
                    criticals.append(f['message'])
        if criticals:
            critical_tasks[task_id] = criticals

    if not critical_tasks:
        return False  # 没有 critical 告警，不推送

    # 构建飞书卡片内容
    elements = [
        {
            "tag": "div",
            "text": {
                "tag": "lark_md",
                "content": f"**时间**: {now_str}\n**共 {total_alerts} 条告警，{len(critical_tasks)} 个任务有 critical 告警"
                + (f"，{sum(1 for _, fgs in all_results.items() for fg in fgs for f in fg.findings if f.get('category') == '自动冻结')} 个已自动冻结" if mark_frozen else "")
            }
        },
        {"tag": "hr"}
    ]

    for task_id, msgs in critical_tasks.items():
        md_lines = [f"**📋 {task_id}**"]
        for msg in msgs[:5]:  # 每任务最多 5 条
            md_lines.append(f"🔴 {msg}")
        elements.append({
            "tag": "div",
            "text": {"tag": "lark_md", "content": "\n".join(md_lines)}
        })
        elements.append({"tag": "hr"})

    elements.append({
        "tag": "div",
        "text": {
            "tag": "lark_md",
            "content": "💡 恢复命令: `kanban.py state <id> Resuming`"
        }
    })

    payload = {
        "msg_type": "interactive",
        "card": {
            "header": {
                "title": {"tag": "plain_text", "content": "🚨 都察院实时监察 · Critical 告警"},
                "template": "red"
            },
            "elements": elements
        }
    }

    try:
        req = urllib.request.Request(
            webhook_url,
            data=json.dumps(payload).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST'
        )
        resp = urllib.request.urlopen(req, timeout=10)
        result = json.loads(resp.read().decode('utf-8'))
        if result.get('code') == 0:
            print(f"[feishu] 已推送 {len(critical_tasks)} 个任务的 critical 告警", file=sys.stderr)
            return True
        else:
            print(f"[feishu] 推送失败: code={result.get('code')} msg={result.get('msg')}", file=sys.stderr)
            return False
    except Exception as e:
        print(f"[feishu] 推送异常: {e}", file=sys.stderr)
        return False


def main():
    import argparse
    parser = argparse.ArgumentParser(description='都察院实时监察引擎 v3.3')
    parser.add_argument('--task', type=str, help='仅监察指定任务')
    parser.add_argument('--mark-frozen', action='store_true', help='自动冻结超时任务')
    parser.add_argument('--json', action='store_true', help='JSON 输出')
    parser.add_argument('--feishu-webhook', type=str, default=None,
                        help='飞书 Webhook URL（仅推送 critical 告警）')
    args = parser.parse_args()

    board = load_board()
    flows = board.get('flow', [])

    if args.task:
        task = board['tasks'].get(args.task)
        if not task:
            print(f"❌ 任务 {args.task} 不存在")
            sys.exit(1)
        findings = monitor_task(task, flows, mark_frozen=args.mark_frozen)
        all_results = {args.task: findings}
        total_alerts = sum(len(fg.findings) for fg in findings)
    else:
        all_results, total_alerts = monitor_all(mark_frozen=args.mark_frozen)

    if args.json:
        output = {}
        for tid, fgs in all_results.items():
            output[tid] = []
            for fg in fgs:
                output[tid].extend(fg.findings)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return

    report = format_report(all_results, total_alerts)
    if report:
        print(report)

    # 飞书推送 critical 告警
    if args.feishu_webhook and total_alerts > 0:
        send_feishu_alert(all_results, total_alerts, args.feishu_webhook, args.mark_frozen)
    # else: 无告警，静默退出（适合 cron no_agent=True 模式）


if __name__ == '__main__':
    main()
