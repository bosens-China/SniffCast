"""Windows Task Scheduler integration for user-session logon auto-recovery (`SniffCastGateway`)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from backend.core.process import CREATE_NO_WINDOW
from backend.service.runtime import GATEWAY_DIR

TASK_NAME = "SniffCastGateway"
DAEMON_MODULE_ARGS = "-m backend.service.daemon"

PowerShellRunner = Callable[[str, dict[str, str]], tuple[int, str, str]]


@dataclass(frozen=True)
class TaskScheduleStatus:
    installed: bool
    state: str
    enabled: bool
    last_run_result: int | None = None
    execute: str = ""
    arguments: str = ""
    working_directory: str = ""


def resolve_pythonw_executable(gateway_dir: Path = GATEWAY_DIR) -> Path:
    """Locate `.venv/Scripts/pythonw.exe` (windowless interpreter) with safe fallbacks."""
    venv_pythonw = gateway_dir / ".venv" / "Scripts" / "pythonw.exe"
    if venv_pythonw.is_file():
        return venv_pythonw

    venv_python = gateway_dir / ".venv" / "Scripts" / "python.exe"
    if venv_python.is_file():
        return venv_python

    current_exe = Path(sys.executable).resolve()
    sibling_pythonw = current_exe.with_name("pythonw.exe")
    if sibling_pythonw.is_file():
        return sibling_pythonw
    return current_exe


def _default_powershell_runner(script: str, extra_env: dict[str, str]) -> tuple[int, str, str]:
    merged_env = dict(os.environ)
    merged_env.update(extra_env)
    wrapped = (
        "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
        "$ErrorActionPreference = 'Stop'; "
        f"{script}"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", wrapped],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=20,
        creationflags=CREATE_NO_WINDOW,
        env=merged_env,
        check=False,
    )
    return int(proc.returncode), proc.stdout.strip(), proc.stderr.strip()


def query_scheduled_task(
    task_name: str = TASK_NAME,
    *,
    runner: PowerShellRunner = _default_powershell_runner,
) -> TaskScheduleStatus:
    script = (
        "$task = Get-ScheduledTask -TaskName $env:SNIFFCAST_TASK_NAME -ErrorAction SilentlyContinue; "
        "if ($null -eq $task) { "
        "  @{ installed = $false; state = 'NotInstalled'; enabled = $false } | ConvertTo-Json -Compress; "
        "  exit 0 "
        "}; "
        "$info = Get-ScheduledTaskInfo -TaskName $env:SNIFFCAST_TASK_NAME -ErrorAction SilentlyContinue; "
        "$act = $task.Actions | Select-Object -First 1; "
        "@{ "
        "  installed = $true; "
        "  state = [string]$task.State; "
        "  enabled = [bool]$task.Settings.Enabled; "
        "  last_run_result = if ($null -ne $info) { [int]$info.LastTaskResult } else { $null }; "
        "  execute = if ($null -ne $act) { [string]$act.Execute } else { '' }; "
        "  arguments = if ($null -ne $act) { [string]$act.Arguments } else { '' }; "
        "  working_directory = if ($null -ne $act) { [string]$act.WorkingDirectory } else { '' } "
        "} | ConvertTo-Json -Compress"
    )
    code, stdout, stderr = runner(script, {"SNIFFCAST_TASK_NAME": task_name})
    if code != 0:
        detail = stderr or stdout or f"退出码 {code}"
        raise RuntimeError(f"查询 Windows 计划任务失败：{detail}")
    try:
        data = json.loads(stdout) if stdout else {}
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"解析计划任务状态失败：{stdout}") from exc

    if not isinstance(data, dict) or not data.get("installed"):
        return TaskScheduleStatus(installed=False, state="NotInstalled", enabled=False)

    raw_last = data.get("last_run_result")
    last_result = int(raw_last) if isinstance(raw_last, int) else None
    return TaskScheduleStatus(
        installed=True,
        state=str(data.get("state") or "Unknown"),
        enabled=bool(data.get("enabled", True)),
        last_run_result=last_result,
        execute=str(data.get("execute") or ""),
        arguments=str(data.get("arguments") or ""),
        working_directory=str(data.get("working_directory") or ""),
    )


def install_scheduled_task(
    *,
    gateway_dir: Path = GATEWAY_DIR,
    pythonw_path: Path | None = None,
    task_name: str = TASK_NAME,
    runner: PowerShellRunner = _default_powershell_runner,
) -> TaskScheduleStatus:
    """Register or update the current-user `AtLogOn` task without UAC elevation."""
    exe = (pythonw_path or resolve_pythonw_executable(gateway_dir)).resolve()
    exe_arg = f'"{exe}"' if " " in str(exe) else str(exe)
    workdir = gateway_dir.resolve()
    script = (
        "$currentUser = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name; "
        "if ([string]::IsNullOrWhiteSpace($currentUser)) { $currentUser = $env:USERNAME }; "
        "$action = New-ScheduledTaskAction "
        "  -Execute $env:SNIFFCAST_TASK_EXEC "
        "  -Argument $env:SNIFFCAST_TASK_ARGS "
        "  -WorkingDirectory $env:SNIFFCAST_TASK_WORKDIR; "
        "$trigger = New-ScheduledTaskTrigger -AtLogOn -User $currentUser; "
        "$settings = New-ScheduledTaskSettingsSet "
        "  -AllowStartIfOnBatteries "
        "  -DontStopIfGoingOnBatteries "
        "  -StartWhenAvailable "
        "  -ExecutionTimeLimit ([TimeSpan]::Zero) "
        "  -RestartCount 3 "
        "  -RestartInterval (New-TimeSpan -Minutes 1) "
        "  -MultipleInstances IgnoreNew; "
        "$settings.Priority = 4; "
        "Register-ScheduledTask "
        "  -TaskName $env:SNIFFCAST_TASK_NAME "
        "  -Description 'SniffCast 本地流媒体投屏网关与网页遥控台后台守护服务' "
        "  -Action $action "
        "  -Trigger $trigger "
        "  -Settings $settings "
        "  -Force | Out-Null"
    )
    env_vars = {
        "SNIFFCAST_TASK_NAME": task_name,
        "SNIFFCAST_TASK_EXEC": exe_arg,
        "SNIFFCAST_TASK_ARGS": DAEMON_MODULE_ARGS,
        "SNIFFCAST_TASK_WORKDIR": str(workdir),
    }
    code, stdout, stderr = runner(script, env_vars)
    if code != 0:
        detail = stderr or stdout or f"退出码 {code}"
        raise RuntimeError(f"注册 Windows 计划任务失败：{detail}")
    return query_scheduled_task(task_name, runner=runner)


def uninstall_scheduled_task(
    task_name: str = TASK_NAME,
    *,
    runner: PowerShellRunner = _default_powershell_runner,
) -> bool:
    """Remove the scheduled task if present. Returns True when removed, False if absent."""
    status = query_scheduled_task(task_name, runner=runner)
    if not status.installed:
        return False
    script = (
        "Stop-ScheduledTask -TaskName $env:SNIFFCAST_TASK_NAME -ErrorAction SilentlyContinue; "
        "Unregister-ScheduledTask -TaskName $env:SNIFFCAST_TASK_NAME -Confirm:$false"
    )
    code, stdout, stderr = runner(script, {"SNIFFCAST_TASK_NAME": task_name})
    if code != 0:
        detail = stderr or stdout or f"退出码 {code}"
        raise RuntimeError(f"移除 Windows 计划任务失败：{detail}")
    return True


def start_scheduled_task(
    task_name: str = TASK_NAME,
    *,
    runner: PowerShellRunner = _default_powershell_runner,
) -> None:
    script = "Start-ScheduledTask -TaskName $env:SNIFFCAST_TASK_NAME"
    code, stdout, stderr = runner(script, {"SNIFFCAST_TASK_NAME": task_name})
    if code != 0:
        detail = stderr or stdout or f"退出码 {code}"
        raise RuntimeError(f"启动 Windows 计划任务失败：{detail}")


def stop_scheduled_task(
    task_name: str = TASK_NAME,
    *,
    runner: PowerShellRunner = _default_powershell_runner,
) -> None:
    script = "Stop-ScheduledTask -TaskName $env:SNIFFCAST_TASK_NAME -ErrorAction SilentlyContinue"
    runner(script, {"SNIFFCAST_TASK_NAME": task_name})
