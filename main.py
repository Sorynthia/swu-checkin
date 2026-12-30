"""西南大学学工登录与签到入口。

纯 Python HTTP 客户端，不使用浏览器。网关 412 挑战由 gateway 包在本地求解；
登录、验证码、会话、地址管理和签到流程位于 src 包，交互菜单位于 src/menu.py。
"""

from __future__ import annotations

import subprocess
import sys
from importlib.util import find_spec
from pathlib import Path

REQUIRED_MODULES = ("requests", "ddddocr")


def _venv_python(script: Path) -> Path:
    if sys.platform == "win32":
        return script.parent / ".venv" / "Scripts" / "python.exe"
    return script.parent / ".venv" / "bin" / "python"


def _reexec_in_venv(script: Path) -> int | None:
    """复用同目录虚拟环境；仅当当前解释器缺少依赖或版本过旧时执行。"""
    if sys.version_info >= (3, 10) and all(find_spec(name) for name in REQUIRED_MODULES):
        return None
    python = _venv_python(script)
    if not python.is_file():
        return None
    try:
        if python.resolve() == Path(sys.executable).resolve():
            return None
    except OSError:
        return None
    return subprocess.run([str(python), str(script)], check=False).returncode


def main() -> int:
    script = Path(__file__).resolve()
    exit_code = _reexec_in_venv(script)
    if exit_code is not None:
        return exit_code

    if sys.version_info < (3, 10):
        print("需要 Python 3.10 或以上版本。", file=sys.stderr)
        return 1
    missing = [name for name in REQUIRED_MODULES if find_spec(name) is None]
    if missing:
        print(
            "缺少运行依赖：" + "、".join(missing) + "。请先执行：\n"
            f'  "{sys.executable}" -m pip install -r requirements.txt',
            file=sys.stderr,
        )
        return 1

    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    from src.menu import main as run_menu

    return run_menu()


if __name__ == "__main__":
    raise SystemExit(main())
