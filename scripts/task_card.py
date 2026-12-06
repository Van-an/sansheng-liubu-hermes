#!/usr/bin/env python3
"""
三省六部 v3.0 — 标准化 Task Card 协议
======================================

基于 Google A2A Protocol 设计，所有部门间通信使用统一消息信封。
任务流转、检查点、Tracing 均基于此结构。

用法:
  from task_card import TaskCard, CardSigner
  card = TaskCard.new(task_id, from_org, to_org, goal, ...)
  card.sign(signer)
  card.to_json()
"""

import json
import hashlib
import pathlib
import os
from datetime import datetime, timezone
from typing import Optional, Literal

# ─── Constants ───

CARD_DIR = pathlib.Path.home() / '.hermes' / 'sansheng' / 'cards'
PRIORITY_LEVELS = ['甲', '乙', '丙']

# ─── TaskCard ───

class TaskCard:
    """标准化任务信封 — 六部之间通信的唯一格式"""

    __slots__ = (
        'card_id', 'task_id', 'from_org', 'to_org',
        'timestamp', 'priority', 'ttl',
        'goal', 'requirements', 'deliverables', 'constraints',
        'context', 'attachments', 'signatures',
        'handoff_count', 'sub_task_of',
    )

    def __init__(
        self,
        card_id: str,
        task_id: str,
        from_org: str,
        to_org: str,
        goal: str,
        priority: str = '丙',
        requirements: Optional[list] = None,
        deliverables: Optional[list] = None,
        constraints: Optional[dict] = None,
        context: str = '',
        attachments: Optional[list] = None,
        ttl: int = 14400,
        handoff_count: int = 0,
        sub_task_of: Optional[str] = None,
    ):
        self.card_id = card_id
        self.task_id = task_id
        self.from_org = from_org
        self.to_org = to_org
        self.timestamp = datetime.now(timezone.utc).isoformat()
        self.priority = priority
        self.ttl = ttl
        self.goal = goal
        self.requirements = requirements or []
        self.deliverables = deliverables or []
        self.constraints = constraints or {}
        self.context = context
        self.attachments = attachments or []
        self.signatures: dict[str, str] = {}
        self.handoff_count = handoff_count
        self.sub_task_of = sub_task_of

    @classmethod
    def new(
        cls,
        task_id: str,
        from_org: str,
        to_org: str,
        goal: str,
        priority: str = '丙',
        **kwargs,
    ) -> 'TaskCard':
        """创建新的 Task Card — card_id 自动生成（基于 task_id + timestamp hash）"""
        ts = datetime.now(timezone.utc).isoformat()
        raw = f"{task_id}|{from_org}|{to_org}|{ts}"
        card_id = f"TC-{hashlib.sha256(raw.encode()).hexdigest()[:12]}"
        return cls(card_id=card_id, task_id=task_id, from_org=from_org,
                   to_org=to_org, goal=goal, priority=priority, **kwargs)

    @classmethod
    def from_json(cls, data: dict) -> 'TaskCard':
        """从 JSON dict 反序列化"""
        card = cls(
            card_id=data['envelope']['card_id'],
            task_id=data['envelope']['task_id'],
            from_org=data['envelope']['from'],
            to_org=data['envelope']['to'],
            priority=data['envelope']['priority'],
            ttl=data['envelope'].get('ttl', 14400),
            goal=data['body']['goal'],
            requirements=data['body'].get('requirements', []),
            deliverables=data['body'].get('deliverables', []),
            constraints=data['body'].get('constraints', {}),
            context=data.get('context', ''),
            attachments=data.get('attachments', []),
            handoff_count=data.get('handoff_count', 0),
            sub_task_of=data.get('sub_task_of'),
        )
        card.timestamp = data['envelope'].get('timestamp', card.timestamp)
        card.signatures = data.get('signatures', {})
        return card

    def to_dict(self) -> dict:
        """转为可序列化 dict"""
        return {
            'envelope': {
                'card_id': self.card_id,
                'task_id': self.task_id,
                'from': self.from_org,
                'to': self.to_org,
                'timestamp': self.timestamp,
                'priority': self.priority,
                'ttl': self.ttl,
            },
            'body': {
                'goal': self.goal,
                'requirements': self.requirements,
                'deliverables': self.deliverables,
                'constraints': self.constraints,
            },
            'context': self.context,
            'attachments': self.attachments,
            'signatures': self.signatures,
            'handoff_count': self.handoff_count,
            'sub_task_of': self.sub_task_of,
        }

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)

    def sign(self, org: str, status: str = '已核准'):
        """部门签署（中书省/门下省核准标记）"""
        self.signatures[org] = status

    def add_attachment(self, name: str, content: str, content_type: str = 'text'):
        """附加产出物（计划、报告、代码等）"""
        self.attachments.append({
            'name': name,
            'content': content,
            'type': content_type,
            'hash': hashlib.sha256(content.encode()).hexdigest()[:16],
        })

    def is_expired(self) -> bool:
        """检查 TTL 是否过期"""
        try:
            ts = datetime.fromisoformat(self.timestamp)
            elapsed = (datetime.now(timezone.utc) - ts.replace(tzinfo=timezone.utc)).total_seconds()
            return elapsed > self.ttl
        except Exception:
            return False

    def summary(self) -> str:
        """单行摘要（用于 Tracing 显示）"""
        sigs = ', '.join(f'{k}✓' for k in self.signatures) or '未签署'
        return (f"[{self.priority}] {self.card_id[:16]} | "
                f"{self.from_org} → {self.to_org} | {self.goal[:40]} | {sigs}")

    def save(self):
        """持久化到磁盘（用于审计回溯）"""
        CARD_DIR.mkdir(parents=True, exist_ok=True)
        fpath = CARD_DIR / f'{self.card_id}.json'
        fpath.write_text(self.to_json(), encoding='utf-8')
        return str(fpath)

    @classmethod
    def load(cls, card_id: str) -> Optional['TaskCard']:
        """从磁盘加载"""
        fpath = CARD_DIR / f'{card_id}.json'
        if not fpath.exists():
            return None
        data = json.loads(fpath.read_text(encoding='utf-8'))
        return cls.from_json(data)


