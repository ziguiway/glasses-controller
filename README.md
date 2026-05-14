# glasses-controller

面向团队的眼镜控制库：统一封装 **串口命令（/dev/ttyHS1）**、**ADB 命令**、**AT 命令（/vendor/bin/at_command）**。

类职责划分：

| 类 | 职责 |
| --- | --- |
| **`MarsTtySerialTool`** | 小核：`picocom`、串口日志、`send_tty_*`、业务串口封装 |
| **`MarsAdbTool`** | 大核：`adb shell/pull/push`、拉日志、相机、OTA 辅助、**AT** 等 |
| **`MarsGlassesTools`** | 同一 `device_id` 下 **共用** 一个 `MarsAdbTool`，并注入到 `tty`（`tty.adb is adb`） |

你可以用它来：

- 推送并启动 `picocom`，持续抓取小核日志到本地文件
- 通过串口发送小核指令（佩戴检测、配对解绑、录音、AR1、uorb_injector 事件等）
- 通过 ADB 执行常用运维/排障命令（拉日志、getprop、重启、相机服务等）
- 通过 AT 命令修改蓝牙地址/名称并校验

---

## 10 秒上手

**只要串口侧**（内部会自建 `MarsAdbTool` 用于 push `picocom`；大核操作请用 `t.adb` 或单独 `MarsAdbTool`）：

```python
from glasses_controller import MarsTtySerialTool, ButtonEvent, TouchpadEvent

t = MarsTtySerialTool(device_id="YOUR_DEVICE_ID")
t.start_log(log_path=r"D:\log")

t.set_wear_detection_enabled(True)
t.send_btn_event(ButtonEvent.CLICK)
t.send_tp_event(TouchpadEvent.SINGLE_FINGER_CLICK)

# 大核 ADB/AT：t.adb.xxx(...)
t.adb.pull_rnlog(local_dir=r"D:\rnlog")

t.stop_log()
```

**串口 + ADB 各用一类、且共用同一 adb 实例**（推荐脚本里同时调 tty 与运维命令时）：

```python
from glasses_controller import MarsGlassesTools, ButtonEvent

g = MarsGlassesTools(device_id="YOUR_DEVICE_ID")
g.tty.start_log(log_path=r"D:\log")
g.adb.pull_android_logs(local_dir=r"D:\logs")
g.tty.send_btn_event(ButtonEvent.CLICK)
g.tty.stop_log()
```

---

## 更多示例

### 只操作大核（不启动 picocom / 不抓串口）

适合仅需 `adb pull`、属性、相机、AT 产测的场景：

```python
from glasses_controller import MarsAdbTool

adb = MarsAdbTool(device_id="YOUR_DEVICE_ID")

adb.adb_root()
print("fingerprint:", adb.getprop_fingerprint())
print("SN:", adb.getprop_sn())

rc, out, err = adb.adb_shell("getprop ro.build.version.release")
print("Android:", out.strip() if rc == 0 else err)

adb.camera_take_photo()
adb.pull_android_logs(local_dir=r"D:\mercury_logs")
```

### 日志里出现关键字时回调（Watcher）

```python
from glasses_controller import MarsTtySerialTool

def on_panic(line: str) -> None:
    print("捕获可疑行:", line[:200])

t = MarsTtySerialTool(device_id="YOUR_DEVICE_ID")
t.start_log(log_path=r"D:\log")
t.register_watcher("panic", on_panic)
t.register_watcher(["assert", "fault"], lambda ln: print("关键字命中:", ln[:120]))

# … 正常运行测试 …

t.unregister_watcher("panic")
t.clear_watcher()
t.stop_log()
```

### 发送原始串口命令，并读内存里的最近日志

```python
import time
from glasses_controller import MarsTtySerialTool

t = MarsTtySerialTool(device_id="YOUR_DEVICE_ID")
t.start_log(log_path=r"D:\log")

ok = t.send_tty_command("launcher wear_switch 1")
time.sleep(0.5)
snippet = t.read_log()
print("ok=", ok, "recent log chars=", len(snippet))
t.clear_log_cache()
t.stop_log()
```

### AT：改蓝牙名称 / 地址（产测）

```python
from glasses_controller import MarsAdbTool

adb = MarsAdbTool(device_id="YOUR_DEVICE_ID")
adb.adb_root()

adb.at_set_bt_name("MyGlasses")
adb.at_set_bt_address("11:22:33:44:55:66")  # 第二参数省略则与第一地址相同
adb.at_get_bt_info()
```

### 排障：一次性拉多类日志

```python
from glasses_controller import MarsGlassesTools

g = MarsGlassesTools(device_id="YOUR_DEVICE_ID")
out = r"D:\bugreport"

g.adb.pull_android_logs(local_dir=f"{out}\\mercury")
g.adb.pull_smallcore_ota_logs(local_dir=f"{out}\\rayneo_update_engine")
g.adb.pull_rnlog(local_dir=f"{out}\\rnlog")
```

