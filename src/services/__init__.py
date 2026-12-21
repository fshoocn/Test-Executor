"""业务逻辑层：与界面无关的纯逻辑，方便单独测试。

按业务域划分为子包：common（基础通用）、scripts（脚本管理）、canoe（CANoe）、
tasks（任务）、plans（计划）、run（运行管理）、notify（通知）。
"""

import sys
from pathlib import Path

# 内置 py-canoe（src/_vendor/py_canoe），排在 site-packages 之前，保证各台架使用同一版本。
VENDOR_DIR = str(Path(__file__).resolve().parents[1] / "_vendor")
if VENDOR_DIR not in sys.path:
    sys.path.insert(0, VENDOR_DIR)
