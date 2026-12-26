import pytest

from workbench.indicator_templates import change_indicator_template, read_indicator_templates
from workbench.store import Store


def test_templates_reopen_and_use_revision_checks(tmp_path):
    store = Store(tmp_path)
    initial = read_indicator_templates(store)
    settings = {'ema':True, 'ema_length':20, 'volume':True,
                'extra_emas':[{'length':60,'color':'#bda0ff'}]}
    saved = change_indicator_template(store, '双均线', settings, initial['revision'])
    reopened = Store(tmp_path)
    assert read_indicator_templates(reopened)['data'] == {'双均线': settings}
    with pytest.raises(ValueError, match='另一窗口'):
        change_indicator_template(reopened, '双均线', None, initial['revision'])
    assert change_indicator_template(reopened, '双均线', None, saved['revision'])['data'] == {}
    assert not store.rows("SELECT value FROM meta WHERE key LIKE 'chart_workspace:%'")


def test_template_preserves_technical_studies_and_confirmation(tmp_path):
    store = Store(tmp_path)
    settings = {'technical_studies': {
        'rsi': {'enabled': True, 'length': 9, 'timeframe': 'weekly', 'waitClose': True,
                'divergence': True, 'pivotRight': 3, 'pivotMin': 4, 'pivotMax': 40},
        'macd': {'enabled': False, 'fast': 5, 'slow': 10, 'signalColor': '#dedede'},
        'bollinger': {'factor': 2.5, 'paneOrder': 3, 'scalePct': 150, 'collapsed': False},
        'dmi': {'length': 14, 'smooth': 9, 'paneOrder': 1},
        'obv': {'collapsed': True},
        'ichimoku': {'enabled': True, 'conversion': 8, 'base': 22, 'spanB': 45, 'displacement': 20},
        'weeklyPivots': {'enabled': True, 'timeframe': 'chart', 'color': '#aabbcc'},
        'dailyPivots': {'enabled': True, 'timeframe': 'chart', 'color': '#aabbcc'},
        'monthlyPivots': {'enabled': False, 'timeframe': 'chart', 'color': '#aabbcc'},
        'cci': {'length': 20, 'source': 'hlc3', 'color': '#72a7fc'},
        'atr': {'method': 'wma', 'timeframe': 'm240', 'waitClose': False},
        'stochastic': {'smooth': 2, 'lower': 15, 'upper': 85},
    }}
    change_indicator_template(store, '副图组合', settings, 0)
    assert read_indicator_templates(Store(tmp_path))['data']['副图组合'] == settings


@pytest.mark.parametrize('settings', [
    {'ema_length':0}, {'volume':'yes'}, {'strategy_visible':False},
    {'extra_emas':[{'length':60,'color':'red'}]},
    {'extra_emas':[{'length':60,'color':'#bda0ff'}]*5},
    {'technical_studies': {'sma': {'length': 0}}},
    {'technical_studies': {'ichimoku': {'displacement': 0}}},
    {'technical_studies': {'ichimoku': {'timeframe': 'weekly'}}},
    {'technical_studies': {'weeklyPivots': {'waitClose': False}}},
    {'technical_studies': {'dailyPivots': {'waitClose': False}}},
    {'technical_studies': {'monthlyPivots': {'timeframe': 'weekly'}}},
    {'technical_studies': {'weeklyPivots': {'displacement': 20}}},
    {'technical_studies': {'bollinger': {'factor': float('nan')}}},
    {'technical_studies': {'dmi': {'scalePct': 0}}},
    {'technical_studies': {'mfi': {'paneOrder': True}}},
    {'technical_studies': {'obv': {'length': 99}}},
    {'technical_studies': {'script': {'enabled': True}}},
    {'technical_studies': {'rsi': {'waitClose': 'false'}}},
    {'technical_studies': {'rsi': {'timeframe': ['weekly']}}},
    {'technical_studies': {'rsi': {'upper': 20}}},
    {'technical_studies': {'rsi': {'source': 'volume'}}},
    {'technical_studies': {'rsi': {'pivotRight': 0}}},
    {'technical_studies': {'rsi': {'pivotMin': 11, 'pivotMax': 5}}},
    {'technical_studies': {'macd': {'fast': 26}}},
    {'technical_studies': {'atr': {'fast': 10}}},
    {'technical_studies': {'stochastic': {'signalColor': 'yellow'}}},
])
def test_only_valid_display_settings_enter_template(tmp_path, settings):
    store = Store(tmp_path)
    with pytest.raises(ValueError, match='模板设置无效'):
        change_indicator_template(store, '样例', settings, 0)
    assert read_indicator_templates(store)['data'] == {}
