#!/usr/bin/env python3
"""
三省六部 看板 CLI v3.1 — Hermes 版本
======================================

用法:
  python3 kanban.py create <id> "<title>" <state> <org> <official> [--level 甲|乙|丙]
  python3 kanban.py state <id> <state> "<说明>"
  python3 kanban.py flow <id> "<from>" "<to>" "<remark>"
  python3 kanban.py done <id> "<output>" "<summary>"
  python3 kanban.py progress <id> "<当前状态>" "<计划>"
  python3 kanban.py todo <id> <todo_id> "<title>" <status> [--detail "..."]
  python3 kanban.py list [--state <state>] [--level 甲|乙|丙] [--org <org>]
  python3 kanban.py get <id>
  python3 kanban.py search <keyword>
  python3 kanban.py archive <id>
  python3 kanban.py cleanup [--days <N>]
  python3 kanban.py stats
  python3 kanban.py check-timeout [--mark-frozen]
  python3 kanban.py checkpoint save <id>
  python3 kanban.py checkpoint load <id>
  python3 kanban.py trace <id> [--json]
  python3 kanban.py dashboard
"""

import json
import os
import sys
import pathlib
import hashlib
import argparse
from datetime import datetime, timedelta, timezone

KANBAN_FILE = os.environ.get(
    'KANBAN_FILE',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'kanban.json')
)

CHECKPOINT_DIR = os.environ.get(
    'CHECKPOINT_DIR',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'checkpoints')
)

CONFIG_FILE = os.environ.get(
    'SANSHENG_CONFIG',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'config.json')
)

STATE_ORDER = [
    "Created", "Drafting", "Reviewing", "Approved",
    "Rejected", "Assigning", "Executing", "HITL_Waiting",
    "Auditing", "Done", "Frozen", "Cancelled", "Archived", "Resuming"
]

def load_config():
    if os.path.exists(CONFIG_FILE):
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}

def load_board():
    if os.path.exists(KANBAN_FILE):
        with open(KANBAN_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"tasks": {}, "flow": [], "version": "2.1"}

def save_board(board):
    os.makedirs(os.path.dirname(KANBAN_FILE), exist_ok=True)
    with open(KANBAN_FILE, 'w', encoding='utf-8') as f:
        json.dump(board, f, ensure_ascii=False, indent=2)

def get_timestamp():
    return datetime.now().isoformat()

def parse_time(iso_str):
    try:
        return datetime.fromisoformat(iso_str)
    except:
        return None

# ──── Commands ────

def cmd_create(task_id, title, state, org, official, level=None):
    board = load_board()
    if task_id in board['tasks']:
        print(f"❌ 任务 {task_id} 已存在")
        return
    config = load_config()
    if level is None:
        level = config.get('default_level', '丙')
    board['tasks'][task_id] = {
        "id": task_id,
        "title": title,
        "state": state,
        "org": org,
        "official": official,
        "level": level,
        "created_at": get_timestamp(),
        "updated_at": get_timestamp(),
        "progress": "",
        "plans": "",
        "output": "",
        "summary": "",
        "todos": {},
        "audit_log": []
    }
    save_board(board)
    print(f"✅ 任务已创建：{task_id} - {title} (等级:{level})")

def cmd_state(task_id, state, desc):
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    old_state = t.get('state', '?')
    t['state'] = state
    t['updated_at'] = get_timestamp()
    t.setdefault('audit_log', []).append({
        "at": get_timestamp(),
        "action": f"state_change: {old_state} → {state}",
        "by": os.environ.get('HERMES_AGENT', 'unknown'),
        "desc": desc
    })
    save_board(board)
    print(f"✅ 状态已更新：{task_id} | {old_state} → {state} | {desc}")

def cmd_flow(task_id, from_node, to_node, remark):
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    old_state = t.get('state', '?')
    t['state'] = to_node
    t['updated_at'] = get_timestamp()
    entry = {
        "task_id": task_id,
        "from": from_node,
        "to": to_node,
        "remark": remark,
        "at": get_timestamp()
    }
    board['flow'].append(entry)
    t.setdefault('audit_log', []).append({
        "at": get_timestamp(),
        "action": f"flow: {from_node} → {to_node}",
        "by": os.environ.get('HERMES_AGENT', 'unknown'),
        "desc": remark
    })
    save_board(board)
    print(f"✅ 流转记录：{task_id} | {from_node} → {to_node} | {remark}")

