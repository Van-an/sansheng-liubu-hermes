#!/usr/bin/env python3
"""
三省六部 v3.0 · Sandbox 沙箱执行引擎
====================================

三级隔离策略，确保危险操作在受控环境执行。

用法:
  python3 sandbox.py classify <command>              # 判定命令风险等级
  python3 sandbox.py run <command> [--level low|medium|high] [--timeout N] [--workdir PATH]
  python3 sandbox.py run-script <script_path> [--level ...]
  python3 sandbox.py stats                          # 沙箱执行统计

风险等级:
  🟢 low     - 无隔离，直接执行（文件读取、git status、ls 等）
  🟡 medium  - subprocess + timeout（pip install、npm build、测试运行）
  🔴 high    - Docker 容器 / 临时目录（rm -rf、数据库变更、生产部署）

危险命令模式（自动检测为 🔴 high）:
  - rm -rf, rm -r, del /s
  - DROP TABLE, DELETE FROM, TRUNCATE
  - kubectl delete, kubectl apply (生产)
  - iptables, ufw, firewall-cmd
  - chmod 777, chown -R
  - > 覆盖关键文件, dd if=
  - format, mkfs, fdisk
  - shutdown, reboot, init
"""

import json
import os
import sys
import stat
import shlex
import shutil
import signal
import pathlib
import hashlib
import tempfile
import subprocess
from datetime import datetime, timezone

SANDBOX_LOG = os.environ.get(
    'SANDBOX_LOG',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'sandbox_log.json')
)

SANDBOX_DIR = os.environ.get(
    'SANDBOX_DIR',
    str(pathlib.Path.home() / '.hermes' / 'sansheng' / 'sandbox')
)

# ──── 危险命令模式 ────

DANGEROUS_PATTERNS = [
    # 文件删除
    r'rm\s+-rf?\s', r'rm\s+-r\s', r'del\s+/[sS]',
    # 数据库破坏
    r'DROP\s+TABLE', r'DROP\s+DATABASE', r'DELETE\s+FROM\s+\w+\s*$', r'TRUNCATE\s+TABLE',
    # Kubernetes 危险操作
    r'kubectl\s+delete', r'kubectl\s+apply\s+.*production',
    # 防火墙/网络
    r'iptables\s+-[ADIF]', r'ufw\s+', r'firewall-cmd\s+',
    # 权限变更
    r'chmod\s+777', r'chown\s+-R\s',
    # 磁盘操作
    r'dd\s+if=', r'format\s+', r'mkfs', r'fdisk',
    # 系统级
    r'shutdown', r'reboot', r'init\s+[0-6]',
    # 覆盖关键文件
    r'>\s*/etc/', r'>\s*/boot/', r'>\s*/sys/',
]

MEDIUM_PATTERNS = [
    r'pip\s+install', r'pip3\s+install', r'npm\s+install', r'yarn\s+add',
    r'go\s+install', r'cargo\s+install', r'apt\s+install', r'brew\s+install',
    r'npm\s+build', r'make\s+build', r'cmake',
    r'pytest', r'tox', r'jest', r'go\s+test',
    r'docker\s+build', r'docker-compose\s+build',
    r'curl\s+.*\|.*(bash|sh)', r'wget\s+.*\|\s*(bash|sh)',
]

LOW_PATTERNS = [
    r'^ls\s', r'^cat\s', r'^head\s', r'^tail\s', r'^less\s',
    r'^grep\s', r'^find\s', r'^file\s', r'^stat\s',
    r'^git\s+status', r'^git\s+log', r'^git\s+diff', r'^git\s+branch',
    r'^echo\s', r'^printf\s', r'^whoami', r'^pwd', r'^date',
    r'^df\s', r'^du\s', r'^free\s', r'^top\s', r'^ps\s',
    r'^which\s', r'^type\s', r'^command\s',
]


