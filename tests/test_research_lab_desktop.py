"""Real Tcl/Tk widgets, isolated runtime and hidden windows (no focus changes)."""
import csv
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
        lab.vars['cap'].set('2')
        lab.open_practice()
        t=lab.ticket
        assert lab.practice.account.date=='2021-01-03'
        initial=lab.revision
        t.qty.set('4');t.new_button.invoke()
        assert '仅模拟' in t.note.get() and lab.revision==initial and not lab.practice.account.orders
        t.qty.set('5')
        assert t.confirm_button.instate(['disabled']) # input invalidated preview
        t.confirm_button.invoke();assert not lab.practice.account.orders
        t.new_button.invoke();t.confirm_button.invoke();t.confirm_button.invoke()
        assert len(lab.practice.account.orders)==1 and not lab.practice.account.fills
        lab.next_button.invoke();assert lab.practice.account.fills[0]['price']==13
        assert lab.practice.account.quantity==2 and lab.practice.account.orders[0]['remaining']==3
        t.box.current(0);t.box.event_generate('<<ComboboxSelected>>')
        assert t.qty.get()=='3'
        t.qty.set('1');t.amend_button.invoke()
        assert '已成 2、待成 3' in t.note.get() and len(lab.practice.account.orders)==1
        t.confirm_button.invoke()
        assert [o['state'] for o in lab.practice.account.orders]==['cancelled','pending']
        t.box.current(0);t.box.event_generate('<<ComboboxSelected>>')
        t.cancel_button.invoke();assert '撤销剩余 1 股' in t.note.get()
        t.confirm_button.invoke()
        assert not lab.practice.account.active_orders() and len(lab.practice.account.fills)==1
        assert '替换原单 #1' in lab.practice_box.get('1.0','end')
        assert '当前回撤' in lab.risk.summary.get()
        assert 'line' in [lab.risk.chart.type(i) for i in lab.risk.chart.find_all()]
        with patch('gui.research_lab_ticket.filedialog.asksaveasfilename',return_value=str(tmp_path/'p.csv')):
            lab.risk.export()
        with (tmp_path/'p.csv').open(encoding='utf-8-sig') as f:
            daily=list(csv.DictReader(f))
        assert [v['date'] for v in daily]==['2021-01-03','2021-01-04']
        assert float(daily[-1]['net_pnl'])==2 and float(daily[-1]['unrealized_gross'])==2
        marks=lab.practice.marks
        lab.close()
        page.research_lab_button.invoke()
        newer=next(c for c in page.winfo_children() if isinstance(c,ResearchLab))
        newer.withdraw()
        newer.vars['codes'].set('600000')
        newer.open_practice()
        assert newer.practice.account.quantity==2 and newer.practice.account.date=='2021-01-04'
        assert newer.practice.marks==marks and not newer.practice.account.active_orders()
        assert len(newer.practice.account.fills)==1 and len(newer.practice.actions)==3
        assert list(newer.scripts_doc['data'])
        # A ticket in one real window cannot confirm over a newer journal from another.
        page.research_lab_button.invoke()
        other=next(c for c in page.winfo_children() if isinstance(c,ResearchLab) and c is not newer)
        other.withdraw();other.vars['codes'].set('600000');other.open_practice()
        newer.ticket.new_button.invoke();old_revision=newer.revision
        other.next_button.invoke()
        newer.ticket.confirm_button.invoke()
        assert '其他窗口' in newer.status.get() and newer.revision==old_revision
        assert len(newer.practice.actions)==3 and len(other.practice.actions)==3
        with patch('gui.research_lab.messagebox.askyesno',return_value=True):
            newer.guard(newer.reset_practice)
        assert '账户已变化' in newer.status.get()
        newer.open_practice()
        assert newer.practice.account.date==other.practice.account.date
        assert not store.rows('SELECT * FROM positions') and not store.rows('SELECT * FROM plans')
    finally:
        root.destroy()