def cmd_done(task_id, output, summary):
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    old_state = t.get('state', '?')
    t['state'] = 'Done'
    t['output'] = output
    t['summary'] = summary
    t['updated_at'] = get_timestamp()
    t['done_at'] = get_timestamp()
    t.setdefault('audit_log', []).append({
        "at": get_timestamp(),
        "action": f"state_change: {old_state} → Done",
        "by": os.environ.get('HERMES_AGENT', 'unknown'),
        "desc": "任务完成"
    })
    # 计算耗时
    created = parse_time(t.get('created_at', ''))
    if created:
        elapsed = abs((datetime.now().replace(tzinfo=None) - created.replace(tzinfo=None)))
        t['elapsed_seconds'] = int(elapsed.total_seconds())
    save_board(board)
    print(f"✅ 任务已完成：{task_id} | {summary}")

def cmd_progress(task_id, current, plans):
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    t['progress'] = current
    t['plans'] = plans
    t['updated_at'] = get_timestamp()
    save_board(board)
    print(f"✅ 进展已更新：{task_id} | {current}")

def cmd_todo(task_id, todo_id, title, status, detail=None):
    """管理任务内的子事项。status: pending | in_progress | completed | cancelled"""
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    if 'todos' not in t:
        t['todos'] = {}
    t['todos'][todo_id] = {
        "title": title,
        "status": status,
        "detail": detail or "",
        "updated_at": get_timestamp()
    }
    t['updated_at'] = get_timestamp()
    save_board(board)
    print(f"✅ 子事项已更新：{task_id} #{todo_id} → {status} | {title}")

def cmd_list(state_filter=None, level_filter=None, org_filter=None):
    board = load_board()
    if not board['tasks']:
        print("📋 看板暂无任务")
        return

    # 按 updated_at 降序排列
    sorted_tasks = sorted(
        board['tasks'].values(),
        key=lambda t: t.get('updated_at', ''),
        reverse=True
    )

    total = len(sorted_tasks)
    filtered = 0

    print(f"📋 三省六部 · 看板 ({total} 任务)")
    print("-" * 70)

    for t in sorted_tasks:
        tid = t['id']
        st = t.get('state', '?')
        lv = t.get('level', '?')
        org = t.get('org', '?')
        title = t.get('title', '?')

        if state_filter and st != state_filter:
            continue
        if level_filter and lv != level_filter:
            continue
        if org_filter and org != org_filter:
            continue

        filtered += 1
        has_todos = len(t.get('todos', {}))
        elapsed = ""
        created = parse_time(t.get('created_at', ''))
        if created:
            mins = int((datetime.now() - created).total_seconds() / 60)
            if mins < 60:
                elapsed = f" [{mins}分]"
            else:
                elapsed = f" [{mins//60}h{mins%60}分]"

        progress_tag = ""
        if t.get('progress'):
            progress_tag = f" \"{t['progress'][:30]}\""

        print(f"  [{lv}] {tid:25s} | {st:12s} | {title[:30]:30s}{elapsed}{progress_tag}")
        if has_todos:
            done = sum(1 for x in t['todos'].values() if x.get('status') == 'completed')
            print(f"  {'':27s} 子事项: {done}/{has_todos}")

    print("-" * 70)
    print(f"  显示 {filtered}/{total} 条")

def cmd_get(task_id):
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    print(f"📋 {t['id']}  [{t.get('level','?')}]")
    print(f"   标题: {t['title']}")
    print(f"   状态: {t['state']}")
    print(f"   部门: {t['org']} / {t['official']}")
    print(f"   等级: {t.get('level', '未指定')}")
    print(f"   进展: {t.get('progress', '-')}")
    print(f"   计划: {t.get('plans', '-')}")
    if t.get('summary'):
        print(f"   摘要: {t['summary']}")
    if t.get('output'):
        print(f"   产出: {t['output'][:200]}")
    created = parse_time(t.get('created_at', ''))
    done_at = parse_time(t.get('done_at', '')) if t.get('done_at') else None
    if created:
        elapsed = abs((datetime.now().replace(tzinfo=None) - created.replace(tzinfo=None)))
        print(f"   耗时: {int(elapsed.total_seconds()//3600)}h{int(elapsed.total_seconds()%3600//60)}分")
    if done_at and created:
        work_time = abs((done_at.replace(tzinfo=None) - created.replace(tzinfo=None)))
        print(f"   实际工时: {int(work_time.total_seconds()//3600)}h{int(work_time.total_seconds()%3600//60)}分")
    if t.get('todos'):
        print(f"   子事项 ({len(t['todos'])}):")
        for tid, td in t['todos'].items():
            icon = {"pending": "⬜", "in_progress": "🔄", "completed": "✅", "cancelled": "❌"}
            print(f"     {icon.get(td['status'],'⬜')} {tid}: {td['title']} [{td['status']}]")
    if t.get('audit_log'):
        print(f"   审计日志 ({len(t['audit_log'])}条):")
        for log in t['audit_log'][-5:]:  # 只显示最近5条
            print(f"     {log.get('at','?')[:19]} | {log.get('action','')}")

