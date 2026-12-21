"""台架 CANoe 自检入口：在项目根目录执行 ``uv run python scripts/canoe_selfcheck.py``。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from services.canoe.canoe_selfcheck import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
