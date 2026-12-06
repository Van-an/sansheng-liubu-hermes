#!/usr/bin/env python3
"""
三省六部 v3.0 · Nested Agent 专案小组引擎
==========================================

为复杂子任务组建临时专案小组（sub-crew），内部通过 handoff 自行协调，
只向尚书省汇报最终结果。灵感来源：AutoGen nested_chat + Claude Code sub-agent。

用法:
  python3 nested_agent.py create <task_id> "<name>" <leader_dept> <member_depts> "<goal>" [--complex]
  python3 nested_agent.py status <squad_id>
  python3 nested_agent.py report <squad_id>
  python3 nested_agent.py dissolve <squad_id> "<summary>"
  python3 nested_agent.py list [--task <task_id>]
  python3 nested_agent.py stats

专案小组结构:
  尚书省组建「专案小组-Z01」
    ├── 组长: 工部（牵头）
    ├── 组员: 兵部、刑部
    └── 目标: 完成「生产环境安全部署」
        ├── 工部: 编写部署脚本
        ├── 兵部: 安全审查（并行）
        └── 刑部: 测试验证（依赖前两者）
    → 内部完成后，组长向尚书省提交汇总报告
"""

import json
import os
import sys
import pathlib
import hashlib
from datetime import datetime, timezone

SQUADS_FILE = os.environ.get(
    'SQUADS_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'squads.json')
)

KANBAN_FILE = os.environ.get(
    'KANBAN_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'kanban.json')
)

VALID_DEPTS = ['吏部', '户部', '礼部', '兵部', '刑部', '工部']


def load_squads():
    if os.path.exists(SQUADS_FILE):
        with open(SQUADS_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"squads": {}, "index": 0}


def save_squads(data):
    os.makedirs(os.path.dirname(SQUADS_FILE), exist_ok=True)
    with open(SQUADS_FILE, 'w', encoding='utf-8') as f:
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


def generate_squad_id():
    data = load_squads()
    data['index'] += 1
    save_squads(data)
    return f"Z-{data['index']:02d}"


def plan_workflow(leader, members, goal):
    """根据目标自动规划小组工作流（启发式）"""
    workflow = []

    # 工部牵头 → 代码+部署
    if leader == '工部':
        workflow.append({"phase": 1, "mode": "parallel",
                         "tasks": [
                             {"dept": "工部", "task": "编写实现代码"},
                             {"dept": "礼部", "task": "编写配套文档"},
                         ]})
        phase2 = []
        if '兵部' in members:
            phase2.append({"dept": "兵部", "task": "安全审查"})
        if '刑部' in members:
            phase2.append({"dept": "刑部", "task": "代码审查和测试"})
        if phase2:
            workflow.append({"phase": 2, "mode": "parallel", "tasks": phase2})
        if '工部' in [t['dept'] for t in phase2]:
            pass
        else:
            workflow.append({"phase": 3, "mode": "serial",
                             "tasks": [{"dept": leader, "task": "部署上线"}]})

    # 户部牵头 → 数据分析
    elif leader == '户部':
        workflow.append({"phase": 1, "mode": "serial",
                         "tasks": [{"dept": "户部", "task": "数据采集与分析"}]})
        if '礼部' in members:
            workflow.append({"phase": 2, "mode": "serial",
                             "tasks": [{"dept": "礼部", "task": "分析报告撰写"}]})

    # 兵部牵头 → 安全审计
    elif leader == '兵部':
        workflow.append({"phase": 1, "mode": "parallel",
                         "tasks": [
                             {"dept": "兵部", "task": "安全漏洞扫描"},
                             {"dept": "刑部", "task": "合规审查"},
                         ]})
        if '工部' in members:
            workflow.append({"phase": 2, "mode": "serial",
                             "tasks": [{"dept": "工部", "task": "修复安全漏洞"}]})
        workflow.append({"phase": len(workflow) + 1, "mode": "serial",
                         "tasks": [{"dept": "兵部", "task": "复验安全修复"}]})

    # 通用回退
    else:
        workflow.append({"phase": 1, "mode": "parallel",
                         "tasks": [{"dept": d, "task": f"执行{goal[:30]}相关任务"}
                                   for d in [leader] + members]})

    return workflow


