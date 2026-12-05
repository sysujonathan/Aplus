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


@pytest.mark.parametrize('settings', [
    {'ema_length':0}, {'volume':'yes'}, {'strategy_visible':False},
    {'extra_emas':[{'length':60,'color':'red'}]},
    {'extra_emas':[{'length':60,'color':'#bda0ff'}]*5},
])
def test_only_valid_display_settings_enter_template(tmp_path, settings):
    store = Store(tmp_path)
    with pytest.raises(ValueError, match='模板设置无效'):
        change_indicator_template(store, '样例', settings, 0)
    assert read_indicator_templates(store)['data'] == {}
