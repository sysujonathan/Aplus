"""Diagnostic receipts are not alert-state, account data, or delivery acknowledgements."""
import json
import os
import sqlite3
from datetime import datetime
from types import SimpleNamespace

import pytest

from tools import chart_alert_worker as cli
from workbench.alert_worker_status import WorkerReceipt, status_text
from workbench.store import Store
from workbench.watchlist_alerts import create_watchlist_alert


T = 1796900000


def test_missing_stale_stopped_oneshot_and_clock_uncertain(tmp_path):
    now=[T]; clock=lambda:now[0]
    assert '无本机回执' in status_text(tmp_path,now=T)
    assert not list(tmp_path.iterdir())  # looking is read-only
    a=WorkerReceipt(tmp_path,once=False,pid=11,clock=clock)
    a.mark('checking')
    assert '尚无本轮完成回执' in status_text(tmp_path,now=T)
    a.mark('ok',emitted=2)
    now[0]+=10; a.mark('error',issue='store',minute_failures=1)
    text=status_text(tmp_path,now=now[0])
    assert '最近成功' in text and '最近失败：本机数据库' in text and '分钟抓取异常 1 只' in text
    assert '不证明此刻存活' in text
    assert '无近期活动依据' in status_text(tmp_path,now=T+200)
    assert '时钟不符' in status_text(tmp_path,now=T-1000)
    b=WorkerReceipt(tmp_path,once=False,pid=22,clock=clock)
    b.mark('ok')
    assert '有 2 份回执（异常 1）' in status_text(tmp_path,now=now[0])
    b.mark('stopped');a.mark('stopped')
    assert '已报告停止' in status_text(tmp_path,now=now[0])
    single=WorkerReceipt(tmp_path,once=True,clock=clock);single.mark('ok',emitted=1)
    now[0]+=12
    single=WorkerReceipt(tmp_path,once=True,clock=clock);single.mark('error',issue='io')
    text=status_text(tmp_path,now=now[0])
    assert '单轮（非持续监控）' in text and '最近失败：读写' in text and '最近成功' in text.split('单轮')[1]


def test_corruption_does_not_claim_monitor_liveness_or_leak_raw_errors(tmp_path):
    r=WorkerReceipt(tmp_path,once=False,clock=lambda:T)
    assert r.mark('ok',minute_failures=0,emitted=2)
    r.path.write_text('private-token-never-view',encoding='utf-8')
    text=status_text(tmp_path,now=T)
    assert '不可读' in text and 'private' not in text and '不证明此刻存活' not in text
    r2=WorkerReceipt(tmp_path,once=False,clock=lambda:T)
    assert r2.mark('error',issue='private-error-string')
    assert 'private' not in r2.path.read_text() and 'private' not in status_text(tmp_path,now=T)
    assert '未确认原因' in status_text(tmp_path,now=T)
    row=json.loads(r2.path.read_text());row['done']+=3600
    r2.path.write_text(json.dumps(row),encoding='utf-8')
    assert '时钟不符' in status_text(tmp_path,now=T)
    assert '不证明此刻存活' not in status_text(tmp_path,now=T)


def test_oneshot_actual_cursor_survives_restart_and_health_write_failure(tmp_path,monkeypatch,capsys):
    store=Store(tmp_path)
    code='sh.600000';store.add_manual_watch(code)
    start='2026-11-17T10:00:00+08:00';moment=datetime.fromisoformat('2026-11-17T10:05:00+08:00')
    rid=create_watchlist_alert(store,'all','测试收盘','腾讯分钟行情','不复权','1m','cross_up',10,1,'once','',start)
    def fetch(symbol,when):
        assert symbol==code
        rows=[dict(date=f'2026-11-17 10:0{i}',open=v,high=v,low=v,close=v,volume=100)
              for i,v in enumerate((9,9,11),2)]
        store.cache_tencent_minutes(code,'m1',rows)
    actual=cli.ChartAlertWorker
    monkeypatch.setattr(cli,'ChartAlertWorker',lambda s:actual(s,clock=lambda:moment,tick_clock=lambda:11,fetch=fetch))
    args=['--runtime',str(tmp_path),'--once']
    assert cli.main(args)==0
    stdout=capsys.readouterr().out
    assert json.loads(stdout)['code']==code
    before=store.watchlist_alert(rid)
    assert len(before['events'])==1 and before['members'][code]['triggered']
    assert '本机终端输出 1 条' in status_text(tmp_path)
    monkeypatch.setattr(WorkerReceipt,'mark',lambda *a,**kw:False)
    assert cli.main(args)==0
    stream=capsys.readouterr()
    assert not stream.out and '回执暂不可写' in stream.err
    assert store.watchlist_alert(rid)==before and not store.rows('SELECT * FROM plans')


def test_failed_check_readable_and_next_session_recovers_without_worker_launch(tmp_path,monkeypatch):
    Store(tmp_path)
    def fault():raise sqlite3.OperationalError('private database message')
    monkeypatch.setattr(cli,'ChartAlertWorker',lambda _s:SimpleNamespace(failed=set(),check_once=fault))
    args=['--runtime',str(tmp_path),'--once']
    assert cli.main(args)==1
    assert '最近失败：本机数据库' in status_text(tmp_path) and 'private' not in status_text(tmp_path)
    monkeypatch.setattr(cli,'ChartAlertWorker',lambda _s:SimpleNamespace(failed=set(),check_once=lambda:[]))
    assert cli.main(args)==0
    assert '最近成功' in status_text(tmp_path) and '最近失败' not in status_text(tmp_path)


@pytest.mark.native_process
@pytest.mark.skipif(os.name!='nt',reason='Windows Tk management window')
def test_windows_manager_observes_health_changes_without_editing_rules(tmp_path):
    import ttkbootstrap as ttk
    from gui.chart_alert_manager import ChartAlertManager
    store=Store(tmp_path);root=ttk.Window(themename='darkly');root.withdraw()
    try:
        dialog=ChartAlertManager(root,store);dialog.withdraw()
        assert '无本机回执' in dialog.monitor_status.get()
        receipt=WorkerReceipt(tmp_path,once=False)
        receipt.mark('ok',minute_failures=1,emitted=0);dialog.refresh()
        assert '分钟抓取异常 1 只' in dialog.monitor_status.get() and '不等于外部送达' in dialog.monitor_status.get()
        receipt.mark('stopped');dialog.refresh()
        assert '已报告停止' in dialog.monitor_status.get()
        assert not list(store.chart_alerts()) and not store.watchlist_alerts()
    finally:
        root.destroy()
