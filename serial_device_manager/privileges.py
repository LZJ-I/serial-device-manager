"""One-time PolicyKit authentication and a long-lived udev helper client."""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
from pathlib import Path
from typing import Any


class PrivilegeError(RuntimeError):
    """Raised when the privileged helper cannot be started or used."""


class PrivilegeClient:
    """Keep one authenticated root helper for the lifetime of the app."""

    def __init__(self) -> None:
        self._process: subprocess.Popen[str] | None = None
        self._direct_root = os.geteuid() == 0

    @property
    def authenticated(self) -> bool:
        return self._direct_root or self._process is not None and self._process.poll() is None

    def start(self) -> None:
        if self._direct_root:
            return
        if self._process is not None:
            return

        package_root = Path(__file__).resolve().parent.parent
        environment = os.environ.copy()
        current_python_path = environment.get("PYTHONPATH", "")
        environment["PYTHONPATH"] = str(package_root) + (
            os.pathsep + current_python_path if current_python_path else ""
        )
        try:
            process = subprocess.Popen(
                ["pkexec", sys.executable, "-m", "serial_device_manager.privileged_helper"],
                cwd=str(package_root),
                env=environment,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        except FileNotFoundError as exc:
            raise PrivilegeError("系统中没有 pkexec，无法请求管理员权限。") from exc

        self._process = process
        try:
            response = self._read_response(timeout=120)
        except Exception:
            self.close()
            raise
        if not response.get("ok") or response.get("event") != "ready":
            message = str(response.get("error") or "管理员权限认证失败。")
            self.close()
            raise PrivilegeError(message)

    def install_rules(self, text: str) -> None:
        if not self.authenticated:
            raise PrivilegeError("管理员权限未认证，请重新打开应用。")
        if self._direct_root:
            from .privileged_helper import write_rules_and_reload

            try:
                write_rules_and_reload(text)
            except Exception as exc:
                raise PrivilegeError(str(exc)) from exc
            return
        self._send({"op": "install_rules", "text": text})

    def close(self) -> None:
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            if process.poll() is None and process.stdin is not None:
                process.stdin.write(json.dumps({"op": "quit"}) + "\n")
                process.stdin.flush()
                self._read_response(timeout=2)
        except (BrokenPipeError, OSError, PrivilegeError):
            pass
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()

    def _send(self, request: dict[str, Any]) -> dict[str, Any]:
        process = self._process
        if process is None or process.stdin is None:
            raise PrivilegeError("管理员权限未认证，请重新打开应用。")
        try:
            process.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
            process.stdin.flush()
            response = self._read_response(timeout=120)
        except (BrokenPipeError, OSError, PrivilegeError) as exc:
            raise PrivilegeError("管理员权限进程已退出，请重新打开应用。") from exc
        if not response.get("ok"):
            raise PrivilegeError(str(response.get("error") or "管理员操作失败。"))
        return response

    def _read_response(self, timeout: int) -> dict[str, Any]:
        process = self._process
        if process is None or process.stdout is None:
            raise PrivilegeError("管理员权限进程未启动。")
        ready, _, _ = select.select([process.stdout], [], [], timeout)
        if not ready:
            raise PrivilegeError("等待管理员权限认证超时。")
        line = process.stdout.readline()
        if not line:
            error = ""
            if process.stderr is not None:
                error = process.stderr.read().strip()
            raise PrivilegeError(error or "管理员权限认证被取消。")
        try:
            response = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PrivilegeError("管理员进程返回了无法识别的结果。") from exc
        if not isinstance(response, dict):
            raise PrivilegeError("管理员进程返回了无效结果。")
        return response
