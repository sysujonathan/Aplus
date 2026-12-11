"""Historical CNY evidence: one account, actual fills, immutable dated prices."""
from datetime import datetime
import os
import time

import pandas as pd
import pytest

from workbench.account_reconciliation import capture_reference
from workbench.market import save_dataset
from workbench.portfolio_analysis import account_interval, defaults, performance
from workbench.store import Store


A, B, D0, D1, D2 = 'sh.600000','sh.510300','2026-11-16','2026-11-17','2026-11-18'


def observed(day,pnl,source='broker'):
    return dict(date=day,pnl=pnl,source=source,status='recorded')


def snapshot(store,code,source,adjustment,days,prices):
    data=pd.DataFrame(dict(date=days,open=prices,high=prices,low=prices,close=prices,volume=[100]*len(prices)))
    return save_dataset(store,code,data,source,adjustment)


def create(tmp):
    store=Store(tmp); aid=store.save_account('测试组合',10000,accounting_mode='history',current_total_assets=10000)
    pos=store.save_position(aid,A,'测试',10,8,13,[dict(date=D0,price=10,hands=2,fees=2)])
    ref=capture_reference(store,aid,10000,D0,{A:dict(price=10,date=D0,adjusted=False,source='confirmed')})
    store.save_account_reconciliation(aid,ref)
    store.sell_position(pos,[dict(date=D1,price=12,hands=1)],2)
    store.save_closed_trade(aid,'sz.000001','独立历史记录',D1,4,80,.5)
    store.save_cash_flow(aid,D1,'现金分红',20)
    # The dividend and fees are already reflected in broker daily P&L.
    store.save_daily_returns(aid,[observed(D1,100),observed(D2,-50,'local')])
    snapshot(store,A,'tickflow','不复权',[D0,D1,D2],[10,12,11])
    snapshot(store,B,'baostock','前复权',[D0,D1,D2],[10,11,12])
    return store,aid,pos


def state(store):
    return {table:store.rows('SELECT * FROM '+table) for table in
            ('accounts','positions','position_fills','closed_trades','cash_flows','datasets','meta','events','plans','observations')}


def test_verified_asof_sections_account_isolated_and_readonly(tmp_path):
    store,aid,_=create(tmp_path)
    other=store.save_account('不应读取',200)
    store.save_daily_returns(other,[observed(D1,99999)])
    store.save_cash_flow(other,D1,'转入',800)
    before=state(store)
    assert defaults(store,aid)==(D0,10000)
    assert defaults(store,other) is None
    report=account_interval(store,aid,D0,D2,10000,benchmark=B)
    assert report['equity']==10050 and report['pnl']==50 and report['external']==0
    assert report['rate']==pytest.approx(.005) and report['drawdown']==pytest.approx(-50/10100)
    assert report['basis'].startswith('已保存') and report['estimated']
    assert report['fees']==2 and report['flows']=={'现金分红':20}
    assert report['realised']=={'sz.000001':80}
    assert report['benchmark_rate']==pytest.approx(.2)
    row,=report['holdings']
    assert row['quantity']==100 and row['value']==1100 and row['pnl']==296
    assert row['weight']==pytest.approx(1100/10050) and row['evidence']['source']=='tickflow'
    assert report['benchmark_evidence']['source']=='baostock'
    assert state(store)==before


def test_date_only_transfers_do_not_turn_into_return_even_if_offsetting(tmp_path):
    store,aid,_=create(tmp_path)
    store.save_cash_flow(aid,D1,'转入',500)
    store.save_cash_flow(aid,D1,'转出',500)
    store.save_cash_flow(aid,D2,'转出',100)
    report=account_interval(store,aid,D0,D2,10000)
    assert report['equity']==9950 and report['pnl']==50 and report['external']==-100
    assert report['rate'] is report['drawdown'] is None
    assert report['days'][0]['daily'] is None and report['performance_gaps'][0][0]==D1
    assert not report['gaps']


def test_open_day_gaps_block_bridge_custom_flow_and_declared_closure():
    with pytest.raises(ValueError):performance(D2,D1,100,{},[])
    with pytest.raises(ValueError):performance(D0,D2,float('inf'),{},[])
    saved={D2:observed(D2,10)}
    r=performance(D0,D2,100,saved,[])
    assert r['equity'] is r['rate'] is r['pnl'] is None
    assert r['days'][-1]['pnl']==10 and r['gaps'][0][0]==D1
    saved[D1]=observed(D1,0)
    custom=performance(D0,D2,100,saved,[dict(flow_date=D2,category='归集',amount=1)])
    assert custom['equity'] is None and '类别未确认' in custom['gaps'][0][1]
    closed={D1:dict(date=D1,pnl=None,status='closed',source='broker')}
    assert performance(D0,D1,100,closed,[])['equity'] is None
    weekend=performance('2026-11-20','2026-11-22',100,{},[])
    assert weekend['equity']==100 and weekend['pnl']==0
    weekend=performance('2026-11-20','2026-11-22',100,{},
                        [dict(flow_date='2026-11-21',category='利息归本',amount=2)])
    assert weekend['equity'] is None  # don't assume the day's P&L is zero when cash posted


