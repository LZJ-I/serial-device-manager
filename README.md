# Serial Device Manager

面向 Linux 的 GTK4 桌面工具，用于管理 USB 串口设备，并为设备创建稳定、易读的路径。

例如，把系统动态分配的 `/dev/ttyACM2` 关联到固定路径 `/dev/esp32-office`。

## 名称说明

用户输入的值称为“自定义设备名称”。它会用于生成 `/dev/<名称>`，同时也是设备在列表中的识别名称，明确表示这个名称会参与生成稳定路径。

## 功能

* 自动发现 `/dev/ttyACM*` 和 `/dev/ttyUSB*`
* 显示厂商、型号、序列号和 USB 路径
* 优先使用设备序列号建立稳定匹配
* 设备没有序列号时使用物理 USB 插口路径
* 管理 `/etc/udev/rules.d/99-serial-device-manager.rules`
* 通过 PolicyKit 请求权限并重新加载 `udev`
* 设备拔出后保留已保存的名称，方便后续修改或移除
* 防止两个设备使用相同名称

## 运行环境

需要 Linux、Python 3.10 或更高版本、GTK 4、PyGObject、PolicyKit 和 udev。

Debian、Ubuntu、Linux Mint 可以安装依赖：

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 policykit-1 udev
```

启动应用：

```bash
python3 -m serial_device_manager
```

也可以直接运行：

```bash
./run.sh
```

## 使用方法

1. 插入 USB 串口设备。
2. 点击刷新并选择设备。
3. 在右侧输入自定义设备名称，例如 `esp32-office`。
4. 点击保存设备名称。
5. 首次保存时允许系统权限请求。工具会写入规则并重新加载 `udev`。
6. 在终端或支持自定义设备路径的软件中使用 `/dev/esp32-office`。

```bash
esptool --port /dev/esp32-office flash_id
```

## 设备没有序列号时

工具会使用物理 USB 路径作为匹配条件。此时稳定路径会跟随主机上的那个 USB 插口。设备换到另一个插口后，需要重新保存一次名称。

多个完全相同且没有序列号的设备无法仅凭 VID 和 PID 区分。工具会等待可用的唯一识别信息，避免生成可能指向错误设备的规则。

## 配置和规则

工具管理自己的规则文件：

```text
/etc/udev/rules.d/99-serial-device-manager.rules
```

用户配置保存在：

```text
~/.config/serial-device-manager/mappings.json
```

应用会读取旧版本的 `~/.config/serial-alias-manager/mappings.json`，保存后迁移到新的配置目录。已有规则文件会继续由系统保留，新的规则写入新的管理器文件。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## 许可证

MIT License
