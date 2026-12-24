"""All test entry points, including a bare import of app, use isolated storage."""
import pytest

pytest_plugins = ['tests.native_process']


@pytest.fixture(autouse=True)
def release_destroyed_tk_interpreters():
    """Test windows must not retain ttkbootstrap's process-wide old Tk root.

    Production uses one persistent root. Tests create/destroy multiple roots;
    dispose stale styles and Tk callback cycles on the test's main thread.
    """
    import gc
    import tkinter as tk
    from ttkbootstrap import Style
    if tk._default_root is None:
        Style.instance = None
        gc.collect()
    yield
    if tk._default_root is None:
        Style.instance = None
        gc.collect()


@pytest.fixture(autouse=True)
def isolate_default_runtime(tmp_path, monkeypatch):
    monkeypatch.setenv('A_WORKBENCH_HOME',str(tmp_path/'default-runtime'))
    monkeypatch.setenv('APLUS_ACCELERATION_PROFILE', str(tmp_path/'acceleration.json'))


@pytest.fixture
def verified_acceleration_runtime(monkeypatch):
    """Exercise real controllers on non-Windows hosts with the CI runtime identity."""
    import sys
    if sys.platform != 'win32':
        from workbench import mtr_acceleration, three_k_acceleration, gap_family_acceleration
        for module in (mtr_acceleration, three_k_acceleration, gap_family_acceleration):
            monkeypatch.setattr(module, '_runtime', lambda: ('Windows', '3.12', '2.5.3', '2.3.3'))
