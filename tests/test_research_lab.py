"""Isolated day-bar fixtures; never read a real account."""
import csv
import json
from datetime import date,timedelta
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from workbench.market import save_dataset
from workbench.research_lab import (Assumptions, Formula, PaperAccount, Practice, backtest, daily_snapshot,
                                    get_document, run_research, save_document, write_report_csv, completed_trades, export_receipt, rerun_receipt)
from workbench.research_lab_formula import MAX_WORK
from workbench.store import Store


def bar(i,op=10,hi=12,lo=9,close=11,volume=1000):
    return dict(date=(date(2021,1,1)+timedelta(days=i)).isoformat(),open=op,high=hi,low=lo,close=close,volume=volume)


def series(n=12):
    return [bar(i,i+10,i+12,i+9,i+11) for i in range(n)]


class Formulas(unittest.TestCase):
    def test_stream_prefix_and_future_independence(self):
        f=Formula('param n=3\nplot avg = sma(close,n)\nplot ema1=ema(close,n)\n'
                  'let cmp = lag(close,1)\nenter = crossup(close,avg)\nexit = close < avg\nalert = enter or exit')
        bars=series()
        full=f.evaluate(bars)
        self.assertEqual(full['avg'][:4],[None,None,12,13])
        self.assertEqual(full['ema1'][:4],[None,None,12,13])
        changed=f.evaluate(bars[:4]+[bar(4,100,130,70,98)])
        self.assertEqual([full[k][:4] for k in full],[changed[k][:4] for k in changed])
        for n in range(1,len(bars)+1):
            prefix=f.evaluate(bars[:n])
            self.assertEqual({k:v[:n] for k,v in full.items()},prefix)

    def test_missing_values_no_fill_and_cross_reset(self):
        f=Formula('let ratio = close/volume\nplot a=sma(ratio,2)\n'
                  'plot e=ema(ratio,2)\nplot crossing=crossdown(ratio,close)\n'
                  'plot d=ratio > 0 or 0\nplot z=ratio > 0 and 0')
        bars=[bar(i,volume=v) for i,v in enumerate([1,1,0,1,1])]
        out=f.evaluate(bars)
        self.assertEqual(out['a'],[None,11,None,None,11])
        self.assertEqual(out['e'],out['a'])
        self.assertIsNone(out['crossing'][3]);self.assertIsNone(out['d'][2]);self.assertFalse(out['z'][2])

    def test_higher_timeframes_final_exchange_day_gap_and_no_lookahead(self):
        f=Formula('plot w=week(close)\nplot m=month(volume)')
        # September 2025 ends Tuesday; Oct 1–8 exchange holiday.
        from workbench.research_lab_periods import _is_open
        dates=[date(2025,9,1)+timedelta(days=i) for i in range(45)]
        dates=[d.isoformat() for d in dates if _is_open(d)]
        bars=[bar(i)|{'date':d} for i,d in enumerate(dates)]
        out=f.evaluate(bars)
        self.assertIsNone(out['m'][dates.index('2025-09-29')])
        self.assertEqual(out['m'][dates.index('2025-09-30')],1000*len([d for d in dates if d<'2025-10']))
        self.assertIsNone(out['w'][dates.index('2025-09-04')])
        self.assertEqual(out['w'][dates.index('2025-09-05')],11)
        missing=[b for b in bars if b['date']!='2025-09-19']
        withheld=f.evaluate(missing)
        self.assertIsNone(withheld['w'][[b['date'] for b in missing].index('2025-09-22')])
        self.assertIsNone(withheld['m'][[b['date'] for b in missing].index('2025-09-30')])
        self.assertEqual(f.evaluate(bars[:-3])['w'],out['w'][:-3])

    def test_band_mark_outputs_share_single_bar_and_cannot_shadow_others(self):
        f=Formula('band edge=lag(low,1), high\nmark hit = close > edge_low')
        out=f.evaluate(series(4))
        self.assertEqual(out['edge_low'],[None,9,10,11])
        self.assertEqual(out['hit'],[None,True,True,True])
        self.assertEqual(f.visuals,[('band','edge','edge_low','edge_high'),('mark','hit','hit')])
        for bad in ('band edge=low, high\nplot edge_low=1', 'band edge=low, high\nplot edge=1'):
            with self.assertRaises(ValueError):Formula(bad)

    def test_budget_unsupported_missing_undefined(self):
        for source in ('plot g=unknown', 'plot g=close[-1]', 'plot g=close.attr',
                       'plot a=abs()', 'plot a=lag(close,-1)', 'plot a=sma(close,251)', 'plot equity=1',
                       'let a=4\nlet a=2', 'param p="x"', 'plot a=2**2', 'enter=close>1','plot a=lag(close,1.0)'):
            with self.subTest(source=source), self.assertRaises(ValueError):
                Formula(source)
        with self.assertRaisesRegex(ValueError,'第 2 行'):
            Formula('plot a=close\nplot b=(1+')
        complex_f=Formula('\n'.join(f'plot p{i}=abs(max(close,open))+abs(high-low)' for i in range(12)))
        with self.assertRaisesRegex(ValueError,'预算'):
            complex_f.evaluate([bar(0)]*(MAX_WORK//complex_f.size+1))


class Paper(unittest.TestCase):
    def account(self,**kw):
        opts={'cash':1000,'lot':1,'cap':2,'fee_bps':0}
        a=PaperAccount('sh.600000',Assumptions(**(opts|kw)))
        a.advance(bar(0))
        return a

    def test_preview_is_nonmutating_validated_and_based_only_on_seen_close(self):
        a=self.account(fee_bps=100,cap=100,cash=100)
        x=a.preview('submit','buy','market',18,None)
        self.assertEqual((x['reference'],x['eligible_at_reference'],x['notional']),(11,9,198))
        self.assertAlmostEqual(x['fee'],1.98)
        self.assertEqual((a.cash,a.orders,a.history,a.fills),(100,[],[],[]))
        with self.assertRaises(ValueError):a.preview('submit','buy','market',1,22)
        j=a.submit('buy','limit',4,10)
        before=(a.active_orders(),list(a.history))
        self.assertEqual(a.preview('amend',j,1,9)['old']['remaining'],4)
        self.assertEqual(a.preview('cancel',j)['quantity'],4)
        with self.assertRaisesRegex(ValueError,'请选择'):a.preview('cancel',40)
        with self.assertRaises(ValueError):a.preview('amend',j,0,9)
        self.assertEqual(before,(a.active_orders(),a.history))
        self.assertFalse(a.fills)

    def test_active_limit_allows_atomic_replacement_without_losing_old_fill_history(self):
        a=self.account()
        for _ in range(100):a.submit('buy','limit',1,1)
        with self.assertRaisesRegex(ValueError,'上限'):a.submit('buy','limit',1,1)
        with self.assertRaises(ValueError):a.amend(10,1,-1)
        self.assertEqual(len(a.active_orders()),100)
        self.assertEqual(a.preview('amend',10,1,2)['old']['state'],'pending')
        i=a.amend(10,1,2)
        self.assertEqual((i,len(a.active_orders()),a.orders[9]['state']),(101,100,'cancelled'))
        self.assertEqual(a.active_orders()[-1]['id'],101)
        with self.assertRaisesRegex(ValueError,'请选择'):a.preview('cancel',10)

    def test_next_bar_cap_fifo_zero_volume_and_amend(self):
        a=self.account()
        i=a.submit('buy','limit',3,11);j=a.submit('buy','market',1)
        a.advance(bar(1,volume=0));self.assertFalse(a.fills)
        a.advance(bar(2));self.assertEqual([(f['id'],f['quantity']) for f in a.fills],[(i,2)])
        self.assertEqual(a.orders[0]['state'],'partial')
        with self.assertRaises(ValueError):a.amend(i,0,8)
        self.assertEqual(a.orders[0]['state'],'partial')
        k=a.amend(i,1,9)
        a.advance(bar(3))
        self.assertEqual([(x['id'],x['price']) for x in a.fills],[(i,10),(j,10),(k,9)])
        self.assertEqual(a.orders[0]['state'],'cancelled')
        with self.assertRaises(ValueError):a.advance(bar(3))

    def test_stop_persists_after_gap_partial(self):
        a=self.account(cap=1)
        i=a.submit('buy','stop',2,13)
        a.advance(bar(1,12,12,10,11));self.assertFalse(a.fills)
        a.advance(bar(2,15,16,14,15));a.advance(bar(3,10,12,9,11))
        self.assertEqual([f['price'] for f in a.fills],[15,10])
        self.assertEqual(a.orders[i-1]['state'],'filled')

    def test_affordability_long_only_and_reversal(self):
        a=self.account(cap=100, cash=20)
        a.submit('buy','market',3);a.advance(bar(1))
        self.assertEqual((a.quantity,a.cash,a.orders[-1]['state']),(2,0,'rejected_remainder'))
        a.submit('sell','market',3);a.advance(bar(2,11,12,9,10))
        self.assertEqual((a.quantity,a.cash,a.realized),(0,22,2))
        b=self.account(short=True,margin=.5,cap=20)
        b.submit('sell','market',5);b.advance(bar(1))
        self.assertEqual((b.quantity,b.cash,b.basis),(-5,1050,10))
        b.submit('buy','market',7);b.advance(bar(2,8,10,7,9))
        self.assertEqual((b.quantity,b.cash,b.basis,b.realized),(2,994,8,10))

    def test_opposite_intrabar_prices_are_not_assumed_to_be_sequential(self):
        a=self.account(cap=9)
        a.submit('buy','limit',1,9)
        a.submit('sell','limit',1,12)
        a.submit('buy','market',1)
        a.advance(bar(1))
        self.assertEqual([(f['id'],f['price']) for f in a.fills],[(3,10)])
        self.assertEqual(sum('sequence_unknown' in e[2] for e in a.history),2)

    def test_fees_slip_limit_and_no_same_day_fill(self):
        a=self.account(slip_bps=100,fee_bps=100)
        a.submit('buy','limit',1,10);self.assertEqual(a.cash,1000)
        a.advance(bar(1));self.assertEqual(a.fills[0]['price'],10)
        self.assertAlmostEqual(a.cash,989.9)
        a.submit('sell','market',1);a.advance(bar(2));self.assertEqual(a.fills[-1]['price'],9.9)
        self.assertAlmostEqual(a.equity,1000-.1-.199);self.assertAlmostEqual(a.fees,.199)


class Lab(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store=Store(Path(self.tmp.name)/'isolated')
        self.bars=series()
        self.dataset=save_dataset(self.store,'600000',pd.DataFrame(self.bars),'baostock','qfq')
        self.source='plot avg=sma(close,2)\nenter=close>avg\nexit=close<avg'
        self.terms=Assumptions(cash=1000,lot=1,cap=100,fee_bps=0)

    def test_read_only_real_market_path_reports_metrics_and_partial(self):
        before=[self.store.rows('SELECT * FROM '+k) for k in ('accounts','positions','plans','observations','closed_trades')]
        result,errors=run_research(self.store,'600000,000002',self.source,'2021-01-03','2021-01-10',self.terms,2)
        r=result['sh.600000'];self.assertIn('sz.000002',errors)
        self.assertEqual(r['fills'][0]['date'],'2021-01-04');self.assertEqual(r['fills'][0]['price'],13)
        self.assertEqual(r['spec']['snapshot']['id'],self.dataset)
        self.assertEqual(r['metrics']['close_equity'],1014)
        for section in ('metrics','curve','fills','orders','order_events'):
            path=Path(self.tmp.name)/(section+'.csv')
            write_report_csv(path,result,section)
            with path.open(encoding='utf-8-sig') as f:
                rows=list(csv.reader(f))
            self.assertTrue(rows and len(rows[0])==len(rows[1]))
            self.assertEqual(rows[1][1],r['id'])
        self.assertEqual(before,[self.store.rows('SELECT * FROM '+k) for k in ('accounts','positions','plans','observations','closed_trades')])

    def test_original_receipt_replays_old_snapshot_not_newest_and_rejects_tampering(self):
        result,_=run_research(self.store,'600000',self.source,'2021-01-01','2021-01-08',self.terms,1)
        path=Path(self.tmp.name)/'receipt.json'
        export_receipt(path,result)
        revised=series(16)
        revised[3]=bar(3)
        save_dataset(self.store,'600000',pd.DataFrame(revised),'baostock','qfq')
        again,errors=rerun_receipt(self.store,path)
        self.assertFalse(errors)
        self.assertEqual(result,again)
        d=json.loads(path.read_text(encoding='utf-8'))
        d['symbols']['sh.600000']['metrics']['close_equity']=666.
        path.write_text(json.dumps(d))
        result,errors=rerun_receipt(self.store,path)
        self.assertFalse(result);self.assertIn('复算',errors['sh.600000'])
        d['symbols']['sh.600000']['spec']['units']=100
        path.write_text(json.dumps(d))
        self.assertIn('摘要',rerun_receipt(self.store,path)[1]['sh.600000'])

    def test_roundtrip_and_prorated_reversal_fees(self):
        a=PaperAccount('sh.600000',Assumptions(cash=1000,lot=1,cap=100,fee_bps=100,short=True))
        a.advance(bar(0))
        a.submit('buy','market',2);a.advance(bar(1))
        a.submit('sell','market',1);a.advance(bar(2,11,12,9,11))
        self.assertFalse(completed_trades(a.fills))
        a.submit('sell','market',3);a.advance(bar(3,12,13,10,12))
        a.submit('buy','market',2);a.advance(bar(4,11,12,9,11))
        long,short=completed_trades(a.fills)
        self.assertEqual(long['closed_units'],2)
        self.assertAlmostEqual(long['fees'],.2+.11+.12)
        self.assertAlmostEqual(long['pnl_net'],3-.43)
        self.assertAlmostEqual(short['pnl_net'],2-.46)
        self.assertAlmostEqual(long['pnl_net']+short['pnl_net'],a.equity-1000)
        self.assertEqual((long['side'],short['side']),('long','short'))

    def test_warmup_oos_flat_reproducible_and_conflict(self):
        rows,meta=daily_snapshot(self.store,'600000');f=Formula(self.source)
        args=(rows,meta,f,'2021-01-01','2021-01-09',self.terms,1)
        r=backtest(*args,out_of_sample='2021-01-06')
        self.assertEqual(r['curve'][0]['avg'],15.5)
        self.assertEqual(r['curve'][0]['position'],0)
        self.assertEqual(r['fills'][0]['date'],'2021-01-07')
        self.assertEqual(r['id'],backtest(*args,out_of_sample='2021-01-06')['id'])
        self.assertNotEqual(r['id'],backtest(*args)['id'])
        conflict=backtest(rows,meta,Formula('enter=1\nexit=1'),'2021-01-01','2021-01-09',self.terms,1)
        self.assertEqual(conflict['metrics']['conflicts'],9);self.assertFalse(conflict['fills'])

    def test_journal_roundtrip_jump_vs_step_and_stale_window(self):
        bars,meta=daily_snapshot(self.store,'600000')
        p=Practice(bars,meta,self.terms,bars[1]['date'],'replay')
        p.command('submit','buy','limit',2,18);p.advance(3)
        p.command('submit','sell','stop',1,15);p.advance()
        key='replay:sh.600000'
        d=save_document(self.store,key,p.document(),0)
        got=Practice.restore(self.store,get_document(self.store,key)['data'],'replay','sh.600000')
        self.assertEqual((p.index,p.account.fills,p.account.snapshot()),(got.index,got.account.fills,got.account.snapshot()))
        with self.assertRaisesRegex(ValueError,'其他窗口'):save_document(self.store,key,p.document(),0)
        self.assertEqual(d['revision'],get_document(self.store,key)['revision'])
        self.assertFalse(get_document(self.store,'forward:sh.600000')['data'])

    def test_forward_refresh_preserves_time_and_denies_revisions(self):
        bars,meta=daily_snapshot(self.store,'600000')
        p=Practice(bars,meta,self.terms,bars[-1]['date'],'forward')
        p.command('submit','buy','market',1)
        with self.assertRaisesRegex(ValueError,'没有新'):p.extend(self.store)
        newer=series(14)
        save_dataset(self.store,'600000',pd.DataFrame(newer),'baostock','qfq')
        p.extend(self.store)
        self.assertEqual(p.account.fills[0]['date'],newer[12]['date'])
        self.assertEqual(p.account.fills[0]['price'],newer[12]['open'])
        altered=series(15);altered[12]=bar(12) # rewrite an already observed forward bar
        save_dataset(self.store,'600000',pd.DataFrame(altered),'baostock','qfq')
        with self.assertRaisesRegex(ValueError,'修订'):p.extend(self.store)
        self.assertEqual(len(p.account.fills),1)
        got=Practice.restore(self.store,p.document(),'forward','sh.600000')
        self.assertEqual(got.account.snapshot(),p.account.snapshot())

    def test_seen_only_equity_reconciles_long_and_short_and_rebuilds_drawdown(self):
        bars=[bar(0,10,12,9,11),bar(1,10,12,8,8),bar(2,11,12,9,11),bar(3,10,12,9,11)]
        save_dataset(self.store,'600001',pd.DataFrame(bars),'baostock','qfq')
        observed,meta=daily_snapshot(self.store,'600001')
        terms=Assumptions(cash=1000,lot=1,cap=100,fee_bps=100,short=True)
        p=Practice(observed,meta,terms,bars[0]['date'],'replay')
        self.assertEqual(len(p.marks),1)
        p.command('submit','buy','market',2,None);p.advance()
        # Two shares at 10, close 8, fee .20: 995.80 vs starting 1000.
        self.assertAlmostEqual(p.marks[-1]['net_pnl'],-4.2)
        self.assertAlmostEqual(p.max_drawdown,.42)
        p.command('submit','sell','market',4,None);p.advance()
        self.assertEqual([v['date'] for v in p.marks],[b['date'] for b in bars[:3]])
        self.assertEqual(p.account.quantity,-2)
        p.advance()
        mark=p.marks[-1]
        self.assertAlmostEqual(mark['net_pnl'],p.account.realized+mark['unrealized_gross']-p.account.fees)
        self.assertEqual(p.marks,Practice.restore(self.store,p.document(),'replay','sh.600001').marks)
        self.assertAlmostEqual(p.max_drawdown,.42)
        self.assertNotIn('marks',p.document())

    def test_invalid_runs_and_prices_explicit(self):
        bars,meta=daily_snapshot(self.store,'600000')
        for s,e,o in [('bad','2021-01-07',None),('2021-04-01','2021-01-02',None),
                      ('2021-01-01','2021-01-03','2021-01-05')]:
            with self.assertRaises(ValueError):
                backtest(bars,meta,Formula(self.source),s,e,self.terms,1,out_of_sample=o)
        with self.assertRaises(ValueError):Practice(bars,meta,self.terms,'2099-01-01','replay')
