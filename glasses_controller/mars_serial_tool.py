import builtins
import contextlib
from datetime import datetime
import logging
import os
import os.path
import platform
import queue
import re
import shutil
import subprocess
import threading
import time
import tempfile
from collections import deque
from enum import Enum
from logging.handlers import RotatingFileHandler
from subprocess import Popen
from threading import Thread

import backoff
import importlib.resources

from .adb_tool import MarsAdbTool


class ButtonEvent(Enum):
    CLICK = 2
    DOUBLE_CLICK = 3
    TRIPLE_CLICK = 4
    FIVE_CLICK = 5
    HOLD_1S = 6
    HOLD_3S = 7
    HOLD_8S = 8


class TouchpadEvent(Enum):
    SINGLE_FINGER_CLICK = 1
    SINGLE_FINGER_DOUBLE_CLICK = 2
    SINGLE_FINGER_TRIPLE_CLICK = 3
    SINGLE_FINGER_LONG_PRESS = 4
    SINGLE_FINGER_LEFT_SLIP = 5
    SINGLE_FINGER_RIGHT_SLIP = 6
    TWO_FINGER_CLICK = 7
    TWO_FINGER_DOUBLE_CLICK = 8
    TWO_FINGER_LONG_PRESS = 9
    TWO_FINGER_LEFT_SLIP = 10
    TWO_FINGER_RIGHT_SLIP = 11
    FINGER_PRESS = 13
    SLIDE = 14


# Windows平台下的subprocess标志，用于隐藏控制台窗口
CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0

CRASH_KEYWORDS = [
    "STACK bthost_crash",
    "host rx acl overflow",
    "Got panic msg",
    "do_spp_write write to stack failed",
    "malloc buf fail",
    "dump_assert_info",
]
DISCONNECTION_KEYWORD = "CONNECTION_STATE_DISCONNECTED"
REBOOT_KEYWORD = "pmu_boot_reason"


# 定义常用的小核串口指令
MEMDUMP_CMD = "memdump"
OPEN_WEAR_SWITCH_CMD = "launcher wear_switch 1"
CLOSE_WEAR_SWITCH_CMD = "launcher wear_switch 0"
REMOVE_BOND_CMD = "rnl rmbond 1"
SET_AP_PERF_MODE = "sysfreq set 24 19"
CAT_MEMINFO_CMD = "cat /proc/meminfo"
CAT_CPUINFO_CMD = "cat /proc/cpuload"
START_RECORDER_CMD = "recorder start"
STOP_RECORDER_CMD = "recorder stop"
SYSLOG_COMPRESS_CMD = "launcher syslog_compress"
# 日志打印开关（以你提供的命令为准）
RNTESTS_LOG_ON_CMD = "rntests log 1"
RNTESTS_LOG_OFF_CMD = "rntests log 0"

# AVD / 蓝牙相关（以你提供的命令为准）
RNL_STARTADV_CMD = "rnl startadv"
RNL_SETNAME_CMD_TEMPLATE = "rnl setname {bt_name}"
FACTORY_CMDS_CMD = "factory_cmds"
CAT_VERSION_CMD = "cat /proc/version"
# 查询电量/报告（以你提供的命令为准）
RNTESTS_CW_REPORT_CMD = "rntests cw report"

# 右镜腿折叠/佩戴取下事件（以你提供的命令为准）
UORB_INJECTOR_HALL_ON_CMD = "uorb_injector hall 1"
UORB_INJECTOR_HALL_OFF_CMD = "uorb_injector hall 0"
UORB_INJECTOR_CAP_WEAR_CMD = "uorb_injector cap 1 0 0 0 0"
UORB_INJECTOR_CAP_TAKEOFF_CMD = "uorb_injector cap 0 0 0 0 0"

# AR1（以你提供的命令为准）
RNTESTS_PM_AR1_ON_CMD = "rntests pm ar1 on"
RNTESTS_PM_AR1_OFF_CMD = "rntests pm ar1 off"

