"""Real Tk layout and interaction on Windows; Linux CI runs pure engine tests."""
import os
import gc
import time
import tkinter as tk
from unittest.mock import Mock, patch

import pytest
from PIL import Image

from gui.main_window import AplusMainWindow
from workbench.h2_replay import LEGACY_MODEL, MODEL, run_replay, summarize_replay
from workbench.h2_replay_service import ITERATION_BASELINE_PURPOSE
from workbench.backtest import Assumptions
from workbench.store import Store
from workbench.market import save_dataset
from tests.test_h2_plan import h2_bars, h2_spec, append_bar


@pytest.fixture(autouse=True)
def collect_destroyed_desktop_on_main_thread():
    yield
    # Tk variables in destroyed dialog/button cycles must finalize here,
    # after the test's local references are released. Otherwise a later
    # Service worker can trigger GC and call Tcl from that background thread.
    gc.collect()


@pytest.mark.native_process
def test_small_desktop_reserves_readable_preview_width(tmp_path):
    import ttkbootstrap as ttk
    from gui.afterhours import AfterhoursPage

    root = ttk.Window(themename='darkly')
    root.tk.call('tk', 'scaling', 96 / 72)
    root.maxsize(1028, 740)
    root.geometry('1028x740')
    page = AfterhoursPage(root, store=Store(tmp_path / 'small-desktop'))
    page.pack(fill=tk.BOTH, expand=True)
    try:
        root.update()
        scale = page.winfo_fpixels('1i') / 96
        assert page.preview_host.winfo_width() >= round(360 * scale)
        assert page.tree.winfo_width() > 350
        assert .25 < page.list_host.winfo_width() / page.review.winfo_width() < .65
        page._toggle_list()
        root.update()
        assert page.list_host.winfo_width() / page.review.winfo_width() > .95
        page._toggle_list()
        root.update()
        assert page.preview_host.winfo_width() >= round(360 * scale)
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != 'nt', reason='Actual Windows desktop layout')
@pytest.mark.native_process
def test_real_desktop_layout_filter_replay_navigation_and_return(tmp_path, h2_bars, h2_spec):
    store = Store(tmp_path / 'gui')
    window = AplusMainWindow(store=store)
    try:
        trade = window.trade_management
        assert not hasattr(window.toolbar,'layout_combo')
        assert trade.position_tree._measure_font.measure("仓位%") > 0
        assert trade.tk.call(
            "ttk::style", "lookup", "PositionSell.primary.Outline.TButton", "-anchor"
        ) == "center"
        from gui.chart_renderer import render_chart
        image = render_chart(h2_bars, {}, '', {})
        # Production now starts maximized. Restore before exercising exact
        # geometry sizes, otherwise Windows ignores the requested client size.
        window.state('normal')
        window.geometry('1600x1000')
        window.update()
        controls = window.chart.controls
        assert not window._section_buttons['other'].winfo_ismapped()
        controls.fullscreen_button.invoke()
        window.update()
        assert controls.fullscreen and window.attributes('-fullscreen')
        assert not window.section_nav.winfo_ismapped() and not window.toolbar.winfo_ismapped()
        controls.trade_button.invoke()
        window.update()
        assert not controls.fullscreen and window.section_nav.winfo_ismapped()
        assert window._pages['other'].winfo_ismapped()
        assert window._section_buttons['other'].winfo_ismapped()
        window._switch_section('premarket')
        window.update()
        for count in (1,4,6,9):
            window.chart.set_layout(count)
            window.update()
            assert bool(window.list_pane.winfo_ismapped()) == (count==1)
            if count==6:
                wide=window.chart.host.winfo_width()
                window._list_button.invoke()
                window.update()
                assert window.list_pane.winfo_ismapped() and window.chart.host.winfo_width()<wide
                window._list_button.invoke()
                window.update()
                assert not window.list_pane.winfo_ismapped() and window.chart.host.winfo_width()==wide
            slot = window.chart._slots[0]
            slot._image = image
            slot._fit_image()
            window.update()
            info = image.info['replay_view']
            i = len(info['candles'])//2
            width, height = slot._photo.width(), slot._photo.height()
            x = (slot.chart_label.winfo_width()-width)/2 + info['candle_x'][i]*width/image.width
            y = (slot.chart_label.winfo_height()-height)/2 + sum(info['price_y'])/2*height/image.height
            chart_height = slot.chart_label.winfo_height()
            slot.chart_label.event_generate('<Motion>',x=round(x),y=round(y))
            window.update()
            assert str(info['candles'][i]['date'])[:10] in slot.readout.get()
            assert slot.chart_label.winfo_height() == chart_height
            slot.show_placeholder()
            assert slot._image is None and '移到 K 线' in slot.readout.get()
        window._switch_section('afterhours')
        page = window.afterhours
        assert page.host.master is page._research_body, 'scroll content must be a real child, not covered siblings'
        for size in ('2560x1440', '1600x1000', '1280x760'):
            window.geometry(size)
            window.update()
            assert page.run_button.winfo_rootx() + page.run_button.winfo_width() <= window.winfo_rootx() + window.winfo_width()
            assert page.run_button.winfo_width() >= page.run_button.winfo_reqwidth()
            assert page.tree.winfo_width() > 350
            assert page.boundary_trees['profit'].winfo_width() > 200
            assert .25 < page.list_host.winfo_width() / page.review.winfo_width() < .65
            assert page.preview_host.winfo_width() > 350
            assert page.history_canvas.winfo_ismapped()
            for column in page.tree['columns']:
                assert page.tree.heading(column, 'anchor') == page.tree.column(column, 'anchor')
            assert not page.tree.column('entry', 'stretch')
            from tkinter.font import Font
            heading_font = Font(page, font=page.tk.call('ttk::style', 'lookup', 'ResearchList.Treeview.Heading', '-font'))
            for col in page.tree['displaycolumns']:
                assert page.tree.column(col, 'width') >= heading_font.measure(page.tree.heading(col, 'text'))+15
            assert page.compare_button.winfo_rooty() < page.history_canvas.winfo_rooty()
            assert page.chart.bind('<MouseWheel>') and page.preview_chart.bind('<B1-Motion>')
            assert int(page.status_label.cget('wraplength')) == page.status_label.winfo_width()
            assert int(page.completeness_label.cget('wraplength')) == page.completeness_label.winfo_width()
            assert page.histogram.winfo_height() >= 90
        bars = append_bar(append_bar(h2_bars, 11.8, 10.8), 15, 11)
        records = run_replay(h2_spec, bars, bars.date.iloc[124], bars.date.iloc[-1], costs=Assumptions())
        report = summarize_replay(records)
        report.update(start=bars.date.iloc[124], end=bars.date.iloc[-1], processed_datasets=1,
                      requested_datasets=1, coverage_warnings=[], errors=[], real_data=False)
        page._show_report({'status': 'completed'}, report, records)
        identity = records[0]['id']
        assert len(page.tree.get_children()) == 1
        page._names[records[0]['code']] = '测试股票'
        with patch('gui.afterhours.render_replay', return_value=Image.new('RGB', (1000, 500))) as render:
            page.tree.selection_set(identity)
            page._open_selected()
            window.update()
            assert page._detail_visible and page._event_index == 0
            assert '测试股票' in page.detail_title.get()
            for size in ('1280x760', '1600x1000', '2560x1440'):
                window.geometry(size)
                window.update()
                assert page.timeline.winfo_width() >= 260
                assert page.timeline_host.winfo_width() < page.chart.winfo_width()*.5
                assert page.timeline.column('date', 'width') >= 100
            page._step_event(1)
            window.update()
            assert page._event_index == 1
            assert page._photo is not None
            page._preview_trade = records[0]
            page._preview_index = 1
            page._open_preview()
            window.update()
            assert page._event_index == 1
            page._back()
            assert not page._detail_visible and page.tree.selection() == (identity,)
            page.boundary_trees['profit'].selection_set(identity)
            page._open_boundary('profit')
            window.update()
            assert page._group == 'profit'
            page._step_trade(1)
            assert page._trade['id'] == identity
            page._back()
            assert page.boundary_trees['profit'].selection() == (identity,)
            assert render.call_count >= 2
        page.filter.set('仍待挂')
        page._fill_rows()
        assert not page.tree.get_children()
        page.filter.set('全部')
        page._fill_rows()
        assert page.tree.exists(identity)
        assert len(store.rows('SELECT * FROM observations')) == 0
        save_dataset(store, 'sh.600000', h2_bars, 'csv', '合成工程测试')
        page.service = Mock()
        page.service.submit.return_value = 'new-job'
        page.start.set(h2_bars.date.iloc[124])
        page.end.set(h2_bars.date.iloc[-1])
        page._run()
        assert page.job == 'new-job' and page.records and page.report
        assert page.stats[0].get() == '1' and page.tree.exists(identity)
        assert page.service.submit.call_args.args[1]['boards'] == list(page.board_vars)
        page._set_category('未成交')
        assert not page.tree.get_children()
        page._set_category('已结束')
        assert page.tree.exists(identity)
        page._toggle_list()
        window.update()
        assert page.list_host.winfo_width() / page.review.winfo_width() > .95
        page._toggle_list()
        window.update()
        # Windows MapNotify can arrive after the first update following a grid
        # rearrangement. Await the real mapping, not an arbitrary long sleep;
        # keep the original mapping/size assertions and a bounded failure.
        deadline = time.monotonic() + 2
        while not page.preview_host.winfo_ismapped() and time.monotonic() < deadline:
            window.after(10)
            window.update()
        assert page.preview_host.winfo_ismapped()
        assert .25 < page.list_host.winfo_width() / page.review.winfo_width() < .65
        from copy import deepcopy
        page.records = [dict(deepcopy(records[0]), id=str(i), r_multiple=value) for i, value in enumerate([2, 10, -2, None])]
        page._sort_rows('r')
        assert list(page.tree.get_children()) == ['1', '0', '2', '3']
        page._sort_rows('r')
        assert list(page.tree.get_children()) == ['2', '0', '1', '3']
        # Use the existing Tk interpreter; ttkbootstrap styles contain images
        # belonging to that interpreter and cannot cross destroyed roots.
        from workbench.service import Service
        from tests.test_workbench import wait_for
        from workbench.market import BOARDS
        # Resizing replaces history-card Tk variables. Collect their dead
        # callback cycles on this UI thread before starting a Service worker.
        gc.collect()
        service = Service(store)
        page.job = None
        page.service = service
        try:
            jobs = []
            for settings in ({}, {'max_risk_pct': 1}):
                job = service.submit('backtest', dict(strategy='STRATEGY_GAP_H2', timeframe='daily',
                    execution_model=MODEL, datasets=[store.rows('SELECT id FROM datasets')[0]['id']],
                    start=h2_bars.date.iloc[124], end=h2_bars.date.iloc[-1],
                    scope='market', boards=[BOARDS[0]], h2_settings=settings))
                assert wait_for(store, job)['status'] == 'completed'
                jobs.append(job)
            page._refresh_history()
            assert set(page.receipts.values()) == set(jobs)
            page._select_history(jobs[0])
            assert page.report['h2_settings']['max_risk_pct'] == 0
            for job in jobs:
                page._compare_vars[job].set(True)
                page._mark_comparison(job)
            assert page._compare_ids == jobs
            assert '2 次' in page.compare_button.cget('text')
            page.compare_button.invoke()
            window.update()
            assert any(child.winfo_class() == 'Toplevel' for child in page.winfo_children())
            for child in page.winfo_children():
                if child.winfo_class() == 'Toplevel':
                    child.destroy()
            page._receipt_dialog()
            page._data_receipt_dialog()
            def texts(parent):
                return [w.get('1.0', 'end') for w in parent.winfo_children() if isinstance(w, tk.Text)] + [
                    t for w in parent.winfo_children() for t in texts(w)]
            dialogs = [w for w in page.winfo_children() if w.winfo_class() == 'Toplevel']
            assert '覆盖提示与失败' not in ''.join(texts(dialogs[0]))
            assert '覆盖提示与失败' in ''.join(texts(dialogs[1]))
            with patch('gui.afterhours.simpledialog.askstring', return_value='主板基准') as prompt:
                page._rename_history()
                assert prompt.call_args.kwargs['initialvalue'] == ''
            assert '主板基准' in page.result_title.get()
            assert page._compare_ids == jobs
            assert page._history_rows[jobs[0]][0]['display']['number'] == 1
            from workbench.stop_research import MODEL as STOP_MODEL
            from workbench.stop_research_service import load_experiment
            gc.collect()
            baseline=service.submit('backtest',dict(execution_model=LEGACY_MODEL,
                purpose=ITERATION_BASELINE_PURPOSE,baseline_source_job=jobs[0]))
            assert wait_for(store,baseline)['status']=='completed'
            page._refresh_history()
            assert baseline not in page.receipts.values()
            experiment=service.submit('backtest',dict(execution_model=STOP_MODEL,source_job=baseline))
            assert wait_for(store,experiment)['status']=='completed'
            iteration=window.strategy_iteration
            assert iteration.samples.winfo_toplevel() is window
            iteration.service=service
            window._switch_section('strategy')
            window.update()
            iteration._load(experiment)
            window.update()
            assert iteration.rows and iteration.report['source_job']==baseline
            for geometry in ('1800x1100','1280x760'):
                window.geometry(geometry);window.update()
                assert iteration.run.winfo_rootx()+iteration.run.winfo_width()<=window.winfo_rootx()+window.winfo_width()
                assert iteration.chart.winfo_width()>350
                assert iteration.samples.winfo_width()>300
            assert iteration.samples.get_children()
            iteration.group.set('无法对照');iteration._fill_rows();window.update()
            assert iteration.samples.get_children()
            assert load_experiment(store,experiment)[1]['excluded']>0
            with patch('gui.afterhours.messagebox.askyesno', return_value=False):
                page._delete_history()
            assert jobs[0] in page._history_rows
            with patch('gui.afterhours.messagebox.askyesno', return_value=True):
                page._delete_history()
                assert jobs[0] not in page._history_rows and page._shown_job == jobs[1]
                assert page._compare_ids == [jobs[1]]
                page._delete_history()
            assert not page.records and not page.report and not page.tree.get_children()
            assert page.result_title.get() == '暂无回测记录'
            page._restore_history_dialog()
            window.update()
            restore_dialog = [w for w in page.winfo_children() if w.winfo_class() == 'Toplevel'][-1]
            table = next(w for w in restore_dialog.winfo_children() if isinstance(w, __import__('ttkbootstrap').Treeview))
            table.selection_set(jobs[0])
            window.update()
            next(w for w in restore_dialog.winfo_children() if isinstance(w, __import__('ttkbootstrap').Button)).invoke()
            assert page._shown_job == jobs[0] and '主板基准' in page.result_title.get()
            assert page._history_rows[jobs[0]][0]['display']['number'] == 1
        finally:
            service.pool.shutdown()
    finally:
        window.destroy()


