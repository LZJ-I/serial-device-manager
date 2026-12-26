"""GTK4 application for managing Linux USB serial devices."""

from __future__ import annotations

import glob
import os
import subprocess
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Pango", "1.0")
from gi.repository import Gio, GLib, Gtk, Pango

from .privileges import PrivilegeClient, PrivilegeError
from .rules import (
    PortIdentity,
    identify_port,
    load_mappings,
    make_mapping,
    render_rules,
    save_mappings,
    validate_device_name,
)


APP_ID = "io.github.lzj_i.SerialDeviceManager"
APP_TITLE = "串口设备管理器"


@dataclass
class SerialPort:
    path: str
    properties: dict[str, str]
    identity: PortIdentity
    alias: str = ""
    online: bool = True

    @property
    def vendor(self) -> str:
        return (
            self.properties.get("ID_VENDOR_FROM_DATABASE")
            or self.properties.get("ID_VENDOR")
            or self.properties.get("OFFLINE_LABEL")
            or "未知厂商"
        )

    @property
    def model(self) -> str:
        return self.properties.get("ID_MODEL_FROM_DATABASE") or self.properties.get("ID_MODEL") or (
            "已保存设备" if not self.online else "未知型号"
        )

    @property
    def serial(self) -> str:
        return self.properties.get("ID_SERIAL_SHORT") or self.properties.get("ID_SERIAL") or (
            "未连接" if not self.online else "无序列号"
        )

    @property
    def title(self) -> str:
        title = self.alias and f"{self.alias}  ·  {self.path}" or self.path
        return title if self.online else f"{title}  ·  未连接"

    @property
    def subtitle(self) -> str:
        return f"{self.vendor} · {self.model} · {self.serial}"


