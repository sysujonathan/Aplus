"""Read-only, revision-bound locator within the existing private PA folder."""
from hashlib import sha256
import hmac
import json
import re

PREFIX = 'aplus-pa:1:'
REF = re.compile(r'aplus-pa:1:([A-Za-z0-9_-]{1,180}):([a-f0-9]{64})', re.ASCII)


def resolve_reference(space, mode, value, image_index=0):
    # This is a locator, not a secret or grant. Only a known ID inside the
    # pre-authorized PA team folder is ever looked up. No user-supplied URLs.
    if not isinstance(value, str):
        raise ValueError('团队引用无效')
    if mode == 'make':
        if not re.fullmatch(r'shared:[A-Za-z0-9_-]{1,180}', value, re.ASCII):
            raise ValueError('只有已发布的团队案例可以生成只读引用')
        case_id, expected = value, None
    elif mode == 'open' and (match := REF.fullmatch(value)):
        case_id, expected = 'shared:' + match[1], match[2]
    else:
        raise ValueError('团队引用无效；不接受文件路径或外部网址')
    if not space.status().get('cached'):
        raise ValueError('请连接有权访问指定 PA 目录的账号，并刷新一次公共案例')
    space.drive.identity(True)
    c = space.sync_case(case_id, public_only=True)
    if c.get('hidden') or c.get('visibility_conflict') or c.get('revision_conflict'):
        raise ValueError('该案例已下架或版本有冲突，不能通过引用查看')
    # Project explicitly; do not return notes, private records, attachment
    # paths, OAuth identity, case-management actions, or image download URLs.
    public = {k: c[k] for k in ('title', 'memory', 'symbol', 'timeframe', 'market', 'keywords', 'updated', 'data_kind')}
    public['author'] = c['contributor']['name']
    public['image_count'] = c['image_count']
    # Restoration after hiding a case creates a new visibility revision.
    # An earlier reference must not silently become valid again.
    version = sha256(json.dumps([c['global_id'], c['revision_version'], c['visibility_version'],
                                 public, [i['sha256'] for i in c['images']]],
                                ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if expected is not None and not hmac.compare_digest(expected, version):
        raise ValueError('该引用所指版本已变更；请索取新引用，未跳到最新版本')
    result = {'reference': PREFIX + case_id[7:] + ':' + version, 'view': public}
    if mode == 'open':
        if type(image_index) is not int or not 0 <= image_index < c['image_count']:
            raise ValueError('案例图片序号无效')
        result['image_index'] = image_index
        result['preview_bytes'] = space.image(case_id, c['images'][image_index]['id'], thumbnail=image_index == 0)
    return result
