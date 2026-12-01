"""
WuWa_Hekili 运行入口。

根目录只留这一个文件，是因为 `modules/hekili/utils/paths.py` 的 `repo_root()`
和 `tools/`、`tests/` 下那批独立脚本都靠"向上找 main.py"来定位仓库根。
真正的启动逻辑在 `app/bootstrap.py`，这里只做两件事：

1. 把仓库根放进 sys.path，让 `import app.*` / `import modules.*` 可用
2. 转交给 app.bootstrap.main()

打包时入口仍然是这个文件（build.bat 里写的是 main.py），
PyInstaller 顺着 `from app.bootstrap import main` 会自动带上外壳和各个模块。
"""

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from app.bootstrap import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
