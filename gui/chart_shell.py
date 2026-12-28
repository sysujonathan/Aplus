"""Launch the production chart in an isolated native WebView window."""
from __future__ import annotations

import atexit
import importlib.util
import hashlib
import json
import logging
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import time
import uuid

from .chart_bridge import ChartBridge, workspace_boot


ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "docs" / "prototypes" / "tv-workspace"


class ChartCloseGuard:
    """Keep the page alive until its queued Store writes have acknowledged."""

    def __init__(self, window, bridge):
        self.window = window
        self.allow_close = False
        self.flushing = False
        self.bridge = bridge
        self.request_token = None
        self.handoff_request = self.confirmed_handoff = None
        self._lock = threading.Lock()
        bridge._close_window = self.confirmed_finish
        bridge._cancel_close = self.failed

    def request(self):
        with self._lock:
            if self.allow_close:
                return True
            if not self.flushing:
                self.flushing = True
                self.request_token = (getattr(self.bridge, 'close_token', None)
                                      if getattr(self.bridge, 'close_requested', False)
                                      else getattr(self.bridge, 'active_token', None))
                self.handoff_request = getattr(self.bridge, 'exit_handoff', None)
                self.confirmed_handoff = None
                threading.Thread(target=self._flush, daemon=True).start()
        return False

    def _flush(self):
        try:
            installed = self.window.evaluate_js(
                "typeof window.aplusFlushAndClose === 'function' ? "
                "(window.aplusFlushAndClose(), true) : false"
            )
            # No script means the chart has not accepted edits yet.
            if not installed:
                self.finish()
        except Exception:
            self.failed()

    def failed(self):
        self.cancel()
        if self.window.create_confirmation_dialog(
            "图表尚未确认保存", "最后的修改尚未确认保存。是否放弃未保存的修改并关闭？取消将保留窗口。"
        ):
            self.finish()

    def finish(self):
        with self._lock:
            self.allow_close = True
        self.window.destroy()

    def confirmed_finish(self):
        # Only the page's successful flush callback can certify a handoff.
        # Missing JS and explicit discard may still close normally, but the
        # parent then waits for process exit as before.
        with self._lock:
            if (self.flushing and self.handoff_request is not None
                    and self.handoff_request == getattr(self.bridge, 'exit_handoff', None)):
                self.confirmed_handoff = self.handoff_request
        self.finish()

    def cancel(self):
        with self._lock:
            self.flushing = False
            self.handoff_request = self.confirmed_handoff = None


def _remove_exit_handoff(session):
    try:
        session.with_suffix('.exit-handoff.json').unlink(missing_ok=True)
    except OSError:
        logging.getLogger(__name__).warning('退出回执清理失败', exc_info=True)


def _publish_exit_handoff(session, handoff):
    from .chart_embed import cleanup_embedded_ipc
    try:
        cleanup_embedded_ipc(session, include_handoff=False)
        token, request_id = handoff
        _write_json(session.with_suffix('.exit-handoff.json'), dict(token=token, id=request_id))
    except OSError:
        # Fail closed: the parent still has its original process-exit path.
        logging.getLogger(__name__).warning('无法交接图表退出清理', exc_info=True)


def _register_exit_handoff(session, window, guard, bridge):
    handoff = guard.confirmed_handoff
    if (handoff is not None and handoff == bridge.exit_handoff and guard.allow_close
            and guard.request_token == handoff[0] and window.events.closed.is_set()):
        # atexit runs after the remaining Python transport threads exit. This
        # callback is registered after WebView returns, so it precedes the
        # earlier Python.NET unload callback; no session writes follow it.
        atexit.register(_publish_exit_handoff, session, handoff)


def webview_available():
    return importlib.util.find_spec("webview") is not None


def _write_json(path, value):
    from .chart_embed import atomic_json
    atomic_json(path, value)


