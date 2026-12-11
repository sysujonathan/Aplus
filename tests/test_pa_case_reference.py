import json

import pytest

from gui.growth_bridge import GrowthBridge
from tests.test_pa_collaboration import team, revise
from workbench.pa_shared import DriveError


def test_reference_round_trip_is_online_content_pinned_and_only_public_fields(team, monkeypatch):
    cloud, a, b, case_id, private, _ = team
    writes = cloud.writes
    def must_not_read_private(*args):
        raise AssertionError('a shared locator should never ask for the local account notebook')
    monkeypatch.setattr(a, 'personal', must_not_read_private)
    monkeypatch.setattr(b, 'personal', must_not_read_private)
    made = a.case_reference('make',case_id)
    ref = made['reference']
    assert ref.startswith('aplus-pa:1:') and 'ETHUSD' not in ref
    view = b.case_reference('open',ref)
    assert view['view']==made['view'] and view['preview_bytes'] and view['image_index']==0
    assert set(view['view'])=={'title','memory','symbol','market','timeframe','keywords','author','updated','data_kind','image_count'}
    assert '私密笔记' not in json.dumps(view['view'],ensure_ascii=False)
    assert cloud.writes==writes
    with pytest.raises(ValueError):
        a.case_reference('make',private['id'])
    with pytest.raises(ValueError):
        b.case_reference('open','https://not-a-pa-locator')
    with pytest.raises(ValueError):
        b.case_reference('open',ref,550)


def test_reference_never_opens_old_data_after_edit_hide_restore_or_revoked_access(team,monkeypatch):
    cloud, a, b, case_id, _, _=team
    old=a.case_reference('make',case_id)['reference']
    revise(a,case_id,'版本二')
    with pytest.raises(ValueError,match='版本已变更'):
        b.case_reference('open',old)
    new=a.case_reference('make',case_id)['reference']
    assert new!=old and b.case_reference('open',new)['view']['title']=='版本二'
    a.collaborate(case_id,'visibility',a.case(case_id)['visibility_version'],True)
    with pytest.raises(ValueError,match='下架|无权|不存在'):
        b.case_reference('open',new)
    a.collaborate(case_id,'visibility',a.case(case_id)['visibility_version'],False)
    with pytest.raises(ValueError,match='版本已变更'):
        b.case_reference('open',new)
    restored=a.case_reference('make',case_id)['reference']
    assert restored!=new
    assert b.case_reference('open',restored)['view']['title']=='版本二'
    cloud.offline=True
    with pytest.raises(ConnectionError):
        b.case_reference('open',restored)
    cloud.offline=False
    def denied():raise DriveError(403)
    monkeypatch.setattr(b.drive,'check_folder',denied)
    with pytest.raises(DriveError):
        b.case_reference('open',restored)
    assert not b.status()['cached']


def test_real_bridge_returns_a_bounded_preview_but_not_original_filenames_or_notes(team):
    _,a,b,case_id,_,_=team
    maker,reader=GrowthBridge(a.store),GrowthBridge(b.store)
    maker._drive=a.drive;reader._drive=b.drive
    made=maker.case_reference('make',case_id)
    assert made['ok'] and 'preview' not in made
    result=reader.case_reference('open',made['reference'])
    assert result['ok'] and result['preview'].startswith('data:image/jpeg;base64,')
    out=json.dumps(result,ensure_ascii=False)
    assert '测试.png' not in out and '不许上传的私密笔记' not in out and 'preview_bytes' not in out