def cmd_search(keyword):
    """搜索任务标题和内容"""
    board = load_board()
    results = []
    for tid, t in board['tasks'].items():
        searchable = f"{t.get('title','')} {t.get('summary','')} {t.get('output','')} {t.get('progress','')}"
        if keyword.lower() in searchable.lower():
            results.append(t)
        # 也搜索子事项
        for td_id, td in t.get('todos', {}).items():
            if keyword.lower() in td.get('title','').lower():
                results.append(t)
                break
    if not results:
        print(f"🔍 未找到包含「{keyword}」的任务")
        return
    print(f"🔍 搜索「{keyword}」— 找到 {len(results)} 条:")
    for t in results:
        st = t.get('state', '?')
        lv = t.get('level', '?')
        print(f"  [{lv}] {t['id']:25s} | {st:12s} | {t.get('title','?')}")

def cmd_archive(task_id):
    """归档已完成/已取消的任务"""
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    if t['state'] not in ('Done', 'Cancelled', 'Frozen'):
        print(f"❌ 只能归档已完成/Done/Cancelled/Frozen状态的任务，当前状态: {t['state']}")
        return
    t['state'] = 'Archived'
    t['archived_at'] = get_timestamp()
    t['updated_at'] = get_timestamp()
    save_board(board)
    print(f"✅ 任务已归档：{task_id} | {t['title']}")

def cmd_cleanup(days=30):
    """清理指定天数前已完成的任务（归档到历史文件）"""
    board = load_board()
    cutoff = datetime.now() - timedelta(days=days)
    archive_file = KANBAN_FILE.replace('.json', f'_archive_{datetime.now().strftime("%Y%m%d")}.json')
    archived = []

    to_remove = []
    for tid, t in list(board['tasks'].items()):
        done_at = parse_time(t.get('done_at', '')) or parse_time(t.get('updated_at', ''))
        if done_at and done_at < cutoff and t.get('state') in ('Done', 'Cancelled', 'Archived'):
            archived.append(t)
            to_remove.append(tid)

    if not to_remove:
        print(f"📋 没有 {days} 天前已完成的任务需要清理")
        return

    # 读取旧归档
    existing_archive = []
    if os.path.exists(archive_file):
        with open(archive_file, 'r', encoding='utf-8') as f:
            existing_archive = json.load(f)

    existing_archive.extend(archived)

    old_flow = [e for e in board['flow'] if e['task_id'] in to_remove]
    existing_archive_flows = []
    if os.path.exists(archive_file.replace('.json', '_flow.json')):
        with open(archive_file.replace('.json', '_flow.json'), 'r', encoding='utf-8') as f:
            existing_archive_flows = json.load(f)
    existing_archive_flows.extend(old_flow)

    with open(archive_file, 'w', encoding='utf-8') as f:
        json.dump(existing_archive, f, ensure_ascii=False, indent=2)
    with open(archive_file.replace('.json', '_flow.json'), 'w', encoding='utf-8') as f:
        json.dump(existing_archive_flows, f, ensure_ascii=False, indent=2)

    for tid in to_remove:
        del board['tasks'][tid]
    board['flow'] = [e for e in board['flow'] if e['task_id'] not in to_remove]

    save_board(board)
    print(f"✅ 已归档 {len(to_remove)} 个任务到 {archive_file}")

