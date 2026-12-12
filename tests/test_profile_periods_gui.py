import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.native_process
@pytest.mark.skipif(os.name!='nt',reason='Requires Windows WebView2')
def test_advanced_tpo_periods_in_native_workspace(tmp_path):
    subprocess.run([sys.executable,str(Path(__file__).with_name('profile_periods_probe.py')),str(tmp_path/'chart')],
                   check=True,timeout=85)
