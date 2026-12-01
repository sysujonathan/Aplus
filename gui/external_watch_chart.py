"""Feed Binance candles to an existing chart session, independent of A-share hours."""
import threading
from datetime import datetime

import pandas as pd

from workbench.external_quotes import BTC_CODE, BTC_NAME, PERIODS, STREAM, TIMEOUT, history, merge_candle, stream_update

from .background_status import display_store
from .chart_bridge import workspace_boot


class BTCChartController:
    def __init__(self, panel, item):
        self.panel = panel
        self.workspace = getattr(panel, '_workspace_descriptor', None)
        self.store = panel.store
        self.period = item.timeframe if item.timeframe in PERIODS.values() and item.timeframe != 'daily' else 'm1'
        self.cancel = threading.Event()
        self.latest = self.shown = None
        self.timer = None
        self.refresh()

    def refresh(self):
        self.cancel.set()
        self.cancel = threading.Event()
        self.panel._title_var.set('Binance · BTC/USDT 现货 · 正在读取K线')
        enabled = self.panel._auto_quotes_enabled()
        self.enabled = enabled
        threading.Thread(target=self._run, args=(self.cancel, enabled), daemon=True,
                         name='btc-watch-chart').start()
        if self.timer is None:
            self.timer = self.panel.after(200, self._poll)

    def _run(self, cancel, enabled):
        def check():
            if cancel.is_set():
                raise InterruptedError

        def publish(phase, payload=None, boot=None):
            if not cancel.is_set():
                self.latest = (cancel, phase, payload, boot)

        def load_history():
            series = history(check)
            context = dict(
                frame=pd.DataFrame(series['m1']), code=BTC_CODE, name=BTC_NAME,
                timeframe='m1', display_timeframe=self.period, context_kind='watch',
                record={'source': 'Binance', 'adjustment': '现货'}, workspace=self.workspace,
                external_series=series, minute_source='Binance', embedded=True,
                market_label='BTC', quote_currency='USDT',
            )
            boot = workspace_boot(display_store(self.store), context)
            stamp = series['m1'][-1]['date']
            publish('连接中' if enabled else '自动行情已关闭', (series, stamp), (context, boot))
            return series, (context, boot)

        series = boot = stamp = None
        while not cancel.is_set():
            try:
                from websockets.sync.client import connect

                series, boot = load_history()
                stamp = series['m1'][-1]['date']
                if not enabled:
                    return
                with connect(STREAM, open_timeout=TIMEOUT, close_timeout=1) as socket:
                    while not cancel.is_set():
                        unit, bar, stamp = stream_update(socket.recv(timeout=TIMEOUT))
                        series = {**series, unit: merge_candle(series[unit], bar)}
                        # Keep the boot available even if the first stream tick wins the UI poll.
                        age = (datetime.now().astimezone() - datetime.fromisoformat(stamp)).total_seconds()
                        publish('实时' if -5 <= age <= 30 else '行情时间滞后', (series, stamp), boot)
            except InterruptedError:
                return
            except Exception:
                publish('行情连接中断', (series, stamp) if series else None, boot)
                if not enabled or cancel.wait(TIMEOUT):
                    return

    def _poll(self):
        self.timer = None
        if self.cancel.is_set():
            return
        panel = self.panel
        if panel._auto_quotes_enabled() != self.enabled:
            self.refresh()
            return
        reply = self.latest
        if reply is not None and reply is not self.shown and reply[0] is self.cancel:
            _, phase, payload, prepared = reply
            if panel._workspace_context is None and prepared:
                context, boot = prepared
                panel._workspace_context = context
                panel._workspace_request = {'manual': True}
                panel._show_interactive(prepared_boot=boot)
            ready = panel._embedded is not None and panel._embedded.ready()
            if payload and ready:
                series, stamp = payload
                panel._embedded.push_live(dict(series=series, live=dict(
                    source='Binance', adjustment='现货', stale=phase != '实时',
                    quote={'quote_time': stamp} if phase == '实时' else None)))
            suffix = f' · {payload[1][11:19]}（UTC+8）' if payload and phase == '实时' else ''
            panel._title_var.set(f'Binance · BTC/USDT 现货 · {phase}{suffix}')
            if not prepared and panel._workspace_context is None:
                panel.chart_label.configure(text='BTC 行情暂不可用，可点击“更新K线”重试。')
            if not payload or ready:
                self.shown = reply
        self.timer = panel.after(250, self._poll)

    def close(self):
        self.cancel.set()
        if self.timer is not None:
            self.panel.after_cancel(self.timer)
            self.timer = None
