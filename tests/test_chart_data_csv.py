import csv
from pathlib import Path
import shutil
import subprocess

import pandas as pd
import pytest

from gui.chart_export import FIELDS, compatible_chart_csv, save_chart_csv


def test_csv_preserves_precision_blanks_chinese_and_formula_safe_labels(tmp_path):
    data = dict(symbol='sh.513000', period='m1', indicators=['EMA 20 close', ' =1+1'],
                rows=[['2026-12-04 14:25', 2.135, 2.136, 2.134, 2.135, None,
                       '腾讯分钟行情', '不复权', '回放', '缺失', 2.1351234567, -1]])
    destination = tmp_path / '导出.csv'
    names = []
    result = save_chart_csv(data, lambda name: names.append(name) or [destination])
    assert result == {'ok': True, 'rows': 1}
    assert names == ['Aplus-sh.513000-m1.csv']
    assert destination.read_bytes().startswith(b'\xef\xbb\xbf')
    with destination.open(encoding='utf-8-sig', newline='') as source:
        header, row = csv.reader(source)
    assert header == [*FIELDS, 'EMA 20 close', "' =1+1"]
    assert row == ['2026-12-04 14:25', 'sh.513000', 'm1', '2.135', '2.136', '2.134', '2.135',
                   '', '腾讯分钟行情', '不复权', '回放', '缺失', '2.1351234567', '-1']


def test_cancel_or_invalid_export_leaves_existing_file_untouched(tmp_path):
    target = tmp_path / 'chart.csv'
    target.write_text('previous', encoding='utf-8')
    data = dict(symbol='sh.513000', period='m1', indicators=[], rows=[['bad row']])
    assert save_chart_csv(data, lambda _filename: '') == {'ok': False}
    with pytest.raises(ValueError, match='列数'):
        save_chart_csv(data, lambda _filename: target)
    assert target.read_text(encoding='utf-8') == 'previous'
    assert list(tmp_path.iterdir()) == [target]


def test_compatible_chart_exports_configured_shift_and_missing_volume():
    frame = pd.DataFrame(dict(date=['2026-12-03', '2026-12-04'], open=[10, 12], high=[12, 14],
                             low=[10, 12], close=[11, 13], volume=[0, float('nan')]))
    settings = dict(ema=True, ema_length=3, ema_source='high', ema_offset=1)
    data = compatible_chart_csv(frame, 'sh.600000', 'daily', 'tickflow', '前复权', settings, replay=True)
    assert data['indicators'] == ['EMA 3 high']
    assert data['rows'][0][5] == 0 and pd.isna(data['rows'][0][-1])
    assert data['rows'][1][5:] == [None, 'tickflow', '前复权', '回放', '缺失', 12.]
    hidden = compatible_chart_csv(frame, 'sh.600000', 'daily', 'tickflow', '前复权', {'ema': False})
    assert not hidden['indicators'] and all(len(row) == 10 for row in hidden['rows'])


def test_web_chart_export_uses_loaded_rows_and_replay_cutoff():
    node = shutil.which('node')
    if not node:
        pytest.skip('Node.js is required for chart script tests')
    script = Path(__file__).with_name('chart_data_csv.cjs')
    result = subprocess.run([node, str(script)], capture_output=True, text=True,
                            encoding='utf-8', timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