# ─── CardSigner (用于验证签署完整性) ───

class CardSigner:
    """验证 Task Card 的签署完整性 — 确保必要的部门已核准"""

    REQUIRED_SIGNERS = {
        '甲': ['中书省', '门下省'],
        '乙': ['中书省'],       # 乙级中书省自审代替门下
        '丙': [],               # 不要求签署
    }

    @classmethod
    def validate(cls, card: TaskCard) -> tuple[bool, str]:
        """返回 (是否通过, 原因)"""
        required = cls.REQUIRED_SIGNERS.get(card.priority, [])
        missing = [s for s in required if s not in card.signatures]
        if missing:
            return False, f"缺少签署: {', '.join(missing)}"
        invalid_sigs = [s for s in card.signatures if card.signatures[s] not in ('已核准', '准奏')]
        if invalid_sigs:
            return False, f"无效签署状态: {', '.join(invalid_sigs)}"
        return True, "签署完整"


# ─── CLI ───

if __name__ == '__main__':
    import sys
    if len(sys.argv) < 2:
        print("用法:")
        print("  task_card.py create <card_id> <from_org> <to_org> <goal> <priority>  — 创建 Task Card")
        print("  task_card.py show <card_id>      — 显示 Task Card")
        print("  task_card.py validate <card_id>  — 验证签署完整性")
        print("  task_card.py list               — 列出所有 card")
        sys.exit(0)

    cmd = sys.argv[1]
    if cmd == 'create' and len(sys.argv) >= 6:
        card_id = sys.argv[2]
        from_org = sys.argv[3]
        to_org = sys.argv[4]
        goal = sys.argv[5]
        priority = sys.argv[6] if len(sys.argv) >= 7 else '丙'
        card = TaskCard.new(
            task_id=card_id.replace('TC-', ''),
            from_org=from_org,
            to_org=to_org,
            goal=goal,
            priority=priority,
        )
        card.card_id = card_id  # 覆盖自动生成的 ID，使用传入的 card_id
        fpath = card.save()
        print(f"✅ Task Card 已创建: {card_id}")
        print(f"   信封: {from_org} → {to_org} | 优先级: {priority}")
        print(f"   目标: {goal}")
        print(f"   路径: {fpath}")
    elif cmd == 'list':
        if CARD_DIR.exists():
            cards = sorted(CARD_DIR.glob('*.json'), key=lambda p: p.stat().st_mtime, reverse=True)
            print(f"📋 Task Cards ({len(cards)}):")
            for p in cards[:20]:
                data = json.loads(p.read_text(encoding='utf-8'))
                env = data['envelope']
                sigs = ', '.join(data.get('signatures', {}).keys()) or '未签署'
                print(f"  [{env['priority']}] {env['card_id']} | {env['from']} → {env['to']} | {data['body']['goal'][:50]} | {sigs}")
        else:
            print("📋 暂无 Task Card")
    elif cmd == 'show' and len(sys.argv) >= 3:
        card = TaskCard.load(sys.argv[2])
        if card:
            print(card.to_json())
        else:
            print(f"❌ Card {sys.argv[2]} 不存在")
    elif cmd == 'validate' and len(sys.argv) >= 3:
        card = TaskCard.load(sys.argv[2])
        if card:
            ok, reason = CardSigner.validate(card)
            print(f"{'✅' if ok else '❌'} {reason}")
        else:
            print(f"❌ Card {sys.argv[2]} 不存在")
