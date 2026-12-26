"""Root-side helper used by the desktop application through PolicyKit."""

from __future__ import annotations

import json
import pathlib
import subprocess
import sys
from typing import Any

if __package__ in (None, ""):
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
    from serial_device_manager.rules import RULE_FILE
else:
    from .rules import RULE_FILE


def write_rules_and_reload(text: str) -> None:
    if not isinstance(text, str) or len(text) > 1024 * 1024:
        raise ValueError("规则内容无效或过大。")
    RULE_FILE.parent.mkdir(parents=True, exist_ok=True)
    RULE_FILE.write_text(text, encoding="utf-8")
    subprocess.run(
        ["udevadm", "control", "--reload-rules"],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["udevadm", "trigger", "--subsystem-match=tty"],
        check=True,
        capture_output=True,
        text=True,
    )


def response(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False), flush=True)


def main() -> None:
    response({"ok": True, "event": "ready"})
    for line in sys.stdin:
        try:
            request = json.loads(line)
            if not isinstance(request, dict):
                raise ValueError("请求格式无效。")
            operation = request.get("op")
            if operation == "install_rules":
                write_rules_and_reload(request.get("text"))
                response({"ok": True})
            elif operation == "quit":
                response({"ok": True})
                return
            else:
                raise ValueError("未知的管理员操作。")
        except Exception as exc:
            response({"ok": False, "error": str(exc)})


if __name__ == "__main__":
    main()