def cmd_stats():
    """任务统计"""
    board = load_board()
    if not board['tasks']:
        print("📋 看板暂无任务")
        return
    tasks = board['tasks'].values()
    total = len(tasks)

    state_count = {}
    level_count = {}
    org_count = {}
    total_elapsed = 0
    done_count = 0

    for t in tasks:
        st = t.get('state', '?')
        lv = t.get('level', '?')
        org = t.get('org', '?')
        state_count[st] = state_count.get(st, 0) + 1
        level_count[lv] = level_count.get(lv, 0) + 1
        org_count[org] = org_count.get(org, 0) + 1
        if st == 'Done' and t.get('elapsed_seconds'):
            total_elapsed += t['elapsed_seconds']
            done_count += 1

    print("📊 三省六部 · 看板统计")
    print(f"   总任务数: {total}")
    print(f"\n   状态分布:")
    for s in STATE_ORDER:
        if s in state_count:
            print(f"     {s:12s}: {state_count[s]}")
    print(f"\n   等级分布:")
    for lv in ['甲', '乙', '丙']:
        c = level_count.get(lv, 0)
        if c > 0:
            print(f"     [{lv}]级: {c}")
    print(f"\n   部门分布:")
    for org, c in sorted(org_count.items(), key=lambda x: -x[1]):
        print(f"     {org:12s}: {c}")
    if done_count > 0:
        avg = total_elapsed / done_count
        print(f"\n   平均工时: {int(avg//3600)}h{int(avg%3600//60)}分 ({done_count}个已完结任务)")
    # 超时任务
    config = load_config()
    timeout_config = config.get('timeout', {})
    now = datetime.now()
    stale = []
    for t in tasks:
        st = t.get('state', '')
        if st in ('Done', 'Archived', 'Cancelled'):
            continue
        updated = parse_time(t.get('updated_at', ''))
        if updated:
            stale_mins = (now - updated).total_seconds() / 60
            threshold = timeout_config.get(st, 3600) / 60
            if stale_mins > threshold:
                stale.append((t['id'], st, int(stale_mins)))
    if stale:
        print(f"\n   ⚠️ 超时任务 ({len(stale)}):")
        for tid, st, mins in stale:
            print(f"     {tid} [{st}] 已 {mins} 分钟无更新")

def cmd_check_timeout(mark_frozen=False):
    """检测超时任务，可选标记为Frozen"""
    board = load_board()
    config = load_config()
    timeout_config = config.get('timeout', {})
    now = datetime.now()
    total_sla = config.get('timeout', {}).get('total_sla', 14400)

    found = []
    for tid, t in board['tasks'].items():
        st = t.get('state', '')
        if st in ('Done', 'Archived', 'Cancelled', 'Frozen'):
            continue
        created = parse_time(t.get('created_at', ''))
        updated = parse_time(t.get('updated_at', ''))

        # 总SLA检查
        if created:
            total_elapsed = (now - created).total_seconds()
            if total_elapsed > total_sla:
                found.append((tid, st, '总SLA超时', int(total_elapsed)))
                if mark_frozen:
                    t['state'] = 'Frozen'
                    t['updated_at'] = get_timestamp()
                    t.setdefault('audit_log', []).append({
                        "at": get_timestamp(),
                        "action": "auto_frozen: 总SLA超时",
                        "by": "system",
                        "desc": f"总耗时 {int(total_elapsed)}s 超过SLA {total_sla}s"
                    })
                continue

        # 状态级超时
        if updated:
            stale = (now - updated).total_seconds()
            threshold = timeout_config.get(st, 3600)
            if stale > threshold:
                found.append((tid, st, f'{st}超时', int(stale)))
                if mark_frozen:
                    t['state'] = 'Frozen'
                    t['updated_at'] = get_timestamp()
                    t.setdefault('audit_log', []).append({
                        "at": get_timestamp(),
                        "action": "auto_frozen: 状态超时",
                        "by": "system",
                        "desc": f"{st}状态已持续 {int(stale)}s，超过阈值 {threshold}s"
                    })

    if mark_frozen:
        save_board(board)

    if not found:
        print("✅ 无超时任务")
        return

    for tid, st, reason, elapsed in found:
        print(f"  ⚠️ {tid:30s} | {st:12s} | {reason:12s} | {elapsed}s")

# ──── Checkpoint 持久化 ────