def cmd_create(task_id, name, leader_dept, member_depts_str, goal, is_complex=False):
    """创建专案小组"""
    if leader_dept not in VALID_DEPTS:
        print(f"❌ 无效组长部门: {leader_dept}")
        return 1

    members = [m.strip() for m in member_depts_str.split(',')]
    for m in members:
        if m not in VALID_DEPTS:
            print(f"❌ 无效组员部门: {m}")
            return 1

    if leader_dept in members:
        members.remove(leader_dept)

    all_depts = [leader_dept] + members

    squad_id = generate_squad_id()
    now = datetime.now(timezone.utc)

    workflow = plan_workflow(leader_dept, members, goal)

    squad = {
        "squad_id": squad_id,
        "task_id": task_id,
        "name": name,
        "leader": leader_dept,
        "members": members,
        "all_depts": all_depts,
        "goal": goal,
        "is_complex": is_complex,
        "status": "active",  # active | completed | dissolved
        "workflow": workflow,
        "handoffs": [],  # 内部 handoff 记录
        "outputs": {},   # 各部门产出
        "summary": None,
        "created_at": now.isoformat(),
        "updated_at": now.isoformat(),
        "completed_at": None,
    }

    data = load_squads()
    data['squads'][squad_id] = squad
    save_squads(data)

    # 记录到 kanban
    board = load_board()
    if task_id in board['tasks']:
        board['flow'].append({
            "task_id": task_id,
            "from": "尚书省",
            "to": f"专案小组-{squad_id}",
            "remark": f"🏗️ 组建专案小组 [{squad_id}] {name}: {goal[:50]}",
            "at": now.isoformat(),
        })
        board['tasks'][task_id].setdefault('audit_log', []).append({
            "at": now.isoformat(),
            "action": f"squad_created: {squad_id}",
            "by": "尚书省",
            "desc": f"组长={leader_dept} 组员={','.join(members)} 目标={goal[:100]}",
        })
        save_board(board)

    print(f"🏗️ 专案小组已组建: {squad_id}")
    print(f"   名称: {name}")
    print(f"   任务: {task_id}")
    print(f"   组长: {leader_dept}")
    print(f"   组员: {', '.join(members)}")
    print(f"   目标: {goal[:100]}")
    print(f"   复杂度: {'复杂' if is_complex else '常规'}")
    print(f"\n   工作流 ({len(workflow)} 阶段):")
    for phase in workflow:
        mode_icon = "∥" if phase['mode'] == 'parallel' else '→'
        print(f"     阶段{phase['phase']} [{mode_icon} {phase['mode']}]:")
        for task in phase['tasks']:
            print(f"       {task['dept']}: {task['task']}")

    print(f"\n   组内通信: 使用 handoff.py（内部 handoff 不计入任务限制）")
    print(f"   完成后执行: nested_agent.py dissolve {squad_id} \"<汇总报告>\"")

    return 0


def cmd_status(squad_id):
    """查看专案小组状态"""
    data = load_squads()
    if squad_id not in data['squads']:
        print(f"❌ 专案小组 {squad_id} 不存在")
        return 1

    s = data['squads'][squad_id]
    status_icon = {'active': '🔄', 'completed': '✅', 'dissolved': '🏁'}

    print(f"{status_icon.get(s['status'], '❓')} 专案小组: {squad_id}")
    print(f"   名称: {s['name']}")
    print(f"   任务: {s['task_id']}")
    print(f"   状态: {s['status']}")
    print(f"   组长: {s['leader']}")
    print(f"   组员: {', '.join(s['members'])}")
    print(f"   目标: {s['goal']}")
    print(f"   创建: {s['created_at'][:19]}")

    if s.get('workflow'):
        print(f"\n   工作流 ({len(s['workflow'])} 阶段):")
        for phase in s['workflow']:
            mode_icon = "∥" if phase['mode'] == 'parallel' else '→'
            print(f"     阶段{phase['phase']} [{mode_icon} {phase['mode']}]:")
            for task in phase['tasks']:
                print(f"       {task['dept']}: {task['task']}")

    if s.get('outputs'):
        print(f"\n   部门产出:")
        for dept, output in s['outputs'].items():
            print(f"     {dept}: {output[:100]}")

    if s.get('summary'):
        print(f"\n   汇总报告: {s['summary'][:200]}")

    if s.get('completed_at'):
        print(f"   完成: {s['completed_at'][:19]}")

    return 0