@pytest.mark.native_process
def test_latest_research_on_both_desktops(tmp_path):
    from workbench.store import dumps

    store = Store(tmp_path)
    window = AplusMainWindow(store=store)
    try:
        window.state('normal')
        window.geometry('1150x650')
        for section in ('afterhours', 'strategy'):
            window._switch_section(section)
            window.update()
            assert not window._pages[section].latest_research.winfo_ismapped()

        note = dict(hypothesis='回放假设', conclusion='第一行\n完整第二行', next_step='下一轮', author='研究员',
                    date='2026-11-21')
        for job, model in [('recorded', LEGACY_MODEL), ('old', MODEL)]:
            report = summarize_replay([])
            report.update(execution_model=model, start='2026-10-01', end='2026-10-31', processed_datasets=1, requested_datasets=1,
                          coverage_warnings=[], errors=[], real_data=False, records_path='test-records.json',
                          assumptions={'holding_bars': 30})
            store.write_artifact(report['records_path'], b'[]')
            store.execute('INSERT INTO jobs(id,kind,status,created,spec,result) VALUES(?,?,?,?,?,?)',
                          (job, 'backtest', 'completed', '2026-11-01T01:00:00+00:00', '{}', dumps(report)))

        window._switch_section('afterhours')
        page = window.afterhours
        geometry = lambda widget: (widget.winfo_x(), widget.winfo_y(), widget.winfo_width(), widget.winfo_height())
        window.update()
        page._select_history('old')
        assert page._shown_job == 'old'
        assert not page.research_note_header.winfo_manager()
        page._select_history('recorded')
        window.update()
        original = [geometry(widget) for widget in (page.run_button, page.status_label)]

        def save_note(parent, initial, save):
            assert parent is page and initial == {}
            save(note)
            return Mock(result=True)

        with patch('gui.afterhours_workspace.ResearchNoteDialog', side_effect=save_note) as dialog:
            page.research_note_button.invoke()
            dialog.assert_called_once()
        store.rename_backtest('recorded', '旧版研究')
        window._switch_section('afterhours')
        window.update()
        assert [geometry(widget) for widget in (page.run_button, page.status_label)] == original
        for section in ('afterhours', 'strategy'):
            page._select_history('old')
            window._switch_section(section)
            window.update()
            active = window._pages[section]
            summary = active.latest_research
            assert summary.winfo_ismapped()
            assert summary.cget('text') == '最新研究 · 01 · 旧版研究 · 2026-11-21 · 第一行'
            assert summary.winfo_y() + summary.winfo_height() <= active._research_canvas.winfo_y()
            summary.invoke()
            window.update()
            assert page.winfo_ismapped() and not window.strategy_iteration.winfo_ismapped()
            assert page._shown_job == 'recorded' and '旧版研究' in page.result_title.get()
            assert page.research_note_header.winfo_ismapped()
            assert page.research_conclusion.cget('text') == note['conclusion']
            for field in ('hypothesis', 'next_step', 'author', 'date'):
                assert note[field] in page.research_details.cget('text')

        store.set_backtest_deleted('recorded')
        for section in ('afterhours', 'strategy'):
            window._switch_section(section)
            window.update()
            assert not window._pages[section].latest_research.winfo_ismapped()
    finally:
        window.destroy()


