#!/usr/bin/env python3
"""
三省六部 v3.0 · 六部横向 Handoff 协议引擎
==========================================

实现 OpenAI Swarm 风格的 handoff 原语，允许六部在执行过程中
直接移交子任务给兄弟部门，无需回到尚书省重新派发。

用法:
  python3 handoff.py request <task_id> <from_dept> <to_dept> "<goal>" [--priority high|normal] [--deadline <mins>] [--context <text>]
  python3 handoff.py accept <handoff_id>
  python3 handoff.py reject <handoff_id> "<reason>"
  python3 handoff.py status <handoff_id>
  python3 handoff.py list [--task <task_id>] [--dept <dept>]
  python3 handoff.py stats

约束:
  - 每个任务最多 3 次横向 handoff
  - 必须记录到 audit_log
  - 被 handoff 的部门有权拒绝
  - 拒绝后回退到尚书省重新派发
"""

import json
import os
import sys
import pathlib
import hashlib
import argparse
from datetime import datetime, timezone, timedelta

HANDOFF_FILE = os.environ.get(
    'HANDOFF_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'handoffs.json')
)

KANBAN_FILE = os.environ.get(
    'KANBAN_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'kanban.json')
)

MAX_HANDOFFS_PER_TASK = 3


def load_handoffs():
    if os.path.exists(HANDOFF_FILE):
        with open(HANDOFF_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"handoffs": {}, "index": 0}