### 自定义 `adb shell` 与文件传输

```python
from glasses_controller import MarsAdbTool

adb = MarsAdbTool(device_id="YOUR_DEVICE_ID")

rc, stdout, stderr = adb.adb_shell("ls -la /data/local/tmp", timeout=15)
print(rc, stdout[:500] if stdout else stderr)

adb.adb_pull("/sdcard/Download/note.txt", r"D:\note.txt")
adb.adb_push(r"D:\payload.bin", "/data/local/tmp/payload.bin")
```

### OTA / 重启小核（会改变设备状态，请确认后再执行）

```python
from glasses_controller import MarsAdbTool

adb = MarsAdbTool(device_id="YOUR_DEVICE_ID")
# adb.update_force()
# adb.restart_nutxx()
# adb.adb_reboot()
```

### 指定本机 `picocom` 路径

环境变量（全局）或构造参数（单实例）任选其一：

```python
import os
from glasses_controller import MarsTtySerialTool

os.environ["PICOCOM_LOCAL_FILE"] = r"C:\tools\picocom.exe"

t = MarsTtySerialTool(
    device_id="YOUR_DEVICE_ID",
    local_picocom_file=r"D:\sdk\picocom",  # 显式覆盖时以此为准
)
```

---

## 安装

### 环境要求

- Python：**3.8+**
- `adb` 已加入 `PATH`（Android Platform Tools）
- `adb devices` 能看到目标设备 `device_id`

### 团队分发（推荐）

在仓库根目录构建并安装 wheel：

```bash
python -m pip install --upgrade build
python -m build
pip install dist/*.whl
```

### 本地开发（可编辑安装）

```bash
pip install -e .
```

---

## 核心概念（很重要）

| 类型 | 作用 | 典型形态 |
| --- | --- | --- |
| **串口命令** | 控制**小核 RTOS**（佩戴、配对、lvgl、uorb 等），经 `/dev/ttyHS1` 写入 | `echo "<cmd>" > /dev/ttyHS1`（`send_tty_command` 及封装） |
| **ADB 命令** | 操作**大核 Android**（拉日志、getprop、相机、重启、推 WiFi 配置等） | `adb shell` / `pull` / `push` / `reboot` |
| **AT 命令** | 在设备上通过 **at_command** 改蓝牙地址/名称等产测类操作 | `cd /vendor/bin && ./at_command -c <payload>` |

### `send_tty_command()` 是否需要先 `start_log()`？

**作用**：`send_tty_command` 不仅下发命令，还会根据**串口日志里是否回显该命令**判断 `True/False`。  
因此 **建议先 `start_log()`** 再发串口命令；否则常返回 `False`（命令可能已下发但无法从日志侧确认）。

---

## 对外导出 API

```python
from glasses_controller import (
    MarsTtySerialTool,
    MarsAdbTool,
    MarsGlassesTools,
    ButtonEvent,
    TouchpadEvent,
)
```

| 名称 | 作用 |
| --- | --- |
| `MarsTtySerialTool` | **小核串口**：`picocom`、日志、Watcher、`send_tty_*` 及串口业务封装；属性 **`adb`** 指向同设备的 `MarsAdbTool` |
| `MarsAdbTool` | **大核 ADB + AT**：`adb_*`、拉日志、相机、`update_force`、`pull_rnlog`、`at_*` 等 |
| `MarsGlassesTools` | **组合入口**：`adb` + `tty`，两者共享同一 `MarsAdbTool` 实例 |
| `ButtonEvent` | 描述**物理按键模拟**要发哪一种事件（单击/双击/长按等），供 `send_btn_event` 使用 |
| `TouchpadEvent` | 描述**触控板手势模拟**要发哪一种事件，供 `send_tp_event` 使用 |

---

## `MarsTtySerialTool`（接口表格）

### 1) 构造函数

| 参数 | 作用 | 类型 / 取值 |
| --- | --- | --- |
| `device_id` | 指定要操作的设备，对应 `adb -s <id>` | `str`，与 `adb devices` 中序列号一致 |
| `local_picocom_file` | 指定本机 `picocom` 二进制路径，用于 `adb push` 到眼镜 | 可选 `str`；不传时自动查找：`PICOCOM_LOCAL_FILE` → `PATH` → wheel 内置 → 包内 `bin/picocom` |

---

### 2) 日志抓取（picocom）

| 方法 | 作用 | 返回值 | 备注 |
| --- | --- | --- | --- |
| `start_log(log_path)` | **开始**持续抓取小核串口日志并落盘；同时后台读 stdout 供 `send_tty_command` 回显判断 | `None` | 会 push `picocom`、写 `nuttx.log` / `crash.log` / `disconnection.log` |
| `stop_log()` | **停止**抓日志并结束设备侧 `picocom` 进程 | `None` | — |
| `read_log()` | 从内存环形缓冲**取出最近一批**业务日志（不落盘副本） | `str` | 适合脚本里临时分析 |
| `clear_log_cache()` | **清空** `read_log` 用的内存缓存 | `None` | — |