def cmd_checkpoint_save(task_id):
    """保存任务检查点，支持中断恢复"""
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return
    t = board['tasks'][task_id]
    os.makedirs(CHECKPOINT_DIR, exist_ok=True)

    # 生成 checkpoint
    ckpt = {
        "checkpoint_id": f"ckpt-{hashlib.sha256(task_id.encode()).hexdigest()[:8]}-{int(datetime.now().timestamp())}",
        "task_id": task_id,
        "state": t.get('state', '?'),
        "sub_state": t.get('progress', ''),
        "completed_steps": [],
        "pending_steps": [],
        "context_snapshot": {
            "plan": t.get('plans', ''),
            "output": t.get('output', ''),
            "summary": t.get('summary', ''),
            "todos": t.get('todos', {}),
        },
        "saved_at": datetime.now(timezone.utc).isoformat(),
        "level": t.get('level', '丙'),
    }

    # 分析 completed_steps 来自 flow 记录
    for f in board.get('flow', []):
        if f['task_id'] == task_id:
            ckpt['completed_steps'].append({
                "from": f['from'], "to": f['to'],
                "remark": f.get('remark', ''), "at": f.get('at', ''),
            })

    # 保存
    ckpt_file = os.path.join(CHECKPOINT_DIR, f'{task_id}.json')
    with open(ckpt_file, 'w', encoding='utf-8') as f:
        json.dump(ckpt, f, ensure_ascii=False, indent=2)

    t['last_checkpoint'] = ckpt['checkpoint_id']
    t['updated_at'] = get_timestamp()
    t.setdefault('audit_log', []).append({
        "at": get_timestamp(),
        "action": f"checkpoint_saved: {ckpt['checkpoint_id']}",
        "by": os.environ.get('HERMES_AGENT', 'unknown'),
        "desc": f"状态={ckpt['state']}, 已完成={len(ckpt['completed_steps'])}步"
    })
    save_board(board)
    print(f"✅ Checkpoint 已保存: {ckpt['checkpoint_id']} | 状态={ckpt['state']} | 已完成={len(ckpt['completed_steps'])}步")

def cmd_checkpoint_load(task_id):
    """加载任务检查点"""
    ckpt_file = os.path.join(CHECKPOINT_DIR, f'{task_id}.json')
    if not os.path.exists(ckpt_file):
        print(f"❌ 任务 {task_id} 无检查点")
        return
    with open(ckpt_file, 'r', encoding='utf-8') as f:
        ckpt = json.load(f)
    print(f"📋 Checkpoint: {ckpt['checkpoint_id']}")
    print(f"   任务: {ckpt['task_id']} [{ckpt.get('level', '?')}]")
    print(f"   状态: {ckpt['state']}")
    print(f"   保存时间: {ckpt['saved_at']}")
    print(f"   已完成步骤 ({len(ckpt.get('completed_steps', []))}):")
    for step in ckpt.get('completed_steps', []):
        print(f"     {step.get('at','')[:19]} | {step['from']} → {step['to']} | {step.get('remark','')}")
    print(f"   子状态: {ckpt.get('sub_state', '-')}")
    print(f"\n   恢复命令: kanban.py state {task_id} Resuming '从checkpoint恢复'")

# ──── 全链路 Tracing ────