def run_command(arguments: list[str], timeout: float = 3.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        arguments,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def read_properties(path: str) -> dict[str, str]:
    try:
        result = run_command(["udevadm", "info", "--query=property", "--name", path])
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return {}
    if result.returncode != 0:
        return {}
    properties: dict[str, str] = {}
    for line in result.stdout.splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        properties[key] = value
    return properties


def discover_ports() -> list[SerialPort]:
    paths: set[str] = set()
    for pattern in ("/dev/ttyACM*", "/dev/ttyUSB*"):
        paths.update(glob.glob(pattern))
    for link in glob.glob("/dev/serial/by-id/*"):
        target = os.path.realpath(link)
        if target.startswith("/dev/"):
            paths.add(target)

    ports: list[SerialPort] = []
    for path in sorted(paths):
        if not os.path.exists(path):
            continue
        properties = read_properties(path)
        if not properties:
            continue
        if properties.get("SUBSYSTEM") not in (None, "tty"):
            continue
        identity = identify_port(properties)
        ports.append(SerialPort(path=path, properties=properties, identity=identity))
    return ports


class MainWindow(Gtk.ApplicationWindow):
    def __init__(self, application: Gtk.Application) -> None:
        super().__init__(application=application, title=APP_TITLE)
        self.set_default_size(1040, 680)
        self.set_size_request(760, 480)

        self.mappings = load_mappings()
        self.ports: list[SerialPort] = []
        self.selected: SerialPort | None = None
        self.privilege_client = PrivilegeClient()
        self.authenticated = False

        self._build_ui()
        self.refresh()
        GLib.idle_add(self._authenticate_at_startup)
        GLib.timeout_add_seconds(3, self._poll_devices)
        self.connect("close-request", self._on_close_request)

    def _build_ui(self) -> None:
        header = Gtk.HeaderBar()
        refresh_button = Gtk.Button.new_from_icon_name("view-refresh-symbolic")
        refresh_button.set_tooltip_text("刷新设备")
        refresh_button.connect("clicked", lambda _button: self.refresh())
        header.pack_start(refresh_button)
        self.set_titlebar(header)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(14)
        root.set_margin_start(14)
        root.set_margin_end(14)
        self.set_child(root)

        intro = Gtk.Label(
            label="管理 USB 串口设备，并为设备设置稳定路径。自定义设备名称会生成 udev 符号链接，例如 /dev/esp32-office。"
        )
        intro.set_xalign(0)
        intro.set_wrap(True)
        root.append(intro)

        self.info_bar = Gtk.InfoBar()
        self.info_bar.set_show_close_button(True)
        self.info_label = Gtk.Label()
        self.info_label.set_xalign(0)
        self.info_label.set_wrap(True)
        self.info_bar.add_child(self.info_label)
        self.info_bar.connect("response", lambda *_args: self.info_bar.set_revealed(False))
        self.info_bar.set_revealed(False)
        root.append(self.info_bar)

        self.paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        self.paned.set_position(500)
        self.paned.set_hexpand(True)
        self.paned.set_vexpand(True)
        root.append(self.paned)

        self.list_box = Gtk.ListBox()
        self.list_box.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.list_box.set_activate_on_single_click(True)
        self.list_box.connect("row-selected", self._on_row_selected)
        list_scroller = Gtk.ScrolledWindow()
        list_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        list_scroller.set_min_content_width(420)
        list_scroller.set_child(self.list_box)
        self.paned.set_start_child(list_scroller)

        editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        editor.set_margin_start(22)
        editor.set_margin_end(10)
        editor.set_margin_top(6)
        self.paned.set_end_child(editor)

        self.selection_label = Gtk.Label(label="选择左侧设备")
        self.selection_label.set_xalign(0)
        self.selection_label.add_css_class("title-2")
        editor.append(self.selection_label)

        self.details = Gtk.Grid(column_spacing=16, row_spacing=8)
        self.details.set_hexpand(True)
        editor.append(self.details)

        self.name_label = Gtk.Label(label="自定义设备名称")
        self.name_label.set_xalign(0)
        self.name_entry = Gtk.Entry()
        self.name_entry.set_placeholder_text("例如 esp32-office")
        self.name_entry.set_hexpand(True)
        self.name_entry.connect("activate", lambda _entry: self._save_name())
        self.details.attach(self.name_label, 0, 0, 1, 1)
        self.details.attach(self.name_entry, 1, 0, 1, 1)

        self.save_button = Gtk.Button(label="保存设备名称")
        self.save_button.add_css_class("suggested-action")
        self.save_button.connect("clicked", lambda _button: self._save_name())
        self.remove_button = Gtk.Button(label="移除设备名称")
        self.remove_button.add_css_class("destructive-action")
        self.remove_button.connect("clicked", lambda _button: self._remove_name())
        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        actions.append(self.save_button)
        actions.append(self.remove_button)
        editor.append(actions)

        explanation = Gtk.Label(
            label=(
                "识别方式会优先使用设备序列号。没有序列号时会绑定到当前物理 USB 插口。\n"
                "稳定路径规则文件：/etc/udev/rules.d/99-serial-device-manager.rules"
            )
        )
        explanation.set_xalign(0)
        explanation.set_wrap(True)
        explanation.add_css_class("dim-label")
        editor.append(explanation)

        self._clear_editor()

    def _show_notice(
        self,
        message: str,
        message_type: Gtk.MessageType = Gtk.MessageType.INFO,
        alert: bool = False,
    ) -> None:
        self.info_bar.set_message_type(message_type)
        self.info_label.set_text(message)
        self.info_bar.set_revealed(True)
        if alert:
            dialog = Gtk.AlertDialog()
            dialog.set_message(APP_TITLE)
            dialog.set_detail(message)
            dialog.show(self)

    def _authenticate_at_startup(self) -> bool:
        self._show_notice("正在请求系统管理员权限，请在系统对话框中完成认证。")
        try:
            self.privilege_client.start()
        except PrivilegeError as exc:
            self.authenticated = False
            self._show_notice(f"权限认证失败，保存功能已禁用。\n{exc}", Gtk.MessageType.ERROR, alert=True)
        else:
            self.authenticated = True
            self._show_notice("系统权限已认证，可以管理稳定设备路径。")
        self._update_edit_controls()
        return False

    def _on_close_request(self, _window: Gtk.ApplicationWindow) -> bool:
        self.privilege_client.close()
        return False

    def _update_edit_controls(self) -> None:
        if self.selected is None:
            self.name_entry.set_sensitive(False)
            self.save_button.set_sensitive(False)
            self.remove_button.set_sensitive(False)
            return
        can_edit = self.authenticated and bool(self.selected.identity.match)
        self.name_entry.set_sensitive(can_edit)
        self.save_button.set_sensitive(can_edit)
        self.remove_button.set_sensitive(self.authenticated and self.selected.identity.key in self.mappings)

    def _poll_devices(self) -> bool:
        previous = {(port.identity.key, port.path) for port in self.ports if port.online}
        current = discover_ports()
        now = {(port.identity.key, port.path) for port in current}
        if previous != now:
            self.refresh(current)
        return True

    def refresh(self, ports: list[SerialPort] | None = None) -> None:
        online_ports = ports if ports is not None else discover_ports()
        online_keys = {port.identity.key for port in online_ports}
        offline_ports: list[SerialPort] = []
        for key, mapping in self.mappings.items():
            if key in online_keys:
                continue
            match = mapping.get("match")
            if not match:
                continue
            identity = PortIdentity(
                key=key,
                match=str(match),
                reason=str(mapping.get("reason", "已保存规则")),
            )
            offline_ports.append(
                SerialPort(
                    path=str(mapping.get("last_seen_path", "未连接")),
                    properties={"OFFLINE_LABEL": str(mapping.get("label", "已保存设备"))},
                    identity=identity,
                    online=False,
                )
            )

        self.ports = online_ports + offline_ports
        for port in self.ports:
            mapping = self.mappings.get(port.identity.key, {})
            port.alias = str(mapping.get("alias", ""))
        self._populate_list()
        if online_ports or offline_ports:
            message = f"在线 USB 串口 {len(online_ports)} 个"
            if offline_ports:
                message += f"，已保存但未连接 {len(offline_ports)} 个"
            self._show_notice(message)
        else:
            self._show_notice("没有发现 USB 串口设备。插入设备后点击刷新。")

    def _populate_list(self) -> None:
        while True:
            row = self.list_box.get_row_at_index(0)
            if row is None:
                break
            self.list_box.remove(row)

        if not self.ports:
            empty = Gtk.ListBoxRow()
            label = Gtk.Label(label="未发现 USB 串口设备")
            label.set_margin_top(22)
            label.set_margin_bottom(22)
            label.set_margin_start(16)
            label.set_margin_end(16)
            label.add_css_class("dim-label")
            empty.set_child(label)
            empty.set_selectable(False)
            self.list_box.append(empty)
            self._clear_editor()
            return

        for port in self.ports:
            row = Gtk.ListBoxRow()
            row.port = port  # type: ignore[attr-defined]
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            box.set_margin_top(10)
            box.set_margin_start(12)
            box.set_margin_end(12)
            title = Gtk.Label(label=port.title)
            title.set_xalign(0)
            title.set_ellipsize(Pango.EllipsizeMode.END)
            title.add_css_class("heading")
            subtitle = Gtk.Label(label=port.subtitle)
            subtitle.set_xalign(0)
            subtitle.set_ellipsize(Pango.EllipsizeMode.END)
            subtitle.add_css_class("dim-label")
            box.append(title)
            box.append(subtitle)
            row.set_child(box)
            self.list_box.append(row)

        if self.selected:
            for index, port in enumerate(self.ports):
                if port.identity.key == self.selected.identity.key and port.path == self.selected.path:
                    self.list_box.select_row(self.list_box.get_row_at_index(index))
                    break

    def _on_row_selected(self, _list_box: Gtk.ListBox, row: Gtk.ListBoxRow | None) -> None:
        if row is None or not hasattr(row, "port"):
            self._clear_editor()
            return
        self.selected = row.port  # type: ignore[attr-defined]
        self._show_editor(self.selected)

    def _clear_editor(self) -> None:
        self.selected = None
        self.selection_label.set_text("选择左侧设备")
        self.name_entry.set_text("")
        self._update_edit_controls()
        for child in self._details_children():
            if child not in (self.name_label, self.name_entry):
                self.details.remove(child)

    def _show_editor(self, port: SerialPort) -> None:
        self.selection_label.set_text(port.title)
        self.name_entry.set_text(port.alias)
        self._update_edit_controls()

        for child in self._details_children():
            if child not in (self.name_label, self.name_entry):
                self.details.remove(child)

        rows = [
            ("当前路径", port.path),
            ("厂商", port.vendor),
            ("型号", port.model),
            ("序列号", port.serial),
            ("识别方式", port.identity.reason),
        ]
        if port.alias:
            rows.insert(1, ("稳定路径", f"/dev/{port.alias}"))
        for row_index, (label_text, value_text) in enumerate(rows, start=1):
            key = Gtk.Label(label=label_text)
            key.set_xalign(0)
            value = Gtk.Label(label=value_text)
            value.set_xalign(0)
            value.set_selectable(True)
            value.set_wrap(True)
            self.details.attach(key, 0, row_index, 1, 1)
            self.details.attach(value, 1, row_index, 1, 1)

        if not port.identity.match:
            self._show_notice("这个设备没有序列号或物理路径，无法安全建立稳定设备路径。", Gtk.MessageType.WARNING, alert=True)
        elif not port.online:
            self._show_notice("设备当前未连接，修改名称后会更新规则。")

    def _details_children(self):
        child = self.details.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            yield child
            child = next_child

    def _save_name(self) -> None:
        if self.selected is None:
            return
        if not self.authenticated:
            self._show_notice("管理员权限未认证，请重新打开应用。", Gtk.MessageType.ERROR, alert=True)
            return
        alias = self.name_entry.get_text().strip()
        error = validate_device_name(alias)
        if error:
            self._show_notice(error, Gtk.MessageType.WARNING, alert=True)
            return
        if not self.selected.identity.match:
            self._show_notice("这个设备没有可用的稳定识别信息。", Gtk.MessageType.WARNING, alert=True)
            return

        for key, mapping in self.mappings.items():
            if key != self.selected.identity.key and mapping.get("alias") == alias:
                self._show_notice(f"设备名称 {alias} 已经被其他设备使用。", Gtk.MessageType.WARNING, alert=True)
                return

        old_mappings = dict(self.mappings)
        self.mappings[self.selected.identity.key] = make_mapping(
            self.selected.identity,
            alias,
            self.selected.path,
            f"{self.selected.vendor} {self.selected.model}".strip(),
        )
        try:
            save_mappings(self.mappings)
            self.privilege_client.install_rules(render_rules(self.mappings))
        except (OSError, RuntimeError, PrivilegeError, subprocess.SubprocessError) as exc:
            self.mappings = old_mappings
            try:
                save_mappings(self.mappings)
            except OSError:
                pass
            self._show_notice(f"保存失败：{exc}", Gtk.MessageType.ERROR, alert=True)
            return
        self.refresh()
        self._show_notice(f"已保存设备名称，稳定路径为 /dev/{alias}。udev 规则已重新加载。")

    def _remove_name(self) -> None:
        if self.selected is None or self.selected.identity.key not in self.mappings:
            return
        if not self.authenticated:
            self._show_notice("管理员权限未认证，请重新打开应用。", Gtk.MessageType.ERROR, alert=True)
            return
        alias = self.mappings[self.selected.identity.key].get("alias", "")
        old_mappings = dict(self.mappings)
        del self.mappings[self.selected.identity.key]
        try:
            save_mappings(self.mappings)
            self.privilege_client.install_rules(render_rules(self.mappings))
        except (OSError, RuntimeError, PrivilegeError, subprocess.SubprocessError) as exc:
            self.mappings = old_mappings
            try:
                save_mappings(self.mappings)
            except OSError:
                pass
            self._show_notice(f"移除失败：{exc}", Gtk.MessageType.ERROR, alert=True)
            return
        self.refresh()
        self._show_notice(f"已移除 /dev/{alias} 的自定义设备名称。")


class SerialDeviceManager(Gtk.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)

    def do_activate(self) -> None:
        window = self.props.active_window
        if window is None:
            window = MainWindow(self)
        window.present()


def main() -> None:
    app = SerialDeviceManager()
    app.run(None)