def cmd_add_output(squad_id, dept, output):
    """添加部门产出"""
    data = load_squads()
    if squad_id not in data['squads']:
        print(f"❌ 专案小组 {squad_id} 不存在")
        return 1

    s = data['squads'][squad_id]
    if s['status'] != 'active':
        print(f"❌ 专案小组 {squad_id} 已完成，无法添加产出")
        return 1

    if dept not in s['all_depts']:
        print(f"⚠️ {dept} 不是本小组成员（可能为外部协作）")

    s['outputs'][dept] = output
    s['updated_at'] = datetime.now(timezone.utc).isoformat()
    save_squads(data)

    print(f"✅ {dept} 的产出已记录到专案小组 {squad_id}")
    return 0


def cmd_dissolve(squad_id, summary):
    """解散专案小组，提交汇总报告"""
    data = load_squads()
    if squad_id not in data['squads']:
        print(f"❌ 专案小组 {squad_id} 不存在")
        return 1

    s = data['squads'][squad_id]
    if s['status'] != 'active':
        print(f"❌ 专案小组 {squad_id} 状态为 {s['status']}")
        return 1

    now = datetime.now(timezone.utc)
    s['status'] = 'completed'
    s['summary'] = summary
    s['completed_at'] = now.isoformat()
    s['updated_at'] = now.isoformat()
    save_squads(data)

    # 记录到 kanban
    board = load_board()
    if s['task_id'] in board['tasks']:
        board['flow'].append({
            "task_id": s['task_id'],
            "from": f"专案小组-{squad_id}",
            "to": "尚书省",
            "remark": f"🏁 专案小组解散 [{squad_id}]: {summary[:60]}",
            "at": now.isoformat(),
        })
        board['tasks'][s['task_id']].setdefault('audit_log', []).append({
            "at": now.isoformat(),
            "action": f"squad_dissolved: {squad_id}",
            "by": f"专案小组-{squad_id}",
            "desc": f"产出={len(s.get('outputs',{}))}个部门 汇总={summary[:120]}",
        })
        save_board(board)

    created = datetime.fromisoformat(s['created_at'])
    elapsed = (now - created).total_seconds()
    elapsed_str = f"{int(elapsed//3600)}h{int(elapsed%3600//60)}分" if elapsed >= 3600 else f"{int(elapsed//60)}分"

    print(f"🏁 专案小组 {squad_id} 已解散")
    print(f"   汇总报告: {summary[:200]}")
    print(f"   产出部门: {len(s.get('outputs', {}))}/{len(s['all_depts'])}")
    print(f"   总耗时: {elapsed_str}")
    print(f"\n   → 尚书省可直接引用此报告回传中书省")

    return 0


def cmd_report(squad_id):
    """生成专案小组汇总报告（不解散）"""
    data = load_squads()
    if squad_id not in data['squads']:
        print(f"❌ 专案小组 {squad_id} 不存在")
        return 1

    s = data['squads'][squad_id]

    print(f"📋 专案小组报告: {squad_id} — {s['name']}")
    print("=" * 60)
    print(f"任务: {s['task_id']}")
    print(f"组长: {s['leader']}")
    print(f"组员: {', '.join(s['members'])}")
    print(f"目标: {s['goal']}")
    print()

    if s.get('workflow'):
        print("执行流程:")
        for phase in s['workflow']:
            mode = "并行" if phase['mode'] == 'parallel' else "串行"
            print(f"  阶段{phase['phase']} [{mode}]:")
            for task in phase['tasks']:
                done = "✅" if task['dept'] in s.get('outputs', {}) else "⬜"
                print(f"    {done} {task['dept']}: {task['task']}")

    if s.get('outputs'):
        print(f"\n部门产出 ({len(s['outputs'])}):")
        for dept, output in s['outputs'].items():
            print(f"  [{dept}] {output[:150]}")

    if s.get('summary'):
        print(f"\n汇总: {s['summary'][:300]}")

    return 0