def cmd_trace(task_id, json_output=False):
    """显示任务在三省六部中的完整流转轨迹"""
    board = load_board()
    if task_id not in board['tasks']:
        print(f"❌ 任务 {task_id} 不存在")
        return

    t = board['tasks'][task_id]
    flows = [f for f in board.get('flow', []) if f['task_id'] == task_id]
    audit_logs = t.get('audit_log', [])

    # 构建 trace 数据
    trace_data = {
        "task_id": task_id,
        "title": t.get('title', ''),
        "level": t.get('level', '丙'),
        "created_at": t.get('created_at', ''),
        "current_state": t.get('state', '?'),
        "updated_at": t.get('updated_at', ''),
        "steps": flows,
        "audit_log": audit_logs[-20:],  # 最近20条
        "todos": t.get('todos', {}),
        "output": t.get('output', '')[:500],
        "summary": t.get('summary', ''),
        "elapsed_seconds": t.get('elapsed_seconds'),
    }

    # 统计
    handoff_count = sum(1 for f in flows if 'handoff' in (f.get('remark', '') or '').lower())
    guardrail_blocks = sum(1 for log in audit_logs if 'guardrail' in (log.get('action', '') or '').lower())
    squad_count = sum(1 for f in flows if '专案小组' in (f.get('remark', '') or ''))

    # 加载 handoff 数据
    handoff_file = HANDOFF_FILE if 'HANDOFF_FILE' in dir() else os.environ.get(
        'HANDOFF_FILE',
        str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'handoffs.json')
    )
    handoff_details = {}
    if os.path.exists(handoff_file):
        with open(handoff_file, 'r') as hf:
            hf_data = json.load(hf)
            for hid, h in hf_data.get('handoffs', {}).items():
                if h.get('task_id') == task_id:
                    handoff_details[hid] = h

    # 加载 squad 数据
    squad_file = os.environ.get(
        'SQUADS_FILE',
        str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'squads.json')
    )
    squad_details = {}
    if os.path.exists(squad_file):
        with open(squad_file, 'r') as sf:
            sf_data = json.load(sf)
            for sid, s in sf_data.get('squads', {}).items():
                if s.get('task_id') == task_id:
                    squad_details[sid] = s

    # 补充 trace_data
    trace_data['handoffs'] = {hid: {'status': h['status'], 'from': h['from'], 'to': h['to'], 'goal': h['goal']}
                              for hid, h in handoff_details.items()}
    trace_data['squads'] = {sid: {'name': s['name'], 'leader': s['leader'], 'status': s['status']}
                            for sid, s in squad_details.items()}

    if json_output:
        print(json.dumps(trace_data, ensure_ascii=False, indent=2))
        return

    # 格式化输出
    print(f"🔍 全链路追踪: {task_id} [{t.get('level', '?')}] {t.get('title', '')}")
    print("═" * 75)

    created = parse_time(t.get('created_at', ''))
    done_at = parse_time(t.get('done_at', '')) if t.get('done_at') else None

    for i, f in enumerate(flows):
        step_time = parse_time(f.get('at', ''))
        elapsed = ""
        if i == 0 and created:
            if step_time and created:
                delta = abs((step_time.replace(tzinfo=None) - created.replace(tzinfo=None)).total_seconds())
                elapsed = f" (+{int(delta)}s)"
        elif i > 0:
            prev_time = parse_time(flows[i-1].get('at', ''))
            if step_time and prev_time:
                delta = abs((step_time.replace(tzinfo=None) - prev_time.replace(tzinfo=None)).total_seconds())
                elapsed = f" (+{int(delta)}s)"

        remark = f.get('remark', '')
        # 标记 handoff 步骤
        is_handoff = 'handoff' in remark.lower()
        is_squad = '专案小组' in remark
        is_guardrail = 'guardrail' in remark.lower()

        prefix = "  "
        if is_handoff:
            prefix = " 🔀"
        elif is_squad:
            prefix = " 🏗️"
        elif is_guardrail:
            prefix = " 🛡️"

        icon = "├─" if i < len(flows) - 1 else "└─"
        print(f"{prefix}{icon} {f.get('at','')[:19]} | {f['from']:8s} → {f['to']:8s} | {remark}{elapsed}")

    # Handoff 详情
    if handoff_details:
        print(f"\n🔀 横向 Handoff 详情 ({len(handoff_details)}次):")
        for hid, h in handoff_details.items():
            status_icon = {'pending': '⏳', 'accepted': '🔄', 'completed': '✅', 'rejected': '❌'}
            icon = status_icon.get(h.get('status', ''), '❓')
            print(f"  {icon} {hid} | {h.get('from','?')} → {h.get('to','?')} | {h.get('status','?')}")
            print(f"     目标: {h.get('goal','')[:80]}")
            if h.get('result'):
                print(f"     结果: {h['result'][:80]}")

    # Squad 详情
    if squad_details:
        print(f"\n🏗️ 专案小组 ({len(squad_details)}个):")
        for sid, s in squad_details.items():
            status_icon = {'active': '🔄', 'completed': '✅', 'dissolved': '🏁'}
            icon = status_icon.get(s.get('status', ''), '❓')
            print(f"  {icon} {sid} | {s.get('name','?')} | 组长:{s.get('leader','?')} | {s.get('status','?')}")
            if s.get('summary'):
                print(f"     汇总: {s['summary'][:80]}")

    # 汇总行
    total_str = ""
    if created:
        end_time = done_at or datetime.now()
        total_s = int(abs((end_time.replace(tzinfo=None) - created.replace(tzinfo=None)).total_seconds()))
        if total_s < 60:
            total_str = f"总耗时: {total_s}s"
        elif total_s < 3600:
            total_str = f"总耗时: {total_s//60}分{total_s%60}s"
        else:
            total_str = f"总耗时: {total_s//3600}h{total_s%3600//60}分"

    extra = []
    if handoff_count:
        completed_h = sum(1 for h in handoff_details.values() if h.get('status') == 'completed')
        extra.append(f"🔀 Handoff: {completed_h}/{handoff_count}")
    if squad_count:
        extra.append(f"🏗️ 专案小组: {squad_count}")
    if guardrail_blocks:
        extra.append(f"🛡️ Guardrail: {guardrail_blocks}次拦截")
    todos_total = len(t.get('todos', {}))
    todos_done = sum(1 for x in t.get('todos', {}).values() if x.get('status') == 'completed')

    print("─" * 75)
    print(f"  {total_str} | 流转步骤: {len(flows)} | 子事项: {todos_done}/{todos_total} | {' | '.join(extra) if extra else ''}")
    if t.get('summary'):
        print(f"  摘要: {t['summary'][:120]}")