# 定义常用日志匹配正则表达式
TOTAL_MEM_COST_PATTERN = re.compile(
    r"total\s+used\s+free\s+maxused\s+maxfree\s+nused\s+nfree\s+name"
    r"\d+\s+(\d+)\s+\d+\s+\d+\s+\d+\s+\d+\s+\d+\s+Umem"
)
CPU_USAGE_PATTERN = re.compile(r"cat /proc/cpuload([\d.]+)%")
DISCONNECTION_REASON_PATTERN = re.compile(r"reason:(\d+)")


def thread_it(target, *args):
    t = threading.Thread(target=target, args=args)
    t.daemon = True
    t.start()


class FileLogger:
    def __init__(self, logger_name, log_file_path):
        self.logger = logging.getLogger(logger_name)
        self.logger.setLevel(logging.INFO)
        self.logger.propagate = False

        if len(self.logger.handlers) > 0:
            for handler in self.logger.handlers:
                self.logger.removeHandler(handler)

        fh = RotatingFileHandler(filename=log_file_path, maxBytes=50 * 1024 * 1024, backupCount=100, encoding="utf-8")
        fh.setLevel(logging.INFO)
        formatter = logging.Formatter("[%(asctime)s] %(message)s")
        fh.setFormatter(formatter)
        self.logger.addHandler(fh)

    def get_logger(self):
        return self.logger


class LogWriterThread(Thread):
    def __init__(self, log_name: str, log_file_path: str):
        Thread.__init__(self)
        self.is_logging = True
        self.log_queue = queue.Queue()
        self.logger = FileLogger(log_name, log_file_path).get_logger()

    def run(self):
        while self.is_logging:
            if self.log_queue.qsize() > 0:
                log_list = []
                while self.log_queue.qsize() > 0:
                    log_data = self.log_queue.get_nowait()
                    log_list.append(log_data)
                logs = "".join(log_list)
                logs.splitlines()
                for line in logs.splitlines():
                    self.logger.info(line)

    def stop_log(self):
        self.is_logging = False
        self.logger = None

    def put_log_data(self, data):
        self.log_queue.put_nowait(data)


