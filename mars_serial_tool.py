"""
Backward-compatible entrypoint.

推荐：

    from glasses_controller import MarsTtySerialTool, MarsAdbTool, MarsGlassesTools
"""

from glasses_controller.adb_tool import MarsAdbTool
from glasses_controller.bundle import MarsGlassesTools
from glasses_controller.mars_serial_tool import *  # noqa: F403