def cmd_dashboard():
    """概览面板 — 活跃任务 / 超时 / 统计"""
    board = load_board()
    config = load_config()
    tasks = board['tasks'].values()
    if not tasks:
        print("📋 看板暂无任务")
        return

    now = datetime.now()
    timeout_config = config.get('timeout', {})

    # 分类统计
    active = []     # 执行中的（非终态）
    done_list = []  # 已完成
    frozen_list = []  # 冻结/超时
    hitl_list = []  # 等待审批

    for t in tasks:
        st = t.get('state', '')
        if st in ('Done', 'Archived'):
            done_list.append(t)
        elif st == 'HITL_Waiting':
            hitl_list.append(t)
        elif st in ('Frozen', 'Cancelled'):
            frozen_list.append(t)
        else:
            active.append(t)

    print("┌─────────────────────────────────────────────────────────────┐")
    print("│  三省六部 v3.1 · 看板总览                                   │")
    print("├─────────────────────────────────────────────────────────────┤")
    print(f"│  总任务: {len(tasks)}  |  活跃: {len(active)}  |  完成: {len(done_list)}  |  冻结: {len(frozen_list)}  |  待审批: {len(hitl_list)}  │")
    print("└─────────────────────────────────────────────────────────────┘")

    # v3.1: Handoff 活跃数
    handoff_file = os.environ.get(
        'HANDOFF_FILE',
        str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'handoffs.json')
    )
    active_handoffs = 0
    pending_handoffs = 0
    if os.path.exists(handoff_file):
        with open(handoff_file, 'r') as hf:
            hf_data = json.load(hf)
            active_handoffs = sum(1 for h in hf_data.get('handoffs', {}).values() if h.get('status') == 'accepted')
            pending_handoffs = sum(1 for h in hf_data.get('handoffs', {}).values() if h.get('status') == 'pending')

    # v3.1: Squad 活跃数
    squad_file = os.environ.get(
        'SQUADS_FILE',
        str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'squads.json')
    )
    active_squads = 0
    if os.path.exists(squad_file):
        with open(squad_file, 'r') as sf:
            sf_data = json.load(sf)
            active_squads = sum(1 for s in sf_data.get('squads', {}).values() if s.get('status') == 'active')

    if active_handoffs or pending_handoffs or active_squads:
        extra_bits = []
        if active_handoffs:
            extra_bits.append(f"🔀 Handoff活跃: {active_handoffs}")
        if pending_handoffs:
            extra_bits.append(f"⏳ Handoff待处理: {pending_handoffs}")
        if active_squads:
            extra_bits.append(f"🏗️ 专案小组活跃: {active_squads}")
        print("  " + " | ".join(extra_bits))

    # 待审批
    if hitl_list:
        print(f"\n🛑 Human-in-the-Loop 待审批 ({len(hitl_list)}):")
        for t in hitl_list:
            created = parse_time(t.get('created_at', ''))
            wait_mins = int((now - created).total_seconds() / 60) if created else 0
            print(f"  ⏳ {t['id']:25s} | [{t.get('level','?')}] {t.get('title','')[:40]} | 等待 {wait_mins}分")

    # 活跃任务
    if active:
        print(f"\n🔄 活跃任务 ({len(active)}):")
        for t in sorted(active, key=lambda x: x.get('updated_at', ''), reverse=True):
            st = t.get('state', '?')
            updated = parse_time(t.get('updated_at', ''))
            stale = int((now - updated).total_seconds() / 60) if updated else 0
            stale_tag = f" ⚠️{stale}分无更新" if stale > 30 else ""
            print(f"  [{st:12s}] {t['id']:25s} | [{t.get('level','?')}] {t.get('title','')[:40]}{stale_tag}")

    # 最近完成
    if done_list:
        recent_done = sorted(done_list, key=lambda x: x.get('done_at', ''), reverse=True)[:5]
        print(f"\n✅ 最近完成 ({len(recent_done)}/{len(done_list)}):")
        for t in recent_done:
            et = t.get('elapsed_seconds', 0)
            et_str = f"{et//3600}h{et%3600//60}分" if et else "?"
            print(f"  {t['id']:25s} | [{t.get('level','?')}] {t.get('title','')[:40]} | 工时 {et_str}")