class MarsTtySerialTool:
    """
    封装小核TROS系统串口挂载android系统tty串口日志读取并保存本地，以及串口日志通用异常监控，比如CRASH
    """

    def __init__(self, device_id, local_picocom_file=None, adb: MarsAdbTool | None = None):
        self.read_sleep_time = 0.1
        self.device_id = device_id
        self._adb = adb if adb is not None else MarsAdbTool(device_id)
        self.serial_file_path = "/dev/ttyHS1"
        self.picocom_file_path = "/data/local/tmp/picocom"
        self.local_picocom_file = local_picocom_file or self._default_local_picocom_file()
        self.picocom_process: Popen = None
        self.log_queue_for_data = deque(maxlen=10000)
        self.log_queue_for_watcher = queue.Queue()
        self.log_queue_for_writer = queue.Queue()
        self.log_queue_for_business = deque(maxlen=10000)
        self.log_queue_for_cmd = deque(maxlen=10000)
        self.log_queue_for_error = queue.Queue()
        self.is_logging = False
        self._watchers = {}

    @property
    def adb(self) -> MarsAdbTool:
        """与当前 `device_id` 绑定的 `MarsAdbTool`（push picocom、root 等内部也走此实例）。"""
        return self._adb

    def _default_local_picocom_file(self) -> str:
        override = os.environ.get("PICOCOM_LOCAL_FILE")
        if override:
            return override

        # 1) If user has picocom in PATH, use it (best for pip installs).
        found = shutil.which("picocom")
        if found:
            return found

        # 2) Try packaged binary resource (wheel install use-case).
        packaged = self._extract_packaged_picocom_if_present()
        if packaged:
            return packaged

        # 3) Fallback to a `picocom` file next to this module (source checkout use-case).
        here = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(here, "picocom")

    def _extract_packaged_picocom_if_present(self) -> str | None:
        """
        If `glasses_controller/bin/picocom` is present as a package resource,
        extract it to a temporary file and return the path.

        The extracted file is reused within the current process.
        """
        # Cache per instance/process to avoid re-extracting.
        cached = getattr(self, "_packaged_picocom_tmp", None)
        if cached and os.path.exists(cached):
            return cached

        try:
            resource = importlib.resources.files("glasses_controller").joinpath("bin/picocom")
            with importlib.resources.as_file(resource) as p:
                if not p.exists():
                    return None
                # `as_file()` may point into a zip; copy to a stable temp path.
                fd, tmp_path = tempfile.mkstemp(prefix="glasses_controller_picocom_", suffix="")
                os.close(fd)
                shutil.copy2(str(p), tmp_path)
                self._packaged_picocom_tmp = tmp_path
                return tmp_path
        except Exception:
            return None

    def _keep_stdin_alive(self):
        try:
            if self.picocom_process and self.picocom_process.stdin:
                while self.picocom_process and self.picocom_process.poll() is None:
                    time.sleep(0.1)
        except Exception:
            pass

    def _dump_picocom_error_log(self):
        stream = self.picocom_process.stderr
        error_log_file = os.path.join(self.log_path, "picocom_error.log")
        self.picocom_error_logger = FileLogger("picocom-error", error_log_file).get_logger()
        try:
            for line in iter(stream.readline, ""):
                line = line.strip()
                if len(line) > 0:
                    self.log_queue_for_error.put_nowait(line)
                    self.picocom_error_logger.info(line)
        except Exception as e:
            self.picocom_error_logger.error(f"[读取错误] {str(e)}")
        finally:
            stream.close()

    def _read_picocom_log(self):
        stream = self.picocom_process.stdout
        try:
            for line in iter(stream.readline, ""):
                if line:
                    line = line.strip()
                    if len(line) > 0:
                        now_str = datetime.now().strftime("[%Y-%m-%d %H:%M:%S]")
                        line_with_time = f"{now_str} {line}"
                        self.log_queue_for_business.append(line)
                        self.log_queue_for_data.append(line)
                        self.log_queue_for_cmd.append(line)
                        self.log_queue_for_watcher.put_nowait(line)
                        self.log_queue_for_writer.put_nowait(line_with_time)
        except Exception as e:
            logging.error(f"[读取错误] {str(e)}")
        finally:
            stream.close()

    def _write_picocom_log(self):
        nuttx_log_file = os.path.join(self.log_path, "nuttx.log")
        self.nuttx_logger = FileLogger("nuttx", nuttx_log_file).get_logger()
        while self.is_logging:
            if self.log_queue_for_writer.qsize() > 0:
                log_2_write = []
                while self.log_queue_for_writer.qsize() > 0:
                    log_2_write.append(self.log_queue_for_writer.get_nowait())
                logs = "\n".join(log_2_write)
                self.nuttx_logger.info(logs)
            time.sleep(1)

    def _watch_picocom_log(self):
        crash_log_file = os.path.join(self.log_path, "crash.log")
        disconnection_log_file = os.path.join(self.log_path, "disconnection.log")
        self.crash_logger = FileLogger("nuttx-crash", crash_log_file).get_logger()
        self.disconnection_logger = FileLogger("nuttx-disconnection", disconnection_log_file).get_logger()
        while self.is_logging:
            if self.log_queue_for_watcher.qsize() > 0:
                log = self.log_queue_for_watcher.get_nowait()
                if any(key in log for key in CRASH_KEYWORDS):
                    self.crash_logger.info(f"nuttx crashed: {log}")
                if REBOOT_KEYWORD in log:
                    self.crash_logger.info(f"nuttx rebooted: {log}\r\n\r\n")
                    self.set_ap_perf_mode()
                if DISCONNECTION_KEYWORD in log:
                    disconnection_reason = log.split("reason:")[-1].strip()
                    if disconnection_reason != "19" and disconnection_reason != "22":
                        self.disconnection_logger.info(f"bt disconnected: {log}\r\n")
                if len(self._watchers) > 0:
                    for keyword, watcher in self._watchers.items():
                        if keyword in log:
                            thread_it(watcher, log)

    def _start_picocom(self):
        cmd = ["adb", "-s", self.device_id, "shell", self.picocom_file_path, self.serial_file_path]
        self.picocom_process = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            creationflags=CREATE_NO_WINDOW,
            errors="replace",
            bufsize=1,
            universal_newlines=True,
        )
        logging.info(f"picocom 进程PID={self.picocom_process.pid}")

        is_start_picocom_success = False
        try:
            self.picocom_process.wait(0.5)
        except subprocess.TimeoutExpired:
            is_start_picocom_success = True
            logging.info("picocom读取串口日志进程启动成功")
        if not is_start_picocom_success:
            logging.error("picocom读取串口日志进程启动失败，原因如下")
            logging.error(self.picocom_process.stderr.read().strip())
            raise RuntimeError("picocom读取串口日志进程启动失败")

        thread_it(self._read_picocom_log)
        thread_it(target=self._watch_picocom_log)
        thread_it(target=self._write_picocom_log)

    def _stop_picocom(self):
        if not self.picocom_process:
            logging.info("picocom进程未运行，无需停止")
            return

        try:
            logging.info("正在停止picocom日志输出...")

            if self.picocom_process and self.picocom_process.stdin:
                with contextlib.suppress(builtins.BaseException):
                    self.picocom_process.stdin.close()

            try:
                self.picocom_process.wait(timeout=2)
                logging.info("picocom进程已停止")
            except subprocess.TimeoutExpired:
                logging.info("等待超时，尝试终止进程...")
                try:
                    self.picocom_process.terminate()
                    self.picocom_process.wait(timeout=2)
                    logging.info("picocom进程已停止")
                except subprocess.TimeoutExpired:
                    logging.info("正常终止失败，强制结束进程...")
                    self.picocom_process.kill()
                    self.picocom_process.wait()
                    logging.info("picocom进程已强制停止")

            self.picocom_process = None
            logging.info("小核系统日志已停止")

        except Exception as e:
            logging.error(f"停止picocom时出错: {str(e)}")
            self.picocom_process = None

    def _check_root_status(self):
        return self._adb.check_root_status()

    def _wait_device_reconnect(self, max_wait=30):
        return self._adb.wait_device_reconnect(max_wait=max_wait)

    def _enable_root(self):
        return self._adb.enable_root()

    def _init_picocom_env(self):
        """
        初始化picocom执行环境：
        1. 如果没有root先root眼镜
        2. 把本地picocom push到眼镜的/data/local/tmp/picocom
        3. 给picocom加可执行权限
        """
        try:
            if not self.local_picocom_file or not os.path.exists(self.local_picocom_file):
                raise FileNotFoundError(
                    f"本地 picocom 文件不存在: {self.local_picocom_file!r}。"
                    f"请传入 local_picocom_file，或设置环境变量 PICOCOM_LOCAL_FILE，"
                    f"或确保 PATH 中存在可执行文件 picocom。"
                )

            logging.info("检查设备root状态...")
            is_root = self._check_root_status()

            if not is_root:
                logging.info("设备未root，尝试获取root权限...")
                if not self._enable_root():
                    logging.info("无法获取root权限，推送失败")
                    return

            logging.info(f"正在推送文件: {self.local_picocom_file} -> {self.picocom_file_path}")
            if not self._adb.adb_push(self.local_picocom_file, self.picocom_file_path, timeout=60):
                logging.info("推送失败")
                return

            logging.info("文件推送成功")

            logging.info("正在设置可执行权限...")
            rc, _, err = self._adb.adb_shell(f"chmod +x {self.picocom_file_path}", timeout=10)
            if rc != 0:
                logging.info(f"设置权限失败: {err}")
                return

            logging.info("权限设置成功")
            logging.info(f"picocom工具已成功推送到设备 {self.device_id} 的 {self.picocom_file_path}")
            logging.info("-" * 50)

        except subprocess.TimeoutExpired:
            logging.info("操作超时")
        except Exception as e:
            logging.info(f"推送过程出错: {str(e)}")

    def start_log(self, log_path: str):
        self.log_path = log_path
        self._init_picocom_env()
        os.makedirs(log_path, exist_ok=True)
        self.is_logging = True
        self._start_picocom()

    def stop_log(self):
        if self.is_logging:
            self.is_logging = False
            self._stop_picocom()

    def read_log(self):
        tmp_log_list = []
        log = ""
        if len(self.log_queue_for_business) > 0:
            while len(self.log_queue_for_business) > 0:
                d1 = self.log_queue_for_business.popleft()
                tmp_log_list.append(d1)
            log = "\r\n".join(tmp_log_list)
        return log

    def clear_log_cache(self):
        self.log_queue_for_business.clear()

    def register_watcher(self, keyword, watcher):
        if isinstance(keyword, str):
            keyword = [keyword]

        for key in keyword:
            if key in self._watchers:
                logging.info(f"{key} 的监听器已存在，将被覆盖")

            self._watchers[key] = watcher
            logging.info(f"已注册 keyword = {key}")

    def unregister_watcher(self, keyword):
        if keyword in self._watchers:
            del self._watchers[keyword]
        else:
            logging.warning(f"当前没有注册 {keyword} 的监听器")

    def clear_watcher(self):
        self._watchers.clear()

    def _read_data_queue(self):
        resp_all = []
        if len(self.log_queue_for_data) > 0:
            while len(self.log_queue_for_data) > 0:
                d1 = self.log_queue_for_data.popleft()
                resp_all.append(d1)
        return resp_all

    def _clear_data_queue(self):
        self.log_queue_for_data.clear()

    def _clear_cmd_queue(self):
        self.log_queue_for_cmd.clear()

    def _read_cmd_queue(self):
        resp_all = []
        if len(self.log_queue_for_cmd) > 0:
            while len(self.log_queue_for_cmd) > 0:
                d1 = self.log_queue_for_cmd.popleft()
                resp_all.append(d1)
        return "".join(resp_all)

    @backoff.on_predicate(
        backoff.constant,
        interval=1,
        max_tries=5,
    )
    def send_tty_command(self, command) -> bool:
        try:
            escaped = command.replace('"', '\\"')
            shell_cmd = f'echo "{escaped}" > /dev/ttyHS1'
            cmd = ["adb", "-s", self.device_id, "shell", "-t", shell_cmd]
            self._clear_cmd_queue()
            time.sleep(0.1)
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
            if result.returncode != 0:
                err = result.stderr.strip() if result.stderr else "未知错误"
                logging.error(f"发送失败: {err}")
                return False

            time.sleep(0.1)
            if command in self._read_cmd_queue():
                return True

            logging.error(f"在串口输出内容没有命令，发送失败: {command}")
            return False
        except subprocess.TimeoutExpired:
            logging.error("发送超时")
            return False
        except Exception as e:
            logging.error(f"发送出错: {str(e)}")
            return False

    def send_btn_event(self, btn_event: ButtonEvent):
        command = f"lvgl btn_send {btn_event.value}"
        return self.send_tty_command(command)

    def send_tp_event(self, tp_event: TouchpadEvent):
        command = f"lvgl tp_gesture_send {tp_event.value}"
        return self.send_tty_command(command)

    def memdump(self):
        return self.send_tty_command(MEMDUMP_CMD)

    def open_wear_switch(self):
        return self.send_tty_command(OPEN_WEAR_SWITCH_CMD)

    def close_wear_switch(self):
        return self.send_tty_command(CLOSE_WEAR_SWITCH_CMD)

    def remove_bond(self):
        return self.send_tty_command(REMOVE_BOND_CMD)

    def set_ap_perf_mode(self):
        for _ in range(10):
            self.send_tty_command(SET_AP_PERF_MODE)
            time.sleep(0.5)

    def start_recorder(self):
        return self.send_tty_command(START_RECORDER_CMD)

    def stop_recorder(self):
        return self.send_tty_command(STOP_RECORDER_CMD)

    def syslog_compress(self):
        """
        压缩设备侧 syslog（对应表格：launcher syslog_compress）
        """
        return self.send_tty_command(SYSLOG_COMPRESS_CMD)

    def set_mtest_log_enabled(self, enabled: bool):
        """
        打开/关闭日志打印开关（对应：rntests log 1 / rntests log 0）

        备注：为兼容旧 README/旧调用，函数名保留不改；但实际下发命令已切为 rntests。
        """
        return self.send_tty_command(RNTESTS_LOG_ON_CMD if enabled else RNTESTS_LOG_OFF_CMD)

    def start_avd(self):
        """
        打开 AVD（对应：rnl startadv）
        """
        return self.send_tty_command(RNL_STARTADV_CMD)

    def set_bt_name(self, bt_name: str):
        """
        蓝牙改名（对应：rnl setname [bt_name]）
        """
        bt_name = (bt_name or "").strip()
        if not bt_name:
            raise ValueError("bt_name 不能为空")
        return self.send_tty_command(RNL_SETNAME_CMD_TEMPLATE.format(bt_name=bt_name))

    def factory_cmds(self):
        """
        进入工厂指令（对应表格：factory_cmds）
        """
        return self.send_tty_command(FACTORY_CMDS_CMD)

    def get_version(self):
        """
        查看内核版本（对应表格：cat /proc/version）
        """
        return self.send_tty_command(CAT_VERSION_CMD)

    def cwr_report(self):
        """
        查询电量/报告（对应：rntests cw report）
        """
        return self.send_tty_command(RNTESTS_CW_REPORT_CMD)

    def set_hall_enabled(self, enabled: bool):
        """
        右镜腿折叠开关（对应：uorb_injector hall 1 / 0）
        """
        return self.send_tty_command(UORB_INJECTOR_HALL_ON_CMD if enabled else UORB_INJECTOR_HALL_OFF_CMD)

    def set_cap_pressed(self, pressed: bool):
        """
        眼镜佩戴/取下事件（对应：uorb_injector cap ...）

        - pressed=True：佩戴事件
        - pressed=False：取下事件
        """
        return self.send_tty_command(UORB_INJECTOR_CAP_WEAR_CMD if pressed else UORB_INJECTOR_CAP_TAKEOFF_CMD)

    def set_ar1_enabled(self, enabled: bool):
        """
        开/关 AR1（对应：rntests pm ar1 on/off）
        """
        return self.send_tty_command(RNTESTS_PM_AR1_ON_CMD if enabled else RNTESTS_PM_AR1_OFF_CMD)

    def set_wear_detection_enabled(self, enabled: bool):
        """
        开关佩戴检测：

        - enabled=True：launcher wear_switch 1
        - enabled=False：launcher wear_switch 0
        """
        return self.open_wear_switch() if enabled else self.close_wear_switch()

    def get_total_mem_cost(self):
        self._clear_data_queue()
        self.send_tty_command(CAT_MEMINFO_CMD)

        time.sleep(0.5)
        output_contents = self._read_data_queue()
        if len(output_contents) >= 1:
            content = "".join(output_contents)
            result = TOTAL_MEM_COST_PATTERN.search(content)
            if result:
                return int(result.group(1)) / 1024
        return -1

    def get_cpu_usage(self):
        self._clear_data_queue()
        self.send_tty_command(CAT_CPUINFO_CMD)

        time.sleep(0.5)
        output_contents = self._read_data_queue()
        if len(output_contents) >= 1:
            content = "".join(output_contents)
            result = CPU_USAGE_PATTERN.search(content)
            if result:
                return float(result.group(1))
        return -1


class MarsComSerialTool:
    """
    封装小核RTOS系统串口通过条线连接PC串口日志读取并保存本地，以及串口日志通用异常监控，比如CRASH
    """

    def __init__(self, com_name: str):
        self._com_name = com_name

