import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_entry_starts_menu_and_exits_without_browser():
    result = subprocess.run(
        [sys.executable, str(ROOT / "main.py")],
        input="0\n",
        cwd=ROOT,
        text=True,
        encoding="utf-8",
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "SWU 学工" in result.stdout
    assert "1. 登录 / 验证会话" in result.stdout
    assert "6. 地址管理" in result.stdout
    assert "已退出。" in result.stdout


def test_runtime_sources_do_not_depend_on_browser_automation():
    runtime_files = [
        ROOT / "main.py",
        *sorted((ROOT / "gateway").glob("*.py")),
        *sorted((ROOT / "src").glob("*.py")),
    ]
    for path in runtime_files:
        text = path.read_text(encoding="utf-8").lower()
        assert "playwright" not in text, path
        assert "selenium" not in text, path
        assert "pyppeteer" not in text, path


def test_package_layout_is_complete():
    expected = {
        "gateway": {
            "__init__.py", "aes.py", "challenge.py", "codec.py", "constants.py",
            "features.py", "patch_vm.py", "solver.py",
        },
        "src": {
            "__init__.py", "auth.py", "captcha.py", "checkin.py", "config.py",
            "crypto.py", "des.py", "errors.py", "http.py", "models.py", "storage.py",
            "menu.py", "workflow.py",
        },
    }
    for directory, names in expected.items():
        assert {path.name for path in (ROOT / directory).glob("*.py")} == names