# ──── Main ────

def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return

    cmd = sys.argv[1]

    if cmd == 'create':
        if len(sys.argv) < 6:
            print("用法: kanban.py create <id> \"<title>\" <state> <org> <official> [--level 甲|乙|丙]")
            return
        level = None
        if '--level' in sys.argv:
            idx = sys.argv.index('--level')
            if idx + 1 < len(sys.argv):
                level = sys.argv[idx + 1]
        cmd_create(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], sys.argv[6], level)

    elif cmd == 'state' and len(sys.argv) >= 5:
        cmd_state(sys.argv[2], sys.argv[3], sys.argv[4])

    elif cmd == 'flow' and len(sys.argv) >= 6:
        cmd_flow(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5])

    elif cmd == 'done' and len(sys.argv) >= 4:
        cmd_done(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else '')

    elif cmd == 'progress' and len(sys.argv) >= 4:
        cmd_progress(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else '')

    elif cmd == 'todo':
        if len(sys.argv) < 6:
            print("用法: kanban.py todo <id> <todo_id> \"<title>\" <status> [--detail \"...\"]")
            print("  status: pending | in_progress | completed | cancelled")
            return
        detail = None
        if '--detail' in sys.argv:
            idx = sys.argv.index('--detail')
            if idx + 1 < len(sys.argv):
                detail = sys.argv[idx + 1]
        cmd_todo(sys.argv[2], sys.argv[3], sys.argv[4], sys.argv[5], detail)

    elif cmd == 'list':
        state_filter = None
        level_filter = None
        org_filter = None
        if '--state' in sys.argv:
            idx = sys.argv.index('--state')
            if idx + 1 < len(sys.argv):
                state_filter = sys.argv[idx + 1]
        if '--level' in sys.argv:
            idx = sys.argv.index('--level')
            if idx + 1 < len(sys.argv):
                level_filter = sys.argv[idx + 1]
        if '--org' in sys.argv:
            idx = sys.argv.index('--org')
            if idx + 1 < len(sys.argv):
                org_filter = sys.argv[idx + 1]
        cmd_list(state_filter, level_filter, org_filter)

    elif cmd == 'get' and len(sys.argv) >= 3:
        cmd_get(sys.argv[2])

    elif cmd == 'search' and len(sys.argv) >= 3:
        cmd_search(sys.argv[2])

    elif cmd == 'archive' and len(sys.argv) >= 3:
        cmd_archive(sys.argv[2])

    elif cmd == 'cleanup':
        days = 30
        if '--days' in sys.argv:
            idx = sys.argv.index('--days')
            if idx + 1 < len(sys.argv):
                days = int(sys.argv[idx + 1])
        cmd_cleanup(days)

    elif cmd == 'stats':
        cmd_stats()

    elif cmd == 'check-timeout':
        mark_frozen = '--mark-frozen' in sys.argv
        cmd_check_timeout(mark_frozen)

    elif cmd == 'checkpoint':
        if len(sys.argv) < 3:
            print("用法: kanban.py checkpoint save|load <id>")
            return
        sub = sys.argv[2]
        if sub == 'save' and len(sys.argv) >= 4:
            cmd_checkpoint_save(sys.argv[3])
        elif sub == 'load' and len(sys.argv) >= 4:
            cmd_checkpoint_load(sys.argv[3])
        else:
            print("用法: kanban.py checkpoint save|load <id>")

    elif cmd == 'trace' and len(sys.argv) >= 3:
        json_output = '--json' in sys.argv
        cmd_trace(sys.argv[2], json_output)

    elif cmd == 'dashboard':
        cmd_dashboard()

    else:
        print(__doc__)


if __name__ == '__main__':
    main()