---

### 3) Watcher（关键词回调）

| 方法 | 作用 | 说明 |
| --- | --- | --- |
| `register_watcher(keyword, watcher)` | 当日志行**包含某关键词**时，自动调用你的回调做告警/自动化 | `keyword` 可为 `str` 或 `list[str]`；`watcher(line)` 入参为整行日志 |
| `unregister_watcher(keyword)` | 取消已注册的某个关键词监听 | — |
| `clear_watcher()` | 清空所有关键词监听 | — |

---

### 4) 串口（/dev/ttyHS1）

#### 通用与 UI

| 方法 | 作用 | 返回值 | 下发命令（摘要） |
| --- | --- | --- | --- |
| `send_tty_command(command)` | 向小核串口 **写入任意一行命令**（最通用入口） | `bool` | `echo "<command>" > /dev/ttyHS1`；**建议先** `start_log()` |
| `send_btn_event(btn_event)` | **模拟物理按键**（拍照/录像等由固件定义） | `bool` | `lvgl btn_send <value>` |
| `send_tp_event(tp_event)` | **模拟触控板手势** | `bool` | `lvgl tp_gesture_send <value>` |
| `memdump()` | 触发小核 **内存 dump**（具体行为以固件为准） | `bool` | `memdump` |

#### 业务封装

| 方法 | 作用 | 返回值 | 下发命令（摘要） |
| --- | --- | --- | --- |
| `set_wear_detection_enabled(enabled)` | **开关佩戴检测** | `bool` | `launcher wear_switch 1/0` |
| `open_wear_switch()` / `close_wear_switch()` | 同上，显式开/关 | `bool` | 同上 |
| `remove_bond()` | **眼镜解除蓝牙配对** | `bool` | `rnl rmbond 1` |
| `set_ap_perf_mode()` | **小核提频**，降低因深度休眠导致串口指令失败的概率 | `None` | 多次 `sysfreq set 24 19` |
| `set_mtest_log_enabled(enabled)` | **打开/关闭**小核侧日志打印开关 | `bool` | `rntests log 1/0`（函数名历史兼容） |
| `start_avd()` | **打开 AVD**（广播相关） | `bool` | `rnl startadv` |
| `set_bt_name(bt_name)` | **通过串口侧**修改蓝牙名称 | `bool` | `rnl setname <name>` |
| `factory_cmds()` | **进入工厂模式**指令 | `bool` | `factory_cmds` |
| `get_version()` | **查看小核/内核版本串**（以实际输出为准） | `bool` | `cat /proc/version` |
| `syslog_compress()` | **压缩小核 syslog**（默认约 10MB 缓存等，以固件为准） | `bool` | `launcher syslog_compress` |
| `cwr_report()` | **查询电量/相关报告**（以固件输出为准） | `bool` | `rntests cw report` |
| `start_recorder()` / `stop_recorder()` | **开始/停止**眼镜侧录音 | `bool` | `recorder start` / `recorder stop` |
| `set_hall_enabled(enabled)` | **右镜腿折叠/展开**（霍尔开关模拟） | `bool` | `uorb_injector hall 1/0` |
| `set_cap_pressed(pressed)` | **佩戴/取下**电容事件模拟 | `bool` | `uorb_injector cap ...` |
| `set_ar1_enabled(enabled)` | **开/关 AR1** 电源相关 | `bool` | `rntests pm ar1 on/off` |

> **强制 OTA / 重启小核 / 拉 rnlog** 等走大核 ADB 的能力在 **`MarsAdbTool`** 上：`update_force()`、`restart_nutxx()`、`pull_rnlog(...)`。单独用 `MarsTtySerialTool` 时可通过 **`tty.adb`** 调用。

#### 依赖日志回显的解析

| 方法 | 作用 | 返回值 | 说明 |
| --- | --- | --- | --- |
| `get_total_mem_cost()` | **读取整机内存占用**（依赖串口日志里能抓到 meminfo 输出） | `float`（MB） | 失败为 `-1` |
| `get_cpu_usage()` | **读取整机 CPU 占用**（依赖串口日志里能抓到 cpuload 输出） | `float`（%） | 失败为 `-1` |

---

### 5) `MarsAdbTool`：ADB（不依赖串口）

构造：`MarsAdbTool(device_id)`，或与 `MarsTtySerialTool` / `MarsGlassesTools` **共用同一实例**（避免重复、状态一致）。

#### Root / 连接辅助（picocom 初始化也会用）