def classify_command(command: str) -> dict:
    """判定命令的风险等级"""
    import re

    # 先检查危险模式
    for pattern in DANGEROUS_PATTERNS:
        if re.search(pattern, command, re.IGNORECASE):
            return {
                "level": "high",
                "reason": f"匹配危险模式: {pattern[:50]}",
                "needs_sandbox": True,
                "needs_hitl": True,
            }

    # 检查中等风险
    for pattern in MEDIUM_PATTERNS:
        if re.search(pattern, command, re.IGNORECASE):
            return {
                "level": "medium",
                "reason": f"匹配安装/构建/测试模式: {pattern[:50]}",
                "needs_sandbox": False,
                "needs_hitl": False,
            }

    # 检查低风险
    for pattern in LOW_PATTERNS:
        if re.search(pattern, command, re.IGNORECASE):
            return {
                "level": "low",
                "reason": f"匹配低风险模式: {pattern[:50]}",
                "needs_sandbox": False,
                "needs_hitl": False,
            }

    # 默认：有 IO 操作的 → medium，纯查询 → low
    has_write = any(kw in command for kw in ['>', '>>', 'tee', 'cp ', 'mv ', 'mkdir', 'touch', 'write'])
    if has_write:
        return {
            "level": "medium",
            "reason": "检测到写操作",
            "needs_sandbox": False,
            "needs_hitl": False,
        }

    return {
        "level": "low",
        "reason": "未匹配任何风险模式，默认低风险",
        "needs_sandbox": False,
        "needs_hitl": False,
    }


def run_in_foreground(command: str, timeout: int = 300, workdir: str = None):
    """🟢 低风险：直接执行"""
    return subprocess.run(
        command,
        shell=True,
        timeout=timeout,
        cwd=workdir,
        capture_output=True,
        text=True,
    )


def run_with_timeout(command: str, timeout: int = 600, workdir: str = None):
    """🟡 中等风险：subprocess + timeout + resource limits"""
    import resource

    def set_limits():
        # 限制内存 2GB
        try:
            resource.setrlimit(resource.RLIMIT_AS, (2 * 1024 * 1024 * 1024, 2 * 1024 * 1024 * 1024))
        except:
            pass
        # 限制 CPU 时间
        try:
            resource.setrlimit(resource.RLIMIT_CPU, (timeout, timeout))
        except:
            pass

    return subprocess.run(
        command,
        shell=True,
        timeout=timeout,
        cwd=workdir,
        capture_output=True,
        text=True,
        preexec_fn=set_limits,
    )


def run_in_sandbox(command: str, timeout: int = 900, workdir: str = None):
    """🔴 高风险：临时目录隔离（Docker 后端可选）"""
    # 创建临时工作区
    sandbox_path = tempfile.mkdtemp(prefix='hermes_sandbox_', dir=SANDBOX_DIR)
    os.makedirs(sandbox_path, exist_ok=True)

    # 记录沙箱信息
    sandbox_info = {
        "sandbox_path": sandbox_path,
        "command": command,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }

    # 尝试 Docker 隔离
    docker_available = shutil.which('docker') is not None

    if docker_available:
        try:
            result = subprocess.run(
                [
                    'docker', 'run', '--rm',
                    '--memory=1g',
                    '--cpus=1',
                    '--network=none',
                    '-v', f'{sandbox_path}:/workspace',
                    '-w', '/workspace',
                    'alpine:latest',
                    'sh', '-c', command,
                ],
                timeout=timeout,
                capture_output=True,
                text=True,
            )
            sandbox_info["backend"] = "docker"
            sandbox_info["exit_code"] = result.returncode
        except FileNotFoundError:
            docker_available = False

    if not docker_available:
        # Fallback: 在临时目录执行
        try:
            os.makedirs(sandbox_path, exist_ok=True)
            os.chmod(sandbox_path, stat.S_IRWXU)

            result = subprocess.run(
                command,
                shell=True,
                timeout=timeout,
                cwd=sandbox_path,
                capture_output=True,
                text=True,
            )
            sandbox_info["backend"] = "temp_dir"
            sandbox_info["exit_code"] = result.returncode
        except Exception as e:
            result = subprocess.CompletedProcess(
                args=command,
                returncode=-1,
                stdout="",
                stderr=str(e),
            )
            sandbox_info["backend"] = "temp_dir"
            sandbox_info["exit_code"] = -1

    # 清理
    sandbox_info["cleaned_at"] = datetime.now(timezone.utc).isoformat()
    try:
        shutil.rmtree(sandbox_path, ignore_errors=True)
        sandbox_info["cleaned"] = True
    except:
        sandbox_info["cleaned"] = False

    return result, sandbox_info