def launch_chart_workspace(store, **context):
    """Open a separate process so Tk and WebView keep independent UI loops."""
    if not webview_available():
        return None
    boot = workspace_boot(store, context)
    session = store.root / "chart_sessions" / f"{uuid.uuid4().hex}.json"
    status = session.with_suffix(".status.json")
    _write_json(session, {"runtime_root": str(store.root), "boot": boot})
    from workbench.process_entry import chart_command
    command = chart_command(session)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    try:
        process = subprocess.Popen(command, cwd=ROOT, creationflags=flags)
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            if status.exists():
                result = json.loads(status.read_text(encoding="utf-8"))
                status.unlink(missing_ok=True)
                if result.get("ready"):
                    return process
                raise RuntimeError(result.get("error") or "本机 WebView 启动失败")
            if process.poll() is not None:
                raise RuntimeError("本机 WebView 在显示图表前已经退出")
            time.sleep(.05)
        return process
    except Exception:
        session.unlink(missing_ok=True)
        status.unlink(missing_ok=True)
        raise


def _materialize_page(session, boot):
    target = session.with_suffix("")
    target.mkdir(parents=True, exist_ok=True)
    if boot is None:
        page = target / 'index.html'
        page.write_text('''<!doctype html><meta charset="utf-8"><style>
body{background:#0b0b0b;color:#a9abb3;font:15px "Segoe UI";display:grid;place-items:center;height:95vh}
</style><p>从候选或自选列表选择标的，在此图上继续分析</p><script>
let switching=false;
window.aplusSwitchContext=async()=>{if(switching)return;switching=true;try{
 const r=await window.pywebview.api.activate_context();location.replace(location.pathname+'?chart='+r.token);
}catch(e){switching=false;await window.pywebview.api.cancel_context_switch(String(e));}};
window.aplusFlushAndClose=()=>window.pywebview.api.finish_close();</script>''', encoding='utf-8')
        return page, target
    for name in ("chart-xabcd.js", "prototype.css", "historical-bars-v2.js", "prototype.js",
                 "chart-session-profile.js", "session-profile-view.js",
                 "chart-pitchfork.js", "chart-fib-channel-fan.js", "chart-gann.js", "chart-coordinates.js", "chart-indicators.js", "chart-position.js", "chart-range.js", "chart-volume-profile.js",
                 "chart-annotation-export.js", "drawing-settings.js", "drawing-quickbar.js", "chart-price-movement.js", "price-movement-view.js",
                 "prototype-interactions.js", "production-controls.js", "chart-palette.js", "workspace-controls.js"):
        shutil.copyfile(ASSETS / name, target / name)
    for name in ("chart-technical-studies.js", "technical-study-panes.js", "chart-replay-practice.js", "custom-minute-view.js", "price-note-drawing.js"):
        shutil.copyfile(ASSETS / name, target / name)
    shutil.copyfile(ASSETS / "chart-fib-time.js", target / "chart-fib-time.js")
    chart_script = (target / "prototype.js").read_text(encoding="utf-8")
    chart_script = chart_script.replace("const bars = [", "const demoBars = [", 1)
    chart_script = chart_script.replace(
        "bars.unshift(...window.prototypeEarlierBars);",
        "const bars = window.APLUS_CHART_BOOT?.bars?.length ? "
        "window.APLUS_CHART_BOOT.bars : demoBars;\n"
        "if (!window.APLUS_CHART_BOOT?.production) bars.unshift(...window.prototypeEarlierBars);",
        1,
    )
    (target / "prototype.js").write_text(chart_script, encoding="utf-8")
    shutil.copyfile(ASSETS / 'chart-profile-periods.js', target / 'chart-profile-periods.js')
    html = (ASSETS / "index.html").read_text(encoding="utf-8")
    # JSON loses Python aliases. Recreate a separate mutable display array
    # before prototype.js runs, keeping series intact across period changes.
    wire = dict(boot)
    if wire.get('bars') == wire.get('series', {}).get(wire.get('timeframe')) and wire.get('bars'):
        del wire['bars']
    encoded = json.dumps(wire, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    for name in ("chart-regression-channel.js", "regression-channel.css"):
        shutil.copyfile(ASSETS / name, target / name)
    html = html.replace(
        "<script>window.tvPrototypeV2 = true;</script>",
        f"<script>window.tvPrototypeV2 = true;window.APLUS_CHART_BOOT={encoded};"
        "if(!window.APLUS_CHART_BOOT.bars && window.APLUS_CHART_BOOT.series)"
        "window.APLUS_CHART_BOOT.bars=window.APLUS_CHART_BOOT.series[window.APLUS_CHART_BOOT.timeframe]?.slice();</script>",
    )
    html = html.replace("A+ 图表工作台高保真原型", "A++ 图表工作区")
    html = html.replace('</body>', '<script src="workspace-controls.js"></script></body>')
    from workbench.branding import application_icon
    shutil.copyfile(application_icon(), target / 'app.ico')
    shutil.copyfile(ASSETS / 'chart-data-window.js', target / 'chart-data-window.js')
    shutil.copyfile(ASSETS / 'public-footprint-view.js', target / 'public-footprint-view.js')
    shutil.copyfile(ASSETS / 'estimated-footprint-view.js', target / 'estimated-footprint-view.js')
    if boot.get('embedded'):
        html = html.replace('<body>', '<body class="embedded">')
    # The same slot reloads after switching symbols. Give changed assets new
    # URLs so WebView cannot combine cached old scripts with a fresh document.
    build = hashlib.sha256(b''.join(path.read_bytes() for path in sorted(target.iterdir())
                                   if path.suffix in {'.js', '.css'})).hexdigest()[:16]
    html = re.sub(r'((?:src|href)=")([^"?]+\.(?:js|css))(?:\?[^"}]+)?"',
                  lambda match: f'{match[1]}{match[2]}?build={build}"', html)
    page = target / "index.html"
    page.write_text(html, encoding="utf-8")
    return page, target


def run_session(session_path):
    session = Path(session_path).resolve()
    status = session.with_suffix(".status.json")
    generated = None
    token = None
    try:
        payload = json.loads(session.read_text(encoding="utf-8"))
        if payload.get('es_watch') is True:
            from .es_watch_chart import run_es_view
            run_es_view(session, payload['parent_hwnd'])
            return
        token = payload.get('token', 0)
        if payload.get('parent_hwnd'):
            from .chart_embed import adopt_parent_dpi
            adopt_parent_dpi(payload['parent_hwnd'])
        import webview
        from workbench.store import Store
        store = Store(payload["runtime_root"])
        embedded = bool(payload.get('parent_hwnd'))
        if embedded:
            from .chart_embed import ChartSessionBridge, run_embedded_transport, run_embedded_close_recovery
            # Register before WebView initializes Python.NET, so removal comes
            # after its unload. The token/nonce protects against stale receipts.
            atexit.register(_remove_exit_handoff, session)
            bridge = ChartSessionBridge(store, payload['boot'], lambda boot: _materialize_page(session, boot))
            bridge.active_token = payload.get('token', 0)
        else:
            bridge = ChartBridge(store, payload["boot"])
        page, generated = _materialize_page(session, bridge.bootstrap())
        title = 'A++ 主图' if embedded else f"A++ 图表工作区 · {payload['boot']['name']} {payload['boot']['displaySymbol']}"
        window = webview.create_window(title, page.as_uri(), js_api=bridge, width=1500, height=940,
                                       min_size=(200, 200) if embedded else (480, 360),
                                       frameless=embedded, easy_drag=False, hidden=embedded,
                                       background_color="#0b0b0b")
        close_guard = ChartCloseGuard(window, bridge)
        from .chart_snapshot import copy_chart_png, copy_snapshot_link, local_chart_png, open_snapshot_in_browser, save_chart_png
        from .chart_share import SnapshotUI
        def choose_share_file(kind, filename):
            if kind == 'open':
                return window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=False,
                                                  file_types=('Aplus 固定快照 (*.apchart)',))
            return window.create_file_dialog(webview.FileDialog.SAVE, save_filename=filename,
                      file_types=(('只读网页 (*.html)' if kind == 'html' else 'Aplus 固定快照 (*.apchart)'),))
        share_ui = SnapshotUI(bridge, embedded, choose_share_file)
        window.expose(share_ui.preview_chart_share, share_ui.open_chart_share, share_ui.save_chart_share)
        bridge._copy_snapshot = lambda data: copy_chart_png(data, int(window.native.Handle.ToInt64()))
        def save_snapshot(data, filename, session_token=None):
            if embedded:
                bridge._check_token(session_token)
            return save_chart_png(data, filename, lambda name: window.create_file_dialog(
                webview.FileDialog.SAVE, save_filename=name, file_types=('PNG 图片 (*.png)',)))
        def local_snapshot(data, action, session_token=None):
            if embedded:
                bridge._check_token(session_token)
            if action not in ('link','open'):
                raise ValueError('快照操作无效')
            uri = local_chart_png(data, store.root)
            if action == 'link':
                return copy_snapshot_link(uri, int(window.native.Handle.ToInt64()))
            return {'ok': open_snapshot_in_browser(uri)}
        def save_chart_data(data, session_token=None):
            from .chart_export import save_chart_csv

            if embedded:
                bridge._check_token(session_token)
            def choose(name):
                return window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name,
                                                 file_types=('CSV 数据 (*.csv)',))
            if isinstance(data, dict) and data.get('kind') == 'tencentEstimatedFootprint':
                from .estimated_footprint import export
                def selected(token):
                    return bool(window.evaluate_js('Boolean(window.AplusEstimatedFootprint?.selected(' + json.dumps(token) + '))'))
                return export(bridge, data, choose, session_token, selected)
            if isinstance(data, dict) and data.get('kind') == 'officialBtcFootprint':
                from .chart_export import export_official_footprint
                return export_official_footprint(bridge, data, choose, session_token)
            return save_chart_csv(data, choose)

        def save_chart_annotations(data, session_token=None):
            from .chart_annotation_export import save_chart_annotations as save_annotations

            def choose(name):
                if embedded:
                    bridge._check_token(session_token)
                path = window.create_file_dialog(webview.FileDialog.SAVE, save_filename=name,
                                                 file_types=('标注 CSV (*.csv)',))
                if embedded and path:
                    bridge._check_token(session_token)
                return path

            return save_annotations(data, choose)

        window.expose(save_snapshot, local_snapshot, save_chart_data, save_chart_annotations)
        if embedded:
            def cancelled():
                request_token = close_guard.request_token
                close_guard.failed()
                if not close_guard.allow_close:
                    if request_token == bridge.close_token:
                        bridge.close_requested = False
                    _write_json(status, {'scope': 'page', 'token': request_token, 'closeCancelled': True})
            bridge._cancel_close = cancelled
        window.events.closing += close_guard.request
        def loaded():
            if embedded:
                bridge.busy = False
            _write_json(status, {'scope': 'page', 'ready': True, 'token': getattr(bridge, 'active_token', 0)})
            if embedded and bridge.close_requested:
                # A close requested during page replacement must flush the new
                # page too; the old document was already acknowledged.
                close_guard.cancel()
                window.destroy()
        window.events.loaded += loaded
        def start_embedded():
            try:
                if not window.events.loaded.wait(30):
                    raise TimeoutError('交互图表页面加载超时；未写入或删除分析对象')
                # Parent before showing, so no detached window flashes on stock selection.
                from .chart_embed import NativeChild
                native = NativeChild(int(window.native.Handle.ToInt64()), payload['parent_hwnd'])
                window.show()
                run_embedded_transport(window, bridge, session, payload['parent_hwnd'], native)
            except Exception as exc:
                try:
                    _write_json(status, {'scope': 'process', 'token': getattr(bridge, 'active_token', token), 'ready': False, 'error': str(exc)})
                finally:
                    run_embedded_close_recovery(window, bridge, session)
        from workbench.branding import application_icon
        webview.start(start_embedded if embedded else None, gui="edgechromium", debug=False, private_mode=True,
                      storage_path=str(session.with_suffix('.webview')),
                      icon=str(application_icon()))
        if embedded:
            _register_exit_handoff(session, window, close_guard, bridge)
    except Exception as exc:
        _write_json(status, {'scope': 'process', 'token': token, "ready": False, "error": str(exc)})
        raise
    finally:
        if generated is not None:
            shutil.rmtree(generated, ignore_errors=True)
        session.unlink(missing_ok=True)


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        raise SystemExit("usage: python -m gui.chart_shell <session.json>")
    run_session(args[0])


if __name__ == "__main__":
    main()
