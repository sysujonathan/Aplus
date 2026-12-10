"""Real Tcl/Tk widgets, isolated runtime and hidden windows (no focus changes)."""
import os
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

import pandas as pd
import pytest

from workbench.market import save_dataset
from workbench.store import Store
from tests.test_research_lab import series


@pytest.mark.native_process
@pytest.mark.skipif(os.name != 'nt' and not os.getenv('DISPLAY'), reason='需要 Windows 或隔离 X 显示')
def test_desktop_afterhours_to_research_to_replay_and_reopen(tmp_path):
    import ttkbootstrap as ttk
    from gui.afterhours import AfterhoursPage
    from gui.research_lab import ResearchLab
    store=Store(tmp_path/'lab')
    save_dataset(store,'600000',pd.DataFrame(series()),'baostock','qfq')
    root=ttk.Window(themename='darkly')
    root.withdraw()
    try:
        page=AfterhoursPage(root,store=store)
        page.pack(fill='both',expand=True)
        # Prevent navigation stealing focus from another running app: open real
        # production widget, but withdraw it immediately before processing events.
        page.research_lab_button.invoke()
        lab=next(c for c in page.winfo_children() if isinstance(c,ResearchLab))
        lab.withdraw()
        for key,val in {'codes':'600000,000002','start':'2021-01-03','end':'2021-01-10','lot':'1',
                        'units':'2','fee':'0','cash':'1000','cap':'100'}.items():
            lab.vars[key].set(val)
        lab.editor.delete('1.0','end')
        lab.editor.insert('1.0','plot avg = sma(close,2)\nband range1 = low, high\nmark hit=close>open\nenter=close>avg\nexit=close<avg')
        lab._save_script()
        lab.run_button.invoke()
        deadline=time.monotonic()+8
        while lab.running and time.monotonic()<deadline:
            root.update();time.sleep(.015)
        assert not lab.running and '部分完成' in lab.status.get()
        result=lab.results['sh.600000']
        assert result['fills'][0]['date']=='2021-01-04' and result['metrics']['close_equity']==1014
        lab.series.set('全部副图');lab.draw()
        assert {'polygon','line','text'} <= {lab.chart.type(i) for i in lab.chart.find_all()}
        with patch('gui.research_lab.filedialog.asksaveasfilename',return_value=str(tmp_path/'r.csv')):
            lab.export()
        assert 'snapshot_sha256' in (tmp_path/'r.csv').read_text(encoding='utf-8-sig')
        with patch('gui.research_lab.filedialog.asksaveasfilename',return_value=str(tmp_path/'original.json')):
            lab.export_receipt()
        with patch('gui.research_lab.filedialog.askopenfilename',return_value=str(tmp_path/'original.json')):
            lab.rerun_button.invoke()
        deadline=time.monotonic()+8
        while lab.running and time.monotonic()<deadline:
            root.update();time.sleep(.015)
        assert lab.results['sh.600000']['id']==result['id']
        # Blank/cancel must not create a second output and must preserve prior report.
        with patch('gui.research_lab.filedialog.asksaveasfilename',return_value=''):
            lab.export()
        lab.vars['codes'].set('600000')
        lab.open_practice()
        assert lab.practice.account.date=='2021-01-03'
        lab.submit_button.invoke();assert not lab.practice.account.fills
        lab.next_button.invoke();assert lab.practice.account.fills[0]['price']==13
        lab.close()
        page.research_lab_button.invoke()
        newer=next(c for c in page.winfo_children() if isinstance(c,ResearchLab))
        newer.withdraw()
        newer.vars['codes'].set('600000')
        newer.open_practice()
        assert newer.practice.account.quantity==2 and newer.practice.account.date=='2021-01-04'
        assert list(newer.scripts_doc['data'])
        assert not store.rows('SELECT * FROM positions') and not store.rows('SELECT * FROM plans')
    finally:
        root.destroy()
