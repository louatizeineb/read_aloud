import sys

import pytest

from pointread import startup

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows shortcuts")


def test_enable_disable_roundtrip(tmp_path):
    assert not startup.is_enabled(tmp_path)
    path = startup.enable(tmp_path)
    assert startup.is_enabled(tmp_path)
    target, args, cwd = startup.read_shortcut(path)
    assert target.lower().endswith(("pythonw.exe", "python.exe"))
    assert args == "-m pointread"
    startup.disable(tmp_path)
    assert not startup.is_enabled(tmp_path)
    startup.disable(tmp_path)  # twice is fine