def cmd_list(task_id=None):
    """列出专案小组"""
    data = load_squads()
    squads = list(data['squads'].values())

    if task_id:
        squads = [s for s in squads if s['task_id'] == task_id]

    if not squads:
        print("📋 暂无专案小组")
        return

    squads.sort(key=lambda s: s['created_at'], reverse=True)

    print(f"📋 专案小组 ({len(squads)}个)")
    print("-" * 70)
    for s in squads:
        icon = {'active': '🔄', 'completed': '✅', 'dissolved': '🏁'}
        outputs = len(s.get('outputs', {}))
        total_depts = len(s['all_depts'])
        print(f"  {icon.get(s['status'], '❓')} {s['squad_id']:6s} | {s['status']:10s} | "
              f"{s['name'][:20]:20s} | 组长:{s['leader']:4s} | "
              f"产出:{outputs}/{total_depts} | {s['task_id'][:15]}")


def cmd_stats():
    """专案小组统计"""
    data = load_squads()
    squads = list(data['squads'].values())

    if not squads:
        print("📊 暂无专案小组统计")
        return

    total = len(squads)
    active = sum(1 for s in squads if s['status'] == 'active')
    completed = sum(1 for s in squads if s['status'] in ('completed', 'dissolved'))

    by_leader = {}
    for s in squads:
        ldr = s['leader']
        by_leader[ldr] = by_leader.get(ldr, 0) + 1

    print("📊 专案小组统计")
    print(f"   总计: {total} | 活跃: {active} | 已完成: {completed}")

    print(f"\n   组长分布:")
    for dept, count in sorted(by_leader.items(), key=lambda x: -x[1]):
        print(f"     {dept}: {count}次")

    # 平均产出完成率
    if completed > 0:
        rates = []
        for s in squads:
            if s['status'] in ('completed', 'dissolved'):
                total_depts = len(s['all_depts'])
                if total_depts > 0:
                    rates.append(len(s.get('outputs', {})) / total_depts * 100)
        if rates:
            avg_rate = sum(rates) / len(rates)
            print(f"\n   平均产出完成率: {avg_rate:.1f}%")

    # 活跃小组
    if active > 0:
        print(f"\n   活跃小组:")
        for s in squads:
            if s['status'] == 'active':
                created = datetime.fromisoformat(s['created_at'])
                elapsed = (datetime.now(timezone.utc) - created).total_seconds()
                elapsed_str = f"{int(elapsed//3600)}h{int(elapsed%3600//60)}分"
                print(f"     {s['squad_id']} | {s['name'][:20]} | 组长:{s['leader']} | 已运行{elapsed_str}")


def main():
    import argparse
    parser = argparse.ArgumentParser(description='Nested Agent 专案小组引擎')
    sub = parser.add_subparsers(dest='command')

    # create
    p_cr = sub.add_parser('create', help='创建专案小组')
    p_cr.add_argument('task_id')
    p_cr.add_argument('name')
    p_cr.add_argument('leader_dept')
    p_cr.add_argument('member_depts')
    p_cr.add_argument('goal')
    p_cr.add_argument('--complex', action='store_true')

    # status
    p_st = sub.add_parser('status', help='查看专案小组状态')
    p_st.add_argument('squad_id')

    # add-output
    p_ao = sub.add_parser('add-output', help='添加部门产出')
    p_ao.add_argument('squad_id')
    p_ao.add_argument('dept')
    p_ao.add_argument('output')

    # dissolve
    p_ds = sub.add_parser('dissolve', help='解散专案小组')
    p_ds.add_argument('squad_id')
    p_ds.add_argument('summary')

    # report
    p_rp = sub.add_parser('report', help='生成专案小组报告')
    p_rp.add_argument('squad_id')

    # list
    p_ls = sub.add_parser('list', help='列出专案小组')
    p_ls.add_argument('--task')

    # stats
    sub.add_parser('stats', help='专案小组统计')

    args = parser.parse_args()

    if not args.command:
        parser.print_help()
        return

    if args.command == 'create':
        sys.exit(cmd_create(args.task_id, args.name, args.leader_dept,
                            args.member_depts, args.goal, args.complex))
    elif args.command == 'status':
        cmd_status(args.squad_id)
    elif args.command == 'add-output':
        cmd_add_output(args.squad_id, args.dept, args.output)
    elif args.command == 'dissolve':
        sys.exit(cmd_dissolve(args.squad_id, args.summary))
    elif args.command == 'report':
        cmd_report(args.squad_id)
    elif args.command == 'list':
        cmd_list(args.task)
    elif args.command == 'stats':
        cmd_stats()


if __name__ == '__main__':
    main()