| 方法 | 作用 |
| --- | --- |
| `check_root_status()` | 当前是否已 root adb |
| `wait_device_reconnect(max_wait=30)` | 等待设备重连 |
| `enable_root()` | 尝试开启 root（含等待重连） |

#### 通用

| 方法 | 作用 | 返回值 |
| --- | --- | --- |
| `adb_root()` | 获取 **root adb**，便于访问 `/data`、`remount` 等 | `bool` |
| `adb_remount()` | **重新挂载**分区为可写（配合 push 系统文件） | `bool` |
| `adb_shell(shell_cmd)` | 执行**任意** `adb shell` 一行命令，并取回输出 | `(rc, stdout, stderr)` |
| `adb_pull(remote, local)` | 从设备 **拉文件/目录**到本机 | `bool` |
| `adb_push(local, remote)` | 从本机 **推文件**到设备 | `bool` |
| `adb_reboot(mode=None)` | **重启**设备；`mode="edl"` 进入 **9008/EDL** 刷机模式 | `bool` |

#### 业务封装

| 方法 | 作用 | 返回值 | 备注 |
| --- | --- | --- | --- |
| `update_force()` | **强制 OTA 升级流程** | `bool` | `rayneo_update_engine_client --update --force` |
| `restart_nutxx()` | **重启小核** | `None` | `rayneo_update_engine_client reset` |
| `pull_rnlog(local_dir, device_dir=...)` | 把眼镜上**已生成的小核日志目录**拉到电脑 | `bool` | `adb pull`；默认 besoperator 下 `rnlog` |
| `fix_flash_fail_ar1_power_coordinator()` | 小核刷机异常时 **卸载 ar1 电源协调模块** 尝试恢复 | `bool` | `rmmod ar1_power_coordinator` |
| `get_ar1_sleep_disabled()` | **查看 AR1 是否允许休眠**（读内核节点） | `str` | 读 `sleep_disabled` |
| `getprop_fingerprint()` | **获取版本指纹**（用于区分 ROM/构建） | `str` | grep `ro.vendor.build.fingerprint` |
| `getprop_sn()` | **读取序列号 SN** | `str` | `ro.boot.wifi_tablet_sn` |
| `getprop_cu()` | **读取 CU 相关属性** | `str` | `ro.boot.cu` |
| `pull_android_logs(local_dir)` | 拉 **Mercury 默认 log 目录**（含 default.log 等） | `bool` | 默认 `cn.rayneo.mercury` 下 `files/logs` |
| `pull_smallcore_ota_logs(local_dir)` | 从 **大核路径**拉小核 OTA/升级相关日志 | `bool` | `/data/vendor/rayneo_update_engine` |
| `camera_take_photo()` | **触发系统相机拍照**（QuickShot） | `bool` | `am startservice` capture |
| `camera_start_record()` | **触发开始录像** | `bool` | `am startservice` record |
| `camera_continuous_capture(number=5)` | **连拍** | `bool` | 可改张数 |
| `enable_24g_wifi(local_wcnss_cfg_path)` | 用本地 **WCNSS_qcom_cfg.ini** 覆盖后重启，打开 **2.4G WiFi** | `bool` | root+remount+push+reboot |

---

### 6) `MarsAdbTool`：AT（/vendor/bin/at_command）

| 方法 | 作用 | 返回值 | 下发内容（摘要） |
| --- | --- | --- | --- |
| `at_command(payload, workdir="/vendor/bin")` | **通用 AT**：在设备上执行 `./at_command -c ...` | `bool` | `cd` 到目录后执行 |
| `at_set_bt_address(addr1, addr2=None)` | **写入蓝牙 MAC**（两地址可相同） | `bool` | `SCI,<addr1>,<addr2>` |
| `at_get_bt_info()` | **查询/校验**蓝牙信息是否写入成功 | `bool` | `RCI` |
| `at_set_bt_name(name)` | **通过 AT 修改蓝牙名称**（与串口 `rnl setname` 场景不同） | `bool` | `SBTN,<name>` |

---

## `picocom` 说明

| 项 | 作用 | 说明 |
| --- | --- | --- |
| 设备路径 | 指定眼镜上 **picocom 可执行文件**存放位置，供 `adb shell ... picocom /dev/ttyHS1` 使用 | 默认 `/data/local/tmp/picocom` |
| 本地来源 | 指定 **电脑侧**用哪个 `picocom` 去 push | wheel 内置；或 `PICOCOM_LOCAL_FILE`、构造参数 `local_picocom_file` |

---

## 常见问题 / 排障

| 现象 | 建议 |
| --- | --- |
| `picocom` 推送或执行失败 | 确认 `adb root` 是否可用；`/data/local/tmp` 可写；二进制架构与设备一致 |
| 串口方法返回 `False` | 先 `start_log()`；`send_tty_command` 依赖日志回显判定成功 |