def test_future_fills_and_stale_adjusted_corrupt_prices_do_not_value_selected_date(tmp_path):
    store,aid,pos=create(tmp_path)
    store.sell_position(pos,[dict(date='2026-11-19',price=15,hands=1)],2)
    rows=store.rows('SELECT path FROM datasets WHERE code=?',(A,))
    (store.root/rows[0]['path']).write_text('broken',encoding='utf-8')
    snapshot(store,A,'baostock','前复权',[D0,D1,D2],[10,12,11])
    snapshot(store,A,'baostock','不复权',[D0,D1],[10,12])
    r=account_interval(store,aid,D0,D2,10000,benchmark='sz.000001')
    row,=r['holdings']
    assert row['quantity']==100 and row['price'] is row['value'] is row['pnl'] is row['weight'] is None
    assert not row['evidence'] and r['benchmark_rate'] is None


def test_ends_share_one_benchmark_snapshot_and_manual_basis_is_explicit(tmp_path):
    store=Store(tmp_path);aid=store.save_account('账户',1000)
    snapshot(store,B,'baostock','前复权',['2026-11-13',D0],[9,10])
    snapshot(store,B,'baostock','前复权',[D1,D2],[11,12])
    assert not defaults(store,aid)
    r=account_interval(store,aid,D0,D2,9301,benchmark=B)
    assert r['basis'].startswith('本次输入') and r['equity'] is r['benchmark_rate'] is None


@pytest.mark.native_process
@pytest.mark.skipif(os.name!='nt',reason='Windows Tk account menu')
def test_windows_actual_private_menu_runs_report_and_hides_on_mask(tmp_path,monkeypatch):
    import tkinter as tk
    import ttkbootstrap as ttk
    from gui.trade_management import TradeManagementFrame
    store,aid,_=create(tmp_path)
    old=store.list_daily_returns(aid)
    root=ttk.Window(themename='darkly')
    root.withdraw()
    try:
        page=TradeManagementFrame(root,store)
        root.update()
        # Opening the trading page may do its normal local estimates. Restore isolated input
        # before the feature test and take the no-write snapshot after page setup.
        store.save_daily_returns(aid,old)
        captured=[]
        monkeypatch.setattr(tk.Menu,'tk_popup',lambda m,*args:captured.append(m))
        def menu_state():
            page._show_fund_menu()
            menu=captured[-1]
            i=next(i for i in range(menu.index('end')+1) if menu.type(i)=='command'
                   and menu.entrycget(i,'label')=='区间组合分析（只读）…')
            return menu,i
        menu,i=menu_state()
        assert menu.entrycget(i,'state')=='disabled'
        page._open_portfolio_analysis()
        assert not getattr(page,'_portfolio_analysis',None)
        page._set_fund_values(True)
        menu,i=menu_state()
        assert menu.entrycget(i,'state')=='normal'
        menu.invoke(i); root.update()
        win=page._portfolio_analysis
        assert win.fields['start'].get()==D0
        win.fields['end'].set(D2);win.fields['benchmark'].set(B)
        before=state(store)
        win.run_button.invoke()
        until=time.monotonic()+8
        while win._result is None and time.monotonic()<until:
            root.update();time.sleep(.02)
        assert win._result is not None, win.summary.get()
        assert len(win.days.get_children())==2 and len(win.holdings.get_children())==1
        assert win._result['benchmark_rate']==pytest.approx(.2)
        assert state(store)==before
        page._set_fund_values(False);root.update()
        assert not win.winfo_exists()
    finally:
        root.destroy()


def test_intraday_cutoff_does_not_expose_unconfirmed_end_of_day(tmp_path):
    store,aid,_=create(tmp_path)
    for moment in ('2026-11-17T22:00:00+08:00','2026-11-18T10:59:59Z'):
        with pytest.raises(ValueError,match='确认时点'):
            account_interval(store,aid,D0,D2,10000,now=datetime.fromisoformat(moment))
    assert account_interval(store,aid,D0,D2,10000,now=datetime.fromisoformat('2026-11-18T11:00:00Z'))['equity']==10050