def load_log():
    if os.path.exists(SANDBOX_LOG):
        with open(SANDBOX_LOG, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {"executions": []}


def save_log(log):
    os.makedirs(os.path.dirname(SANDBOX_LOG), exist_ok=True)
    with open(SANDBOX_LOG, 'w', encoding='utf-8') as f:
        json.dump(log, f, ensure_ascii=False, indent=2)


def log_execution(command, level, result, sandbox_info=None):
    """记录执行到日志"""
    log = load_log()
    record = {
        "at": datetime.now(timezone.utc).isoformat(),
        "command": command[:200],
        "command_hash": hashlib.sha256(command.encode()).hexdigest()[:16],
        "level": level,
        "exit_code": result.returncode,
        "stdout_len": len(result.stdout) if result.stdout else 0,
        "stderr_len": len(result.stderr) if result.stderr else 0,
        "sandbox_info": sandbox_info,
    }
    log['executions'].append(record)
    save_log(log)
    return record


def cmd_classify(command: str):
    """CLI: classify"""
    result = classify_command(command)
    icons = {"low": "🟢", "medium": "🟡", "high": "🔴"}
    print(f"{icons.get(result['level'], '⚪')} 风险等级: {result['level'].upper()}")
    print(f"   原因: {result['reason']}")
    print(f"   需要沙箱: {'是' if result['needs_sandbox'] else '否'}")
    print(f"   需要HITL审批: {'是' if result['needs_hitl'] else '否'}")
    return result


def cmd_run(command: str, level: str = None, timeout: int = None, workdir: str = None):
    """CLI: run"""
    # 自动判定等级
    if level is None:
        classification = classify_command(command)
        level = classification['level']
        print(f"🔍 自动判定风险等级: {level.upper()}")
    else:
        classification = classify_command(command)

    # 设置超时
    default_timeouts = {"low": 300, "medium": 600, "high": 900}
    if timeout is None:
        timeout = default_timeouts.get(level, 300)

    sandbox_info = None

    try:
        if level == "low":
            result = run_in_foreground(command, timeout, workdir)
        elif level == "medium":
            result = run_with_timeout(command, timeout, workdir)
        elif level == "high":
            result, sandbox_info = run_in_sandbox(command, timeout, workdir)
        else:
            print(f"❌ 未知等级: {level}")
            return
    except subprocess.TimeoutExpired as e:
        print(f"⏰ 命令超时 ({timeout}s)")
        result = subprocess.CompletedProcess(
            args=command,
            returncode=-1,
            stdout=e.stdout.decode() if e.stdout else "",
            stderr=f"Timeout after {timeout}s" + (e.stderr.decode() if e.stderr else ""),
        )
    except Exception as e:
        print(f"❌ 执行失败: {e}")
        result = subprocess.CompletedProcess(
            args=command,
            returncode=-1,
            stdout="",
            stderr=str(e),
        )

    # 记录
    record = log_execution(command, level, result, sandbox_info)

    # 输出结果
    print(f"\n{'='*60}")
    print(f"📋 执行结果 (等级: {level.upper()}, 后端: {sandbox_info.get('backend', 'direct') if sandbox_info else 'direct'})")

    if result.stdout:
        print(f"\n📤 STDOUT ({len(result.stdout)} chars):")
        print(result.stdout[:2000])
        if len(result.stdout) > 2000:
            print(f"... (截断, 共 {len(result.stdout)} 字符)")

    if result.stderr:
        print(f"\n📥 STDERR ({len(result.stderr)} chars):")
        print(result.stderr[:1000])

    print(f"\n🔢 退出码: {result.returncode}")
    if sandbox_info:
        print(f"📦 沙箱路径: {sandbox_info.get('sandbox_path', '?')}")
        print(f"🧹 已清理: {'是' if sandbox_info.get('cleaned') else '否'}")

    return result


def cmd_run_script(script_path: str, level: str = None, timeout: int = None):
    """CLI: run-script"""
    if not os.path.exists(script_path):
        print(f"❌ 脚本不存在: {script_path}")
        return

    with open(script_path, 'r') as f:
        content = f.read()

    return cmd_run(content, level, timeout)


def cmd_stats():
    """CLI: stats"""
    log = load_log()
    executions = log.get('executions', [])

    if not executions:
        print("📊 Sandbox 统计: 暂无执行记录")
        return

    total = len(executions)
    by_level = {}
    errors = []
    for e in executions:
        lv = e.get('level', 'unknown')
        by_level[lv] = by_level.get(lv, 0) + 1
        if e.get('exit_code', 0) != 0:
            errors.append(e)

    print(f"📊 Sandbox 执行统计")
    print(f"   总执行次数: {total}")
    print(f"   错误次数: {len(errors)}")
    print(f"   错误率: {len(errors)/total*100:.1f}%" if total > 0 else "")
    print(f"\n   按等级分布:")
    for lv in ['low', 'medium', 'high']:
        count = by_level.get(lv, 0)
        if count > 0:
            print(f"     {lv:8s}: {count}")

    if errors:
        print(f"\n   最近错误 ({min(5, len(errors))}):")
        for e in errors[-5:]:
            cmd = e.get('command', '?')[:60]
            print(f"     [{e.get('level', '?')}] {cmd} → exit={e.get('exit_code', '?')}")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return

    cmd = sys.argv[1]

    if cmd == 'classify':
        if len(sys.argv) < 3:
            print("用法: sandbox.py classify <command>")
            return
        cmd_classify(sys.argv[2])

    elif cmd == 'run':
        if len(sys.argv) < 3:
            print("用法: sandbox.py run <command> [--level low|medium|high] [--timeout N] [--workdir PATH]")
            return
        command = sys.argv[2]
        level = None
        timeout = None
        workdir = None
        if '--level' in sys.argv:
            idx = sys.argv.index('--level')
            if idx + 1 < len(sys.argv):
                level = sys.argv[idx + 1]
        if '--timeout' in sys.argv:
            idx = sys.argv.index('--timeout')
            if idx + 1 < len(sys.argv):
                timeout = int(sys.argv[idx + 1])
        if '--workdir' in sys.argv:
            idx = sys.argv.index('--workdir')
            if idx + 1 < len(sys.argv):
                workdir = sys.argv[idx + 1]
        cmd_run(command, level, timeout, workdir)

    elif cmd == 'run-script':
        if len(sys.argv) < 3:
            print("用法: sandbox.py run-script <script_path> [--level ...]")
            return
        script_path = sys.argv[2]
        level = None
        timeout = None
        if '--level' in sys.argv:
            idx = sys.argv.index('--level')
            if idx + 1 < len(sys.argv):
                level = sys.argv[idx + 1]
        if '--timeout' in sys.argv:
            idx = sys.argv.index('--timeout')
            if idx + 1 < len(sys.argv):
                timeout = int(sys.argv[idx + 1])
        cmd_run_script(script_path, level, timeout)

    elif cmd == 'stats':
        cmd_stats()

    else:
        print(__doc__)


if __name__ == '__main__':
    main()
