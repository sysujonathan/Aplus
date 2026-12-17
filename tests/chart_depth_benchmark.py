"""Compare the same synthetic selection against a Git baseline in a temporary Store."""
from pathlib import Path
import json
import statistics
import subprocess
import sys
import tempfile
import time
import types

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd

from test_chart_history_paging import chart_fixture
from gui import chart_bridge, chart_shell
from workbench.market import load_dataset
from workbench import strategies


def baseline(module, revision):
    path = module.__name__.replace('.', '/') + '.py'
    source = subprocess.check_output(['git', 'show', f'{revision}:{path}'])
    old = types.ModuleType(module.__name__)
    old.__package__ = module.__package__
    old.__file__ = module.__file__
    exec(compile(source, path, 'exec'), old.__dict__)
    return old


def run(root, revision):
    _, context, bridge = chart_fixture(root)
    store = bridge.store
    frame, _ = load_dataset(store, context['record']['id'])
    frame = frame.iloc[:-12].copy()
    frame.attrs['code'] = context['code']
    context.update(display_frame=frame)
    variants = [(baseline(chart_bridge, revision), baseline(chart_shell, revision)),
                (chart_bridge, chart_shell)]
    samples = [[], []]
    for iteration in range(14):
        for i in (iteration % 2, 1 - iteration % 2):
            module, shell = variants[i]
            start = time.perf_counter()
            boot = module.workspace_boot(store, context)
            boot.update(embedded=True, sessionToken=1)
            page, _ = shell._materialize_page(root / 'selection.json', boot)
            elapsed = (time.perf_counter() - start) * 1000
            if iteration >= 3:
                samples[i].append(elapsed)
            if iteration == 13:
                data = page.read_text('utf8').split('window.APLUS_CHART_BOOT=', 1)[1]
                wire, end = json.JSONDecoder().raw_decode(data)
                assert wire['series']['daily'] == boot['bars']
                print(len(boot['bars']), 'bars, JSON bytes', len(data[:end].encode()),
                      'median ms', round(statistics.median(samples[i]), 2))
    delta = statistics.median(samples[1]) - statistics.median(samples[0])
    print('delta ms', round(delta, 2))
    assert delta <= 30
    old = baseline(strategies, revision)
    # Include a reproducible positive structural-gap selection as well as empty days.
    rng = np.random.default_rng(1)
    close = 10 * np.exp(rng.normal(.001, .025, 600).cumsum())
    opening = close * np.exp(rng.normal(0, .017, 600))
    sample = pd.DataFrame(dict(date=pd.bdate_range(end='2026-11-06', periods=600).strftime('%Y-%m-%d'),
                               open=opening, close=close, high=np.maximum(close, opening)*1.01,
                               low=np.minimum(close, opening)*.99, volume=10000))
    sample.attrs['code'] = context['code']
    results = []
    for engine in (old, strategies):
        assert len(engine.prepare_indicators(frame)) == 300
        active = [s for s in engine.catalog(store).values() if s.state == 'active' and 'daily' in s.timeframes]
        assert active
        signals = {}
        for count in (487, 488, 489, 550, 600):
            bars = sample.iloc[:count]
            for spec in active:
                signals[spec.id, bars.date.iloc[-1]] = engine.signal_at_end(spec, bars)
        results.append(signals)
    assert results[0] == results[1] and any(signals.values())
    print('identical signals', len(signals), 'candidates', sum(v is not None for v in signals.values()),
          'frozen', strategies.verify_frozen())


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder), sys.argv[1] if len(sys.argv) > 1 else 'HEAD')
