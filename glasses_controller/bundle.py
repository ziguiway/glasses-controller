"""
同一 `device_id` 下共用一套 `MarsAdbTool` 实例，避免重复创建。
"""

from __future__ import annotations

from .adb_tool import MarsAdbTool
from .mars_serial_tool import MarsTtySerialTool


class MarsGlassesTools:
    """组合：小核串口 `tty` + 大核 ADB/AT `adb`。"""

    def __init__(self, device_id: str, local_picocom_file: str | None = None):
        self.device_id = device_id
        self.adb = MarsAdbTool(device_id)
        self.tty = MarsTtySerialTool(device_id, local_picocom_file, adb=self.adb)
