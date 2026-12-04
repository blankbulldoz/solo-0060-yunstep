#!/usr/bin/env python3
"""独立验证启动器。

只依赖 Python 标准库；按脚本自身所在目录定位仓库，因此可在干净环境中
以隔离模式运行：

    python3 -I verify.py          # 完整验证 + 故障注入自检
    python3 -I verify.py checks   # 只跑主检查，不跑故障注入
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from verification.__main__ import main  # noqa: E402

if __name__ == '__main__':
    arg = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if arg not in ('all', 'checks'):
        print('用法: python3 -I verify.py [all|checks]')
        raise SystemExit(2)
    raise SystemExit(main(run_selfcheck=(arg == 'all')))
