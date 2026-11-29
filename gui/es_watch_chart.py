"""Display the provider's public delayed ES chart in a separate browser process."""
import subprocess
import threading
import time
import tkinter as tk
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from workbench.external_quotes import ES_NAME
from workbench.process_entry import chart_command

from .chart_embed import EmbeddedChartHost, NativeChild, adopt_parent_dpi, atomic_json


ES_URL = 'https://www.futunn.com/futures/ESMAIN-US?lang=zh-cn'
ES_CHART_TITLE = f'ES · {ES_NAME} · 富途牛牛（CME）· 延迟 10 分钟'
LOAD_TIMEOUT = 20


def is_es_page(url):
    page = urlsplit(url)
    return (page.scheme, page.netloc, page.path) == ('https', 'www.futunn.com', '/futures/ESMAIN-US')


class ESChartController:
    def __init__(self, panel):
        self.panel = panel
        self.container = self.session = self.process = self.timer = None
        panel._title_var.set(ES_CHART_TITLE)
        self.refresh()

    def refresh(self):
        self.close()
        panel = self.panel
        if not EmbeddedChartHost.available():
            panel.chart_label.configure(text='本机图表组件不可用。可点击「富途 ↗」查看延迟图表。')
            return
        # The browser lives in its own container, separate from the chart editor.
        self.container = tk.Frame(panel.chart_frame, background='#0b0b0b')
        self.container.grid(row=0, column=0, sticky=tk.NSEW)
        self.container.tkraise()
        tk.Label(self.container, text='正在打开 ES 延迟图表…', background='#0b0b0b',
                 foreground='#c6ced9').place(relx=.5, rely=.5, anchor=tk.CENTER)
        self.session = panel.store.root / 'chart_sessions' / f'es-{uuid.uuid4().hex}.json'
        try:
            atomic_json(self.session, dict(es_watch=True, parent_hwnd=self.container.winfo_id()))
            self.process = subprocess.Popen(chart_command(self.session),
                cwd=Path(__file__).resolve().parents[1], creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError:
            self._unavailable()
            return
        self.timer = panel.after(200, self._poll)

    def _poll(self):
        self.timer = None
        if self.process.poll() is not None:
            self._unavailable()
        else:
            self.timer = self.panel.after(250, self._poll)

    def _unavailable(self):
        self.close()
        self.panel.chart_label.configure(text='ES 延迟图表暂不可用。可更新 K 线重试，或点击「富途 ↗」。')

    def close(self):
        if self.timer is not None:
            self.panel.after_cancel(self.timer)
            self.timer = None
        container, process = self.container, self.process
        self.container = self.process = None
        if container is not None and not container.winfo_exists():
            container = None
        if container is not None:
            container.grid_remove()
        if self.session is not None:
            self.session.unlink(missing_ok=True)
            self.session = None
        if container is not None:
            # Let WinForms dispose its browser before Tk deletes the parent HWND.
            def release_container():
                if process is not None and process.poll() is None:
                    container.after(100, release_container)
                else:
                    container.destroy()
            release_container()


def run_es_view(session, parent_hwnd):
    adopt_parent_dpi(parent_hwnd)
    import webview

    finished = threading.Event()
    window = webview.create_window(ES_CHART_TITLE, html='<html></html>', hidden=True, frameless=True,
                                   easy_drag=False, min_size=(1, 1), background_color='#0b0b0b')
    webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = False

    def show():
        from System import Action, InvalidOperationException
        from System.Windows.Forms import Application
        try:
            if not window.events.loaded.wait(LOAD_TIMEOUT) or not session.exists():
                return

            def configure_browser():
                browser = window.native.browser.webview.CoreWebView2
                browser.Settings.IsWebMessageEnabled = False

                def navigating(_sender, args):
                    args.Cancel = not is_es_page(str(args.Uri))

                def loaded(_sender, args):
                    if args.IsSuccess and is_es_page(str(browser.Source)):
                        finished.set()

                browser.NavigationStarting += navigating
                browser.NavigationCompleted += loaded
                browser.Navigate(ES_URL)

            window.native.Invoke(Action(configure_browser))
            deadline = time.monotonic() + LOAD_TIMEOUT
            while session.exists() and time.monotonic() < deadline:
                if finished.wait(.1):
                    native = NativeChild(int(window.native.Handle.ToInt64()), parent_hwnd)
                    window.show()
                    while session.exists() and native.fit():
                        time.sleep(.1)
                    break
        finally:
            try:
                window.destroy()
            except InvalidOperationException:
                # Closing the desktop can already have destroyed the child HWND.
                Application.Exit()

    webview.start(show, gui='edgechromium', debug=False, private_mode=True,
                  storage_path=str(session.with_suffix('.webview')))
