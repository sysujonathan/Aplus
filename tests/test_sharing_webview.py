import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.skipif(os.name!='nt', reason='Windows Edge WebView2')
@pytest.mark.parametrize('mode',['chart','pa'])
def test_user_can_reopen_same_version_through_native_share_ui(tmp_path, mode):
    root=Path(__file__).resolve().parents[1]
    env=dict(os.environ,PYTHONUTF8='1',A_WORKBENCH_HOME=str(tmp_path/'isolated'),TEMP=str(tmp_path),TMP=str(tmp_path))
    result=subprocess.run([sys.executable,str(root/'tests'/'sharing_native_probe.py'),str(tmp_path/'probe'),mode],
                          cwd=root,env=env,capture_output=True,text=True,encoding='utf-8',timeout=110)
    assert result.returncode==0,result.stdout+result.stderr
