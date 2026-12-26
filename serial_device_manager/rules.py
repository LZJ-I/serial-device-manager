"""udev matching, rule generation, and configuration helpers."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable


RULE_FILE = Path("/etc/udev/rules.d/99-serial-device-manager.rules")
CONFIG_ROOT = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CONFIG_DIR = CONFIG_ROOT / "serial-device-manager"
CONFIG_FILE = CONFIG_DIR / "mappings.json"
LEGACY_CONFIG_FILE = CONFIG_ROOT / "serial-alias-manager" / "mappings.json"

ALIAS_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")


@dataclass(frozen=True)
class PortIdentity:
    """A stable identity and the udev expression that matches it."""

    key: str
    match: str | None
    reason: str


def udev_escape(value: str) -> str:
    """Escape a value for a quoted udev rule string."""

    return value.replace("\\", "\\\\").replace('"', '\\"')


def _parts(properties: dict[str, str], keys: Iterable[str]) -> list[str]:
    return [f"{key}={properties[key]}" for key in keys if properties.get(key)]


def identify_port(properties: dict[str, str]) -> PortIdentity:
    """Build a stable identity from udev properties.

    A unique USB serial is preferred. If it is unavailable, ID_PATH binds the
    device name to the physical USB socket. Matching only on VID/PID is deliberately
    rejected because it would make identical devices point at one another.
    """

    vendor = properties.get("ID_VENDOR_ID", "")
    model = properties.get("ID_MODEL_ID", "")
    interface = properties.get("ID_USB_INTERFACE_NUM", "")
    serial_short = properties.get("ID_SERIAL_SHORT", "")
    serial = properties.get("ID_SERIAL", "")
    path = properties.get("ID_PATH", "")

    if serial_short:
        identity_parts = _parts(
            properties,
            ("ID_VENDOR_ID", "ID_MODEL_ID", "ID_SERIAL_SHORT", "ID_USB_INTERFACE_NUM"),
        )
        match_parts = [
            'SUBSYSTEM=="tty"',
            f'ENV{{ID_VENDOR_ID}}=="{udev_escape(vendor)}"',
            f'ENV{{ID_MODEL_ID}}=="{udev_escape(model)}"',
            f'ENV{{ID_SERIAL_SHORT}}=="{udev_escape(serial_short)}"',
        ]
        if interface:
            match_parts.append(f'ENV{{ID_USB_INTERFACE_NUM}}=="{udev_escape(interface)}"')
        reason = "设备序列号"
    elif serial:
        identity_parts = _parts(
            properties,
            ("ID_VENDOR_ID", "ID_MODEL_ID", "ID_SERIAL", "ID_USB_INTERFACE_NUM"),
        )
        match_parts = [
            'SUBSYSTEM=="tty"',
            f'ENV{{ID_VENDOR_ID}}=="{udev_escape(vendor)}"',
            f'ENV{{ID_MODEL_ID}}=="{udev_escape(model)}"',
            f'ENV{{ID_SERIAL}}=="{udev_escape(serial)}"',
        ]
        if interface:
            match_parts.append(f'ENV{{ID_USB_INTERFACE_NUM}}=="{udev_escape(interface)}"')
        reason = "设备序列号"
    elif path:
        identity_parts = [f"ID_PATH={path}"]
        match_parts = [
            'SUBSYSTEM=="tty"',
            f'ENV{{ID_PATH}}=="{udev_escape(path)}"',
        ]
        reason = "物理 USB 插口"
    else:
        identity_parts = []
        match_parts = []
        reason = "没有唯一识别信息"

    if not identity_parts:
        return PortIdentity(key="", match=None, reason=reason)

    raw_key = "\x1f".join(identity_parts)
    key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:20]
    return PortIdentity(key=key, match=", ".join(match_parts), reason=reason)


def validate_device_name(name: str) -> str | None:
    """Return a validation error, or None when a device name is safe."""

    if not name:
        return "请输入自定义设备名称。"
    if not ALIAS_RE.fullmatch(name):
        return "设备名称只能以字母开头，并使用字母、数字、点、下划线或短横线。"
    if name in {"null", "zero", "random", "console", "stdin", "stdout", "stderr"}:
        return "这个名称容易和系统设备冲突，请换一个名称。"
    return None


# Kept as a compatibility name for callers that use the udev term.
validate_alias = validate_device_name


def load_mappings(path: Path = CONFIG_FILE) -> dict[str, dict[str, Any]]:
    candidates = [path]
    if path == CONFIG_FILE and LEGACY_CONFIG_FILE != CONFIG_FILE:
        candidates.append(LEGACY_CONFIG_FILE)
    for candidate in candidates:
        if not candidate.exists():
            continue
        try:
            raw = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(raw, dict):
            continue
        result: dict[str, dict[str, Any]] = {}
        for key, value in raw.items():
            if isinstance(key, str) and isinstance(value, dict):
                result[key] = value
        return result
    return {}


def save_mappings(mappings: dict[str, dict[str, Any]], path: Path = CONFIG_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(mappings, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def make_mapping(identity: PortIdentity, alias: str, path: str, label: str) -> dict[str, Any]:
    return {
        "alias": alias,
        "match": identity.match,
        "reason": identity.reason,
        "last_seen_path": path,
        "label": label,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


def render_rules(mappings: dict[str, dict[str, Any]]) -> str:
    """Render only rules owned by this application."""

    lines = [
        "# Managed by Serial Device Manager. Manual changes may be overwritten.",
        "# https://github.com/LZJ-I/serial-device-manager",
        "",
    ]
    for key, mapping in sorted(mappings.items()):
        alias = str(mapping.get("alias", ""))
        match = str(mapping.get("match", ""))
        if not alias or validate_device_name(alias) is not None or not match or "\n" in match or "\r" in match:
            continue
        label = str(mapping.get("label", "")).replace("\n", " ").strip()
        if label:
            lines.append(f"# {label} [{key}]")
        else:
            lines.append(f"# [{key}]")
        lines.append(f'{match}, SYMLINK+="{udev_escape(alias)}"')
        lines.append("")
    return "\n".join(lines)


def install_rules(text: str, rule_file: Path = RULE_FILE) -> None:
    """Write and reload rules, using PolicyKit when the app is not root."""

    if os.geteuid() == 0:
        rule_file.parent.mkdir(parents=True, exist_ok=True)
        rule_file.write_text(text, encoding="utf-8")
        subprocess.run(["udevadm", "control", "--reload-rules"], check=True)
        subprocess.run(["udevadm", "trigger", "--subsystem-match=tty"], check=True)
        return

    # pkexec passes the content via stdin. No shell is involved and the path is
    # fixed, so an alias cannot turn into a command-line argument.
    try:
        result = subprocess.run(
            ["pkexec", "/usr/bin/tee", str(rule_file)],
            input=text,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise RuntimeError("系统中没有 pkexec，无法请求管理员权限。") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("等待权限确认超时。") from exc
    if result.returncode != 0:
        message = result.stderr.strip() or "权限请求被取消。"
        raise RuntimeError(message)

    for command in (
        ["udevadm", "control", "--reload-rules"],
        ["udevadm", "trigger", "--subsystem-match=tty"],
    ):
        result = subprocess.run(
            ["pkexec", *command],
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            check=False,
            timeout=120,
        )
        if result.returncode != 0:
            message = result.stderr.strip() or f"命令执行失败：{' '.join(command)}"
            raise RuntimeError(message)