def save_handoffs(data):
    os.makedirs(os.path.dirname(HANDOFF_FILE), exist_ok=True)
    with open(HANDOFF_FILE, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def load_board():
    if os.path.exists(KANBAN_FILE):
        with open(KANBAN_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"tasks": {}, "flow": []}


def save_board(board):
    os.makedirs(os.path.dirname(KANBAN_FILE), exist_ok=True)
    with open(KANBAN_FILE, 'w', encoding='utf-8') as f:
        json.dump(board, f, ensure_ascii=False, indent=2)


def count_handoffs(task_id):
    """统计某任务的 handoff 次数"""
    data = load_handoffs()
    return sum(1 for h in data['handoffs'].values()
               if h.get('task_id') == task_id)


def generate_handoff_id():
    """生成 handoff ID: HO-{timestamp}-{seq}"""
    data = load_handoffs()
    data['index'] += 1
    save_handoffs(data)
    ts = datetime.now().strftime('%m%d%H%M')
    return f"HO-{ts}-{data['index']:03d}"


def cmd_request(task_id, from_dept, to_dept, goal, priority='normal',
                deadline=None, context=None):
    """创建 handoff 请求"""
    # 检查 handoff 次数
    current_count = count_handoffs(task_id)
    if current_count >= MAX_HANDOFFS_PER_TASK:
        print(f"❌ 任务 {task_id} 已达到最大 handoff 次数 ({MAX_HANDOFFS_PER_TASK})")
        print(f"   请回退到尚书省重新派发")
        return 1

    # 验证部门
    valid_depts = ['吏部', '户部', '礼部', '兵部', '刑部', '工部']
    if from_dept not in valid_depts or to_dept not in valid_depts:
        print(f"❌ 无效部门: {from_dept} 或 {to_dept}")
        print(f"   有效部门: {', '.join(valid_depts)}")
        return 1

    if from_dept == to_dept:
        print(f"❌ 不能 handoff 给自己 ({from_dept})")
        return 1

    # 创建 handoff 记录
    handoff_id = generate_handoff_id()
    now = datetime.now(timezone.utc)

    handoff = {
        "handoff_id": handoff_id,
        "task_id": task_id,
        "from": from_dept,
        "to": to_dept,
        "status": "pending",  # pending | accepted | rejected | completed | expired
        "goal": goal,
        "priority": priority,
        "deadline": deadline,
        "context": context or "",
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
        "accepted_at": None,
        "completed_at": None,
        "result": None,
        "reject_reason": None,
        "chain": [],  # 转交链: 记录多次转交
    }

    # 存储
    data = load_handoffs()
    data['handoffs'][handoff_id] = handoff
    save_handoffs(data)

    # 记录到 kanban flow
    board = load_board()
    if task_id in board['tasks']:
        board['flow'].append({
            "task_id": task_id,
            "from": from_dept,
            "to": to_dept,
            "remark": f"🔀 Handoff [{handoff_id}]: {goal[:60]}",
            "at": now.isoformat(),
        })
        board['tasks'][task_id].setdefault('audit_log', []).append({
            "at": now.isoformat(),
            "action": f"handoff_requested: {from_dept} → {to_dept} [{handoff_id}]",
            "by": from_dept,
            "desc": goal[:120],
        })
        save_board(board)

    print(f"🔀 Handoff 请求已创建: {handoff_id}")
    print(f"   任务: {task_id} ({current_count+1}/{MAX_HANDOFFS_PER_TASK})")
    print(f"   方向: {from_dept} → {to_dept}")
    print(f"   目标: {goal[:80]}")
    print(f"   优先级: {priority}")
    if deadline:
        print(f"   期限: {deadline}分钟")
    print(f"\n   {to_dept} 请执行:")
    print(f"   handoff.py accept {handoff_id}     # 接受")
    print(f"   handoff.py reject {handoff_id} \"<理由>\"  # 拒绝")

    return 0


def cmd_accept(handoff_id):
    """接受 handoff 请求"""
    data = load_handoffs()
    if handoff_id not in data['handoffs']:
        print(f"❌ Handoff {handoff_id} 不存在")
        return 1

    h = data['handoffs'][handoff_id]
    if h['status'] != 'pending':
        print(f"❌ Handoff {handoff_id} 状态为 {h['status']}，无法接受")
        return 1

    now = datetime.now(timezone.utc)
    h['status'] = 'accepted'
    h['accepted_at'] = now.isoformat()
    h['updated_at'] = now.isoformat()
    save_handoffs(data)

    # 记录到 kanban
    board = load_board()
    if h['task_id'] in board['tasks']:
        board['flow'].append({
            "task_id": h['task_id'],
            "from": h['to'],
            "to": h['to'],
            "remark": f"✅ Handoff 接受 [{handoff_id}]: {h['goal'][:60]}",
            "at": now.isoformat(),
        })
        board['tasks'][h['task_id']].setdefault('audit_log', []).append({
            "at": now.isoformat(),
            "action": f"handoff_accepted: {handoff_id} by {h['to']}",
            "by": h['to'],
            "desc": h['goal'][:120],
        })
        save_board(board)

    print(f"✅ Handoff {handoff_id} 已被 {h['to']} 接受")
    print(f"   目标: {h['goal'][:80]}")
    print(f"   来自: {h['from']}")
    print(f"\n   完成时执行:")
    print(f"   handoff.py complete {handoff_id} \"<结果摘要>\"")

    return 0


def cmd_reject(handoff_id, reason):
    """拒绝 handoff 请求，回退到尚书省"""
    data = load_handoffs()
    if handoff_id not in data['handoffs']:
        print(f"❌ Handoff {handoff_id} 不存在")
        return 1

    h = data['handoffs'][handoff_id]
    if h['status'] != 'pending':
        print(f"❌ Handoff {handoff_id} 状态为 {h['status']}，无法拒绝")
        return 1

    now = datetime.now(timezone.utc)
    h['status'] = 'rejected'
    h['reject_reason'] = reason
    h['updated_at'] = now.isoformat()
    save_handoffs(data)

    # 记录到 kanban
    board = load_board()
    if h['task_id'] in board['tasks']:
        board['flow'].append({
            "task_id": h['task_id'],
            "from": h['to'],
            "to": '尚书省',
            "remark": f"❌ Handoff 拒绝 [{handoff_id}]: {reason[:60]}",
            "at": now.isoformat(),
        })
        board['tasks'][h['task_id']].setdefault('audit_log', []).append({
            "at": now.isoformat(),
            "action": f"handoff_rejected: {handoff_id} by {h['to']} → 回退尚书省",
            "by": h['to'],
            "desc": f"理由: {reason[:120]}",
        })
        save_board(board)

    print(f"❌ Handoff {handoff_id} 已被 {h['to']} 拒绝")
    print(f"   理由: {reason}")
    print(f"   回退到: 尚书省（请重新派发）")

    return 0


def cmd_complete(handoff_id, result):
    """完成 handoff 子任务"""
    data = load_handoffs()
    if handoff_id not in data['handoffs']:
        print(f"❌ Handoff {handoff_id} 不存在")
        return 1

    h = data['handoffs'][handoff_id]
    if h['status'] != 'accepted':
        print(f"❌ Handoff {handoff_id} 状态为 {h['status']}，无法完成")
        return 1

    now = datetime.now(timezone.utc)
    h['status'] = 'completed'
    h['result'] = result
    h['completed_at'] = now.isoformat()
    h['updated_at'] = now.isoformat()
    save_handoffs(data)

    # 记录到 kanban
    board = load_board()
    if h['task_id'] in board['tasks']:
        board['flow'].append({
            "task_id": h['task_id'],
            "from": h['to'],
            "to": h['from'],
            "remark": f"✅ Handoff 完成 [{handoff_id}]: {result[:60]}",
            "at": now.isoformat(),
        })
        board['tasks'][h['task_id']].setdefault('audit_log', []).append({
            "at": now.isoformat(),
            "action": f"handoff_completed: {handoff_id} → {h['from']}",
            "by": h['to'],
            "desc": f"结果: {result[:120]}",
        })
        save_board(board)

    # 计算耗时
    created = datetime.fromisoformat(h['created_at'])
    elapsed = (now - created).total_seconds()
    elapsed_str = f"{int(elapsed//60)}分{int(elapsed%60)}秒" if elapsed < 3600 else f"{int(elapsed//3600)}h{int(elapsed%3600//60)}分"

    print(f"✅ Handoff {handoff_id} 完成")
    print(f"   执行方: {h['to']}")
    print(f"   回调: {h['from']}")
    print(f"   耗时: {elapsed_str}")
    print(f"   结果: {result[:120]}")

    return 0


def cmd_status(handoff_id):
    """查看 handoff 状态"""
    data = load_handoffs()
    if handoff_id not in data['handoffs']:
        print(f"❌ Handoff {handoff_id} 不存在")
        return 1

    h = data['handoffs'][handoff_id]
    icons = {
        'pending': '⏳',
        'accepted': '🔄',
        'rejected': '❌',
        'completed': '✅',
        'expired': '⏰',
    }

    icon = icons.get(h['status'], '❓')
    print(f"{icon} Handoff: {h['handoff_id']}")
    print(f"   任务: {h['task_id']}")
    print(f"   方向: {h['from']} → {h['to']}")
    print(f"   状态: {h['status']}")
    print(f"   优先级: {h.get('priority', 'normal')}")
    print(f"   目标: {h['goal']}")
    if h.get('deadline'):
        print(f"   期限: {h['deadline']}分钟")
    if h.get('context'):
        print(f"   上下文: {h['context'][:200]}")
    print(f"   创建: {h['created_at'][:19]}")
    if h.get('accepted_at'):
        print(f"   接受: {h['accepted_at'][:19]}")
    if h.get('completed_at'):
        created = datetime.fromisoformat(h['created_at'])
        completed = datetime.fromisoformat(h['completed_at'])
        elapsed = (completed - created).total_seconds()
        print(f"   完成: {h['completed_at'][:19]} (耗时 {int(elapsed//60)}分)")
    if h.get('result'):
        print(f"   结果: {h['result'][:200]}")
    if h.get('reject_reason'):
        print(f"   拒绝理由: {h['reject_reason']}")
    if h.get('chain'):
        print(f"   转交链: {' → '.join(h['chain'])}")

    return 0


def cmd_list(task_id=None, dept=None):
    """列出 handoff 请求"""
    data = load_handoffs()
    handoffs = list(data['handoffs'].values())

    if task_id:
        handoffs = [h for h in handoffs if h['task_id'] == task_id]
    if dept:
        handoffs = [h for h in handoffs if h['from'] == dept or h['to'] == dept]

    if not handoffs:
        print("📋 暂无 Handoff 记录")
        return

    handoffs.sort(key=lambda h: h['created_at'], reverse=True)

    print(f"📋 六部 Handoff 记录 ({len(handoffs)}条)")
    print("-" * 75)

    icons = {'pending': '⏳', 'accepted': '🔄', 'rejected': '❌',
             'completed': '✅', 'expired': '⏰'}

    for h in handoffs:
        icon = icons.get(h['status'], '❓')
        goal_short = h['goal'][:35]
        print(f"  {icon} {h['handoff_id']:14s} | {h['from']:4s}→{h['to']:4s} | "
              f"{h['task_id']:20s} | {h['status']:10s} | {goal_short}")


def cmd_stats():
    """Handoff 统计"""
    data = load_handoffs()
    handoffs = list(data['handoffs'].values())

    if not handoffs:
        print("📊 暂无 Handoff 统计")
        return

    total = len(handoffs)
    by_status = {}
    by_pair = {}
    by_task = {}

    for h in handoffs:
        st = h['status']
        by_status[st] = by_status.get(st, 0) + 1

        pair = f"{h['from']}→{h['to']}"
        by_pair[pair] = by_pair.get(pair, 0) + 1

        tid = h['task_id']
        by_task[tid] = by_task.get(tid, 0) + 1

    completed = sum(1 for h in handoffs if h['status'] == 'completed')
    rejected = sum(1 for h in handoffs if h['status'] == 'rejected')
    acceptance_rate = (completed / (completed + rejected) * 100) if (completed + rejected) > 0 else 0

    print("📊 六部 Handoff 统计")
    print(f"   总次数: {total}")
    print(f"   完成: {completed} | 拒绝: {rejected}")
    print(f"   接受率: {acceptance_rate:.1f}%")

    print(f"\n   按状态:")
    for st in ['pending', 'accepted', 'completed', 'rejected']:
        if st in by_status:
            icon = {'pending': '⏳', 'accepted': '🔄', 'completed': '✅', 'rejected': '❌'}
            print(f"     {icon.get(st, '❓')} {st:10s}: {by_status[st]}")

    print(f"\n   热门通道:")
    for pair, count in sorted(by_pair.items(), key=lambda x: -x[1])[:5]:
        print(f"     {pair:10s}: {count}次")

    # 接近限制的任务
    print(f"\n   接近 Handoff 限制的任务:")
    for tid, count in sorted(by_task.items(), key=lambda x: -x[1]):
        if count >= MAX_HANDOFFS_PER_TASK - 1:
            warning = " ⚠️ 已达上限" if count >= MAX_HANDOFFS_PER_TASK else " ⚡ 接近上限"
            board = load_board()
            title = board['tasks'].get(tid, {}).get('title', '?')[:40]
            print(f"     {tid}: {count}/{MAX_HANDOFFS_PER_TASK} {warning} | {title}")


def main():
    parser = argparse.ArgumentParser(description='六部横向 Handoff 协议引擎')
    sub = parser.add_subparsers(dest='command')

    # request
    p_req = sub.add_parser('request', help='创建 handoff 请求')
    p_req.add_argument('task_id')
    p_req.add_argument('from_dept')
    p_req.add_argument('to_dept')
    p_req.add_argument('goal')
    p_req.add_argument('--priority', default='normal')
    p_req.add_argument('--deadline', type=int)
    p_req.add_argument('--context')

    # accept
    p_acc = sub.add_parser('accept', help='接受 handoff 请求')
    p_acc.add_argument('handoff_id')

    # reject
    p_rej = sub.add_parser('reject', help='拒绝 handoff 请求')
    p_rej.add_argument('handoff_id')
    p_rej.add_argument('reason')

    # complete
    p_cmp = sub.add_parser('complete', help='完成 handoff 子任务')
    p_cmp.add_argument('handoff_id')
    p_cmp.add_argument('result')

    # status
    p_st = sub.add_parser('status', help='查看 handoff 状态')
    p_st.add_argument('handoff_id')

    # list
    p_ls = sub.add_parser('list', help='列出 handoff 记录')
    p_ls.add_argument('--task')
    p_ls.add_argument('--dept')

    # stats
    sub.add_parser('stats', help='Handoff 统计')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    if args.command == 'request':
        sys.exit(cmd_request(args.task_id, args.from_dept, args.to_dept,
                             args.goal, args.priority, args.deadline, args.context))
    elif args.command == 'accept':
        sys.exit(cmd_accept(args.handoff_id))
    elif args.command == 'reject':
        sys.exit(cmd_reject(args.handoff_id, args.reason))
    elif args.command == 'complete':
        sys.exit(cmd_complete(args.handoff_id, args.result))
    elif args.command == 'status':
        cmd_status(args.handoff_id)
    elif args.command == 'list':
        cmd_list(args.task, args.dept)
    elif args.command == 'stats':
        cmd_stats()


if __name__ == '__main__':
    main()