@pytest.mark.native_process
def test_latest_research_scrolls_to_head_and_long_note_reachable(tmp_path):
    from workbench.store import dumps

    store = Store(tmp_path)
    window = AplusMainWindow(store=store)
    try:
        window.state('normal')
        window.geometry('1150x650')
        long_conclusion = '\n'.join(f'结论第{i:02d}行内容' for i in range(1, 56))
        assert len(long_conclusion) <= 500
        note = dict(hypothesis='回放假设', conclusion=long_conclusion, next_step='下一轮', author='研究员',
                    date='2026-11-21')
        report = summarize_replay([])
        report.update(execution_model=MODEL, start='2026-10-01', end='2026-10-31', processed_datasets=1, requested_datasets=1,
                      coverage_warnings=[], errors=[], real_data=False, records_path='test-records.json',
                      assumptions={'holding_bars': 30})
        store.write_artifact(report['records_path'], b'[]')
        store.execute('INSERT INTO jobs(id,kind,status,created,spec,result) VALUES(?,?,?,?,?,?)',
                      ('recorded', 'backtest', 'completed', '2026-11-01T01:00:00+00:00', '{}', dumps(report)))
        window._switch_section('afterhours')
        page = window.afterhours
        window.update()
        page._select_history('recorded')
        window.update()
        store.set_backtest_research_note('recorded', note)
        page._refresh_history()
        page._select_history('recorded')
        window.update()
        assert page.research_note_header.winfo_ismapped()
        canvas = page._research_canvas
        scroll_height = int(float(canvas.cget('scrollregion').split()[3]))
        assert scroll_height >= page._research_body.winfo_reqheight()
        conclusion = page.research_conclusion
        conclusion_bottom = (conclusion.winfo_rooty() - canvas.winfo_rooty()
                             + canvas.canvasy(0) + conclusion.winfo_height())
        assert conclusion_bottom <= scroll_height
        window.geometry('1000x650')
        window.update()
        canvas.yview_moveto(1.0)
        canvas.xview_moveto(1.0)
        window.update()
        assert canvas.yview()[0] > 0
        assert canvas.xview()[0] > 0
        window._switch_section('strategy')
        window.update()
        summary = window._pages['strategy'].latest_research
        assert summary.winfo_ismapped()
        summary.invoke()
        window.update()
        assert page.winfo_ismapped() and not window.strategy_iteration.winfo_ismapped()
        assert page._shown_job == 'recorded'
        assert canvas.yview()[0] == 0.0
        assert canvas.xview()[0] == 0.0
        conclusion_left = conclusion.winfo_rootx() - canvas.winfo_rootx()
        assert 0 <= conclusion_left < canvas.winfo_width()
    finally:
        window.destroy()


def test_replay_direct_draw_supersedes_fit_timer():
    from types import SimpleNamespace
    from gui.afterhours import AfterhoursPage
    from gui.replay_navigation import ReplayNavigation
    from tests.test_closed_chart import check_chart_timers

    loop = tk.Tcl()
    page = AfterhoursPage.__new__(AfterhoursPage)
    page.after, page.after_cancel = loop.after, loop.after_cancel
    page.update_idletasks = loop.update_idletasks
    page._poll_id = loop.after(60000, lambda: None)
    page._fit_after = page._preview_after = None
    page.chart = Mock()
    page.chart_navigation = ReplayNavigation(page.chart, page._schedule_fit)
    page._trade = {'events': [{'date': '2026-09-29', 'text': '回放'}]}
    page._event_index = 0
    page.event_text, page.posthoc = Mock(), Mock()
    page._render_image = Mock()
    with patch('PIL.ImageTk.PhotoImage'):
        check_chart_timers(loop, page.chart, page.chart_navigation, page._render_image,
                           page._schedule_fit, page._draw,
                           lambda: page._destroyed(SimpleNamespace(widget=page)))
