"""
大核 Android：ADB 与 AT（经 adb shell）命令封装。
"""

from __future__ import annotations

import logging
import platform
import subprocess
import time

CREATE_NO_WINDOW = subprocess.CREATE_NO_WINDOW if platform.system() == "Windows" else 0


class MarsAdbTool:
    """通过 adb 操作眼镜大核；AT 命令在设备上经 `adb shell` 执行。"""

    def __init__(self, device_id: str):
        self.device_id = device_id

    # ----- 内部：与 picocom 推送共用的 root 流程 -----

    def check_root_status(self) -> bool:
        try:
            cmd = ["adb", "-s", self.device_id, "shell", "id"]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=10,
                creationflags=CREATE_NO_WINDOW,
            )
            if result.returncode == 0:
                output = result.stdout.strip()
                if "uid=0" in output or "root" in output.lower():
                    return True
            return False
        except Exception as e:
            logging.error(f"检查root状态失败: {str(e)}")
            return False

    def wait_device_reconnect(self, max_wait: int = 30) -> bool:
        logging.info(f"等待设备 {self.device_id} 重新连接...")
        start_time = time.time()
        while time.time() - start_time < max_wait:
            try:
                cmd = ["adb", "devices"]
                result = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=10,
                    creationflags=CREATE_NO_WINDOW,
                )
                if result.returncode == 0 and self.device_id in result.stdout:
                    for line in result.stdout.split("\n"):
                        if self.device_id in line and "device" in line:
                            logging.info(f"设备 {self.device_id} 已重新连接")
                            return True
            except Exception:
                pass
            time.sleep(1)
        logging.error(f"等待超时，设备{self.device_id}可能未重新连接")
        return False

    def enable_root(self) -> bool:
        try:
            logging.info("正在尝试获取root权限...")
            cmd = ["adb", "-s", self.device_id, "root"]
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
            )
            output = result.stdout.strip() + result.stderr.strip()
            if "adbd is already running as root" in output.lower():
                logging.info("设备已处于root状态")
                return True
            if "restarting adbd as root" in output.lower() or "restarting adbd" in output.lower():
                logging.info("正在重启adbd为root模式，等待设备重新连接...")
                if self.wait_device_reconnect():
                    time.sleep(2)
                    if self.check_root_status():
                        logging.info("root权限获取成功")
                        return True
                    logging.info("设备已重新连接，但root状态未确认")
                    return False
                return False
            logging.error(f"获取root权限失败: {output}")
            return False
        except Exception as e:
            logging.error(f"执行root命令失败: {str(e)}")
            return False

    # ----- 通用 ADB -----

    def adb_root(self, timeout: int = 15) -> bool:
        cmd = ["adb", "-s", self.device_id, "root"]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode == 0

    def adb_remount(self, timeout: int = 30) -> bool:
        cmd = ["adb", "-s", self.device_id, "remount"]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode == 0

    def adb_shell(self, shell_cmd: str, timeout: int = 30) -> tuple[int, str, str]:
        cmd = ["adb", "-s", self.device_id, "shell", shell_cmd]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode, (result.stdout or ""), (result.stderr or "")

    def adb_pull(self, remote: str, local: str, timeout: int = 300) -> bool:
        cmd = ["adb", "-s", self.device_id, "pull", remote, local]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode == 0

    def adb_push(self, local: str, remote: str, timeout: int = 300) -> bool:
        cmd = ["adb", "-s", self.device_id, "push", local, remote]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode == 0

    def adb_reboot(self, mode: str | None = None, timeout: int = 30) -> bool:
        cmd = ["adb", "-s", self.device_id, "reboot"] + ([mode] if mode else [])
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode == 0

    def update_force(self) -> bool:
        cmd = ["adb", "-s", self.device_id, "shell", "rayneo_update_engine_client", "--update", "--force"]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            creationflags=CREATE_NO_WINDOW,
        )
        return result.returncode == 0

    def restart_nutxx(self) -> None:
        cmd = ["adb", "-s", self.device_id, "shell", "rayneo_update_engine_client", "reset"]
        subprocess.run(cmd, creationflags=CREATE_NO_WINDOW)

    def pull_rnlog(
        self,
        local_dir: str,
        device_dir: str = "/sdcard/Android/data/com.rayneo.besoperator/files/rnlog",
    ) -> bool:
        cmd = ["adb", "-s", self.device_id, "pull", device_dir, local_dir]
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            creationflags=CREATE_NO_WINDOW,
        )
        if result.returncode != 0:
            logging.error(f"pull rnlog 失败: {result.stderr.strip() if result.stderr else result.stdout.strip()}")
        return result.returncode == 0

    def fix_flash_fail_ar1_power_coordinator(self) -> bool:
        rc, _, _ = self.adb_shell("rmmod ar1_power_coordinator", timeout=30)
        return rc == 0

    def get_ar1_sleep_disabled(self) -> str:
        rc, out, err = self.adb_shell("cat /sys/devices/system/cpu/qcom_lpm/parameters/sleep_disabled", timeout=10)
        if rc != 0:
            raise RuntimeError(err.strip() or out.strip() or "读取 sleep_disabled 失败")
        return out.strip()

    def getprop_fingerprint(self) -> str:
        rc, out, err = self.adb_shell("getprop | grep ro.vendor.build.fingerprint", timeout=10)
        if rc != 0:
            raise RuntimeError(err.strip() or out.strip() or "获取 fingerprint 失败")
        return out.strip()

    def getprop_sn(self) -> str:
        rc, out, err = self.adb_shell("getprop ro.boot.wifi_tablet_sn", timeout=10)
        if rc != 0:
            raise RuntimeError(err.strip() or out.strip() or "获取 SN 失败")
        return out.strip()

    def getprop_cu(self) -> str:
        rc, out, err = self.adb_shell("getprop ro.boot.cu", timeout=10)
        if rc != 0:
            raise RuntimeError(err.strip() or out.strip() or "获取 CU 失败")
        return out.strip()

    def pull_android_logs(self, local_dir: str, remote_dir: str = "/sdcard/Android/data/cn.rayneo.mercury/files/logs") -> bool:
        return self.adb_pull(remote_dir, local_dir, timeout=300)

    def pull_smallcore_ota_logs(self, local_dir: str, remote_dir: str = "/data/vendor/rayneo_update_engine") -> bool:
        return self.adb_pull(remote_dir, local_dir, timeout=300)

    def camera_take_photo(self) -> bool:
        cmd = (
            "am startservice -n com.leiniao.camera/com.android.camera.quickshot.QuickShotService "
            "-a com.leiniao.camera.action.BUTTON_CAPTURE "
            "--es com.leiniao.camera.action.extra.BUTTON_CAPTURE_EVENT capture"
        )
        rc, _, _ = self.adb_shell(cmd, timeout=20)
        return rc == 0

    def camera_start_record(self) -> bool:
        cmd = (
            "am startservice -n com.leiniao.camera/com.android.camera.quickshot.QuickShotService "
            "-a com.leiniao.camera.action.BUTTON_CAPTURE "
            "--es com.leiniao.camera.action.extra.BUTTON_CAPTURE_EVENT record"
        )
        rc, _, _ = self.adb_shell(cmd, timeout=20)
        return rc == 0

    def camera_continuous_capture(self, number: int = 5) -> bool:
        cmd = (
            "am startservice -n com.leiniao.camera/com.android.camera.quickshot.QuickShotService "
            "-a com.leiniao.camera.action.BUTTON_CAPTURE "
            "--es com.leiniao.camera.action.extra.BUTTON_CAPTURE_EVENT continuous_capture "
            f"--ei com.leiniao.camera.action.extra.BUTTON_CS_NUMBER {int(number)}"
        )
        rc, _, _ = self.adb_shell(cmd, timeout=20)
        return rc == 0

    def enable_24g_wifi(self, local_wcnss_cfg_path: str, remote_path: str = "/vendor/etc/wifi/kiwi_v2/WCNSS_qcom_cfg.ini") -> bool:
        if not self.adb_root():
            return False
        if not self.adb_remount():
            return False
        if not self.adb_push(local_wcnss_cfg_path, remote_path):
            return False
        return self.adb_reboot()

    def at_command(self, payload: str, workdir: str = "/vendor/bin", timeout: int = 30) -> bool:
        payload = (payload or "").strip()
        if not payload:
            raise ValueError("payload 不能为空")
        shell_cmd = f"cd {workdir} && ./at_command -c {payload}"
        rc, _, _ = self.adb_shell(shell_cmd, timeout=timeout)
        return rc == 0

    def at_set_bt_address(self, addr1: str, addr2: str | None = None) -> bool:
        addr1 = (addr1 or "").strip()
        addr2 = (addr2 or addr1).strip()
        if not addr1 or not addr2:
            raise ValueError("addr1/addr2 不能为空")
        return self.at_command(f"SCI,{addr1},{addr2}", timeout=60)

    def at_get_bt_info(self) -> bool:
        return self.at_command("RCI", timeout=30)

    def at_set_bt_name(self, name: str) -> bool:
        name = (name or "").strip()
        if not name:
            raise ValueError("name 不能为空")
        return self.at_command(f"SBTN,{name}", timeout=30)
