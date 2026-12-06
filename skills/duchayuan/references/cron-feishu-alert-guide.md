# 都察院 Cron 飞书告警指南 (v3.4)

## 概述

都察院实时监察 cron job (`8d2aeab31773`) 每 5 分钟扫描看板活跃任务。
发现 critical 级别告警时，通过飞书 Webhook 推送卡片消息通知用户。

## 推送方式（2026-10-09 更新）

⚠️ **自定义机器人 Webhook 路线已废弃。** 本文件原记录的
`<UUID>` 自 2026-08 起**永久返回 `19007 Bot Not Enabled`**
（飞书侧禁用，重加也不稳）。**不要再从 memory 或历史 session 里找 webhook 复活它。**

**当前唯一可用路径 = Bot API**：
1. 用 `FEISHU_APP_ID` / `FEISHU_APP_SECRET`（`~/.hermes/.env`）POST 到
   `https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal`
2. 拿 `tenant_access_token` 后 POST 到
   `https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id`
   群 ID：`oc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxx`（小新的工作群）

秒级可靠、无 webhook 失效风险。详见 `feishu-messaging` 技能。

## 发送告警消息

### 方式一：monitor 脚本内置推送（推荐，v3.4 新增）

```bash
# 脚本直接推飞书，无需 LLM 中转。critical 告警推红色卡片，warning 仅记日志。
# ⚠️ 旧 --feishu-webhook 参数指向已失效地址(19007), 已废弃。
# 现改为 Bot API 推送(脚本内 tenant_access_token):
python3 ~/.hermes/sansheng/scripts/duchayuan_monitor.py --feishu-bot-api

# 无告警时静默退出，stdout/stderr 均无输出
```

内置于 `duchayuan_monitor.py` 的 `send_feishu_alert()` 函数，使用 `urllib.request`（无外部依赖）。
仅推送 critical 级别告警（超时、冻结、签署缺失等），warning 级别仅记日志不推送。

### 方式二：curl 手动推送（备选）

```bash
curl -s -X POST '<WEBHOOK_URL>' \
  -H 'Content-Type: application/json' \
  -d '{
    "msg_type": "interactive",
    "card": {
      "header": {
        "title": {"tag": "plain_text", "content": "🚨 都察院实时监察 · Critical 告警"},
        "template": "red"
      },
      "elements": [...]
    }
  }'
```

## 告警分级与通知策略

| 级别 | 定义 | 通知策略 |
|------|------|---------|
| critical | 超时冻结、SLA 超限 | 即时飞书推送 |
| warning | 签署缺失、Checkpoint 过期、无冻结的超时 | 仅记录，不推送 |

## 常见失败及处理

### Bot Not Enabled (code 19007)
飞书 Bot 被管理员禁用。脚本将错误写入 stderr（`[feishu] 推送失败: code=19007`），不阻塞 cron 执行。

### Rate Limited (code 19008)
飞书 Webhook 频率限制。脚本合并多条 critical 告警为单条卡片消息，5 分钟内最多推送 1 次。

### 推送异常（网络超时等）
脚本捕获异常写入 stderr（`[feishu] 推送异常: ...`），不影响主流程。

## Cron 配置

当前配置（2026-06-24 更新）：

- **模式**: `no_agent=true`（纯脚本，零 LLM 费用）
- **脚本**: `duchayuan_monitor.py --feishu-webhook <URL>`
- **频率**: 每 5 分钟
- **投递**: `local`（stdout 非空时投递，有告警时可见）
- **费用**: ¥0/天

切回 LLM 模式（需要时）：
```bash
hermes cronjob action=update job_id=8d2aeab31773 no_agent=false prompt="<提示词>" \
  skills=["duchayuan"] deliver=local
```