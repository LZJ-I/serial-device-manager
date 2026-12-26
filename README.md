# Serial Alias Manager

一个面向 Linux 的 GTK4 桌面工具，用来给 USB 串口设备分配稳定、易读的名称。

例如，把每次连接时可能变化的 `/dev/ttyACM2` 映射成固定的 `/dev/esp32-office`。

## 为什么做这个工具

目前能找到的相近项目主要有两类。

* Windows 上有图形化的 USB 串口重命名工具。
* Linux 上通常需要手写 `udev` 规则，或者使用命令行工具。

这个项目把 Linux 上最容易出错的几步合在一起完成。

* 自动发现 `/dev/ttyACM*` 和 `/dev/ttyUSB*`
* 显示厂商、型号、序列号和 USB 路径
* 优先使用设备序列号建立稳定匹配
* 没有序列号时使用物理 USB 路径
* 生成 `/etc/udev/rules.d/99-serial-alias-manager.rules`
* 通过 PolicyKit 请求权限后自动重新加载规则
* 保存的外号可以在设备重新连接后继续使用
* 设备拔出后仍会保留已保存的外号，方便改名或删除规则

## 运行环境

需要 Linux、Python 3.10 或更高版本、GTK 4 和 PyGObject。

Debian、Ubuntu、Linux Mint 可以安装依赖：

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 policykit-1 udev
```

启动：

```bash
python3 -m serial_alias_manager
```

也可以直接运行：

```bash
./run.sh
```

## 使用方法

1. 插入 USB 串口设备。
2. 点击刷新，选择设备。
3. 在右侧输入外号，例如 `esp32-office`。
4. 点击保存外号。
5. 首次保存时会出现系统权限提示。允许后，工具会写入规则并重新加载 `udev`。
6. 之后可以在终端或支持自定义设备路径的软件里使用 `/dev/esp32-office`。

```bash
esptool --port /dev/esp32-office flash_id
```

## 设备没有序列号时

工具会使用物理 USB 路径作为匹配条件。此时外号会跟随主机上的那个 USB 插口。把设备换到另一个插口后，需要重新保存一次外号。

多个完全相同、没有序列号的设备无法仅凭 VID 和 PID 区分。工具不会在这种情况下自动创建容易指向错误设备的规则。

## 规则文件

工具只管理自己的规则文件：

```text
/etc/udev/rules.d/99-serial-alias-manager.rules
```

手动创建的其他 `udev` 规则不会被修改。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

## 许可证

MIT License
