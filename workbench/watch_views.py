"""Named views of the existing watch pool. No duplicate plans, notes or prices."""
from copy import deepcopy
import csv
import io
import uuid
import math

from .external_quotes import watch_code

FLAGS = {'red': '#F36C79', 'blue': '#7BB4FF', 'green': '#59CEAA',
         'yellow': '#F3CD6C', 'purple': '#BDA0FF', 'cyan': '#76DDE3', 'pink': '#F1A1D4'}
COLUMNS = ('flag', 'number', 'code', 'name', 'price', 'change', 'percent', 'asof', 'state', 'notes', 'strategy', 'date')
DEFAULT_COLUMNS = ('flag', 'code', 'name', 'state', 'notes')


class WatchViews:
    def __init__(self, store):
        self.store = store
        self.reload()

    def reload(self):
        self.error = None
        try:
            saved = self.store.load_ui_preferences('watch_views') if self.store else {'revision': 0, 'data': {}}
            self._validate(saved['data'])
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            self.error = str(exc)
            saved = {'revision': 0, 'data': {}}
        self.revision = saved['revision']
        self.data = {'lists': [], 'active': 'all', 'flags': {}, 'order': {}, 'sections': {}, 'section_order': {},
                     'favorite_lists': [], 'columns': list(DEFAULT_COLUMNS), **deepcopy(saved['data'])}
        if self.data['active'] not in {'all', *[item['id'] for item in self.data['lists']]}:
            self.data['active'] = 'all'

    def save(self):
        if self.error:
            raise ValueError('自选表设置无法读取；原设置已保留，本次仅显示全部关注。请恢复设置备份后重试。')
        self._validate(self.data)
        if self.store:
            result = self.store.save_ui_preferences('watch_views', self.data, self.revision)
            self.revision = result['revision']

    @staticmethod
    def _validate(data):
        if not isinstance(data, dict):
            raise ValueError('自选表设置不是有效对象')
        lists = data.get('lists', [])
        if not isinstance(lists, list) or len(lists) > 100:
            raise ValueError('自选表数量无效')
        identities = set()
        for item in lists:
            if not isinstance(item, dict) or not isinstance(item.get('id'), str) or not item['id'] or item['id'] in identities:
                raise ValueError('自选表编号无效')
            identities.add(item['id'])
            WatchViews._name(item.get('name'))
            codes = item.get('codes')
            if not isinstance(codes, list) or len(codes) > 5000 or any(watch_code(code) != code for code in codes):
                raise ValueError('自选表代码无效')
        if not isinstance(data.get('active', 'all'), str):
            raise ValueError('当前自选表无效')
        favorites = data.get('favorite_lists', [])
        if (not isinstance(favorites, list)
                or any(not isinstance(item, str) or item not in identities for item in favorites)
                or len(set(favorites)) != len(favorites)):
            raise ValueError('常用自选表设置无效')
        columns = data.get('columns', list(DEFAULT_COLUMNS))
        if not isinstance(columns, list) or any(c not in COLUMNS for c in columns):
            raise ValueError('自选表列设置无效')
        flags = data.get('flags', {})
        if not isinstance(flags, dict) or any(watch_code(c) != c or v not in FLAGS for c, v in flags.items()):
            raise ValueError('标记设置无效')
        for key in ('order', 'sections'):
            values = data.get(key, {})
            if not isinstance(values, dict):
                raise ValueError('排序或分组设置无效')
            for identity, members in values.items():
                if not isinstance(identity, str) or not isinstance(members, list if key == 'order' else dict):
                    raise ValueError('排序或分组设置无效')
                if len(members) > 5000 or any(watch_code(c) != c for c in members):
                    raise ValueError('排序或分组代码无效')
                if key == 'sections' and any(not isinstance(v, str) or len(v) > 40 for v in members.values()):
                    raise ValueError('分组名称无效')
        section_order = data.get('section_order', {})
        if not isinstance(section_order, dict):
            raise ValueError('分组顺序设置无效')
        for identity, names in section_order.items():
            if not isinstance(identity, str) or not isinstance(names, list) or len(names) > 5000:
                raise ValueError('分组顺序设置无效')
            if any(WatchViews._name(name) != name for name in names) or len(set(names)) != len(names):
                raise ValueError('分组名称无效或重复')
        width = data.get('sidebarWidth')
        if width is not None and (type(width) not in (int, float) or not math.isfinite(width) or not 200 <= width <= 3000):
            raise ValueError('侧栏宽度无效')

    def _new_list(self, name):
        name = self._name(name)
        if any(item['name'] == name for item in self.data['lists']):
            raise ValueError('自选表名称已存在')
        return {'id': uuid.uuid4().hex, 'name': name, 'codes': []}

    def create(self, name):
        item = self._new_list(name)
        self.data['lists'].append(item)
        self.data['active'] = item['id']
        self.save()
        return item['id']

    def import_list(self, name, codes, sections, section_names=()):
        """Commit the new list and watch-pool membership in one transaction."""
        if self.error:
            raise ValueError('请先恢复自选表设置备份；原关注记录未改动')
        codes = list(dict.fromkeys(codes))
        if not codes and not section_names:
            raise ValueError('当前文件没有可导入的标的或分组')
        if isinstance(name, str) and name.strip() == '全部关注':
            raise ValueError('全部关注为固定入口，请输入其他名称')
        item = self._new_list(name)
        item['codes'] = codes
        identity = item['id']
        data = deepcopy(self.data)
        data['lists'].append(item)
        data['active'] = identity
        data['order'][identity] = list(codes)
        data['sections'][identity] = {code: sections[code] for code in codes if code in sections}
        data['section_order'][identity] = list(section_names)
        result = self.store.import_manual_watches(codes, data, self.revision, preserve_active=True)
        self.data, self.revision = result['data'], result['revision']
        return identity

    def copy_current(self, name, visible_codes):
        if isinstance(name, str) and name.strip() == '全部关注':
            raise ValueError('全部关注为固定入口，请输入其他名称')
        duplicate = self._new_list(name)
        source = self.collection()
        visible_codes = list(visible_codes)
        duplicate['codes'] = list(source['codes']) if source else visible_codes
        source_order = self.data['order'].get(self.data['active'], ())
        allowed = set(duplicate['codes'])
        ordered = dict.fromkeys((*source_order, *visible_codes, *duplicate['codes']))
        identity = duplicate['id']
        data = deepcopy(self.data)
        data['lists'].append(duplicate)
        data['active'] = identity
        data['order'][identity] = [code for code in ordered if code in allowed]
        data['sections'][identity] = {code: group for code, group in self.sections().items() if code in allowed}
        data['section_order'][identity] = self.section_names(visible_codes)
        self._save_preferences(data)
        return identity

    def toggle_favorite(self):
        source = self.collection()
        if source is None:
            raise ValueError('请先选择一个自选表')
        data = deepcopy(self.data)
        favorites = data['favorite_lists']
        identity = source['id']
        if identity in favorites:
            favorites.remove(identity)
        else:
            favorites.append(identity)
        self._save_preferences(data)

    def transfer(self, source_id, codes, action, target_id=None):
        """Change named-list membership in one preference revision, never the watch pool."""
        if action not in ('copy', 'move', 'remove') or not self.store:
            raise ValueError('自选表批量操作无效')
        if action != 'copy' and source_id == 'all':
            raise ValueError('不能从全部关注批量移除；请先选择命名自选表')
        members = self.store.watchlist_alert_members(source_id)
        selected = list(dict.fromkeys(watch_code(code) for code in codes))
        if not selected or members is None or not set(selected).issubset(members):
            raise ValueError('未选择标的或当前成员已改变，请刷新列表后重试')
        data = deepcopy(self.data)
        by_id = {item['id']: item for item in data['lists']}
        if action != 'remove':
            if target_id == source_id or target_id not in by_id:
                raise ValueError('请指定另一个仍存在的命名自选表')
            target = by_id[target_id]['codes']
            existing = set(target)
            added = [code for code in selected if code not in existing]
            if added:
                current = data['order'].get(target_id, [])
                data['order'][target_id] = list(dict.fromkeys((*current, *target, *added)))
                target.extend(added)
        if action != 'copy':
            source = by_id.get(source_id)
            if source is None:
                raise ValueError('原自选表已经失效')
            removed = set(selected)
            source['codes'] = [code for code in source['codes'] if code not in removed]
            data['order'][source_id] = [code for code in data['order'].get(source_id, [])
                                        if code not in removed]
            data['sections'][source_id] = {code: group for code, group in
                                           data['sections'].get(source_id, {}).items() if code not in removed}
        if data != self.data:
            self._save_preferences(data)

    def reorder_favorite(self, identity, delta):
        data = deepcopy(self.data)
        favorites = data['favorite_lists']
        if identity not in favorites or delta not in (-1, 1):
            raise ValueError('当前自选表不是星标或移动方向无效')
        index = favorites.index(identity)
        other = index + delta
        if 0 <= other < len(favorites):
            favorites[index], favorites[other] = favorites[other], favorites[index]
            self._save_preferences(data)

    def menu_entries(self):
        stars = self.data['favorite_lists']
        ranks = {identity: i for i, identity in enumerate(stars)}
        return sorted(self.data['lists'], key=lambda item: ranks.get(item['id'], len(stars)))

    @staticmethod
    def _name(name):
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 40 or any(ord(c) < 32 for c in name):
            raise ValueError('请输入 1–40 个可见字符')
        return name.strip()

    def collection(self, list_id=None):
        return next((item for item in self.data['lists'] if item['id'] == (list_id or self.data['active'])), None)

    def rename(self, name):
        item = self.collection()
        if item is None:
            raise ValueError('全部关注为固定入口')
        name = self._name(name)
        if any(other['id'] != item['id'] and other['name'] == name for other in self.data['lists']):
            raise ValueError('自选表名称已存在')
        item['name'] = name
        self.save()

    def delete(self):
        identity = self.data['active']
        self.data['lists'] = [item for item in self.data['lists'] if item['id'] != identity]
        self.data['favorite_lists'] = [item for item in self.data['favorite_lists'] if item != identity]
        self.data['active'] = 'all'
        self.save()  # Deleting a view never ends a watch or deletes a drawing.

    def add(self, code, list_id=None):
        code = watch_code(code)
        item = self.collection(list_id)
        if item is not None and code not in item['codes']:
            item['codes'].append(code)
            self.save()

    def remove(self, code):
        item = self.collection()
        if item is not None:
            item['codes'] = [c for c in item['codes'] if c != code]
            self.save()

    def flag(self, code, color):
        code = watch_code(code)
        if color and color not in FLAGS:
            raise ValueError('未知标记颜色')
        if color:
            self.data['flags'][code] = color
        else:
            self.data['flags'].pop(code, None)
        self.save()

    def visible(self, rows, query=''):
        item = self.collection()
        allowed = set(item['codes']) if item else None
        query = query.strip().casefold()
        result = [row for row in rows if (allowed is None or row['code'] in allowed)
                  and (not query or query in (row['code'] + ' ' + row['name']).casefold())]
        order = self.data['order'].get(self.data['active'], [])
        indices = {code: n for n, code in enumerate(order)}
        return sorted(result, key=lambda row: indices.get(row['code'], len(order)))

    def reorder(self, codes):
        self.data['order'][self.data['active']] = list(dict.fromkeys(codes))
        self.save()

    def sections(self):
        return self.data['sections'].get(self.data['active'], {})

    def section_names(self, codes=()):
        members = self.sections()
        explicit = self.data['section_order'].get(self.data['active'], ())
        inferred = (members.get(code) for code in dict.fromkeys((*codes, *members)))
        return [name for name in dict.fromkeys((*explicit, *inferred)) if name]

    def _save_sections(self, names, members, codes=None):
        identity = self.data['active']
        data = deepcopy(self.data)
        data['sections'][identity] = dict(members)
        data['section_order'][identity] = list(names)
        if codes is not None:
            data['order'][identity] = list(codes)
        self._save_preferences(data)

    def _save_preferences(self, data):
        previous = self.data
        self.data = data
        try:
            self.save()
        except Exception:
            self.data = previous
            raise

    def create_section(self, name, codes=(), *, code=None):
        name = self._name(name)
        names = self.section_names(codes)
        if name in names:
            raise ValueError('当前自选表已有同名分组')
        members = dict(self.sections())
        previous_group = members.get(code)
        position = names.index(previous_group) if previous_group in names else len(names)
        names.insert(position, name)
        if code:
            members[watch_code(code)] = name
        self._save_sections(names, members)

    def rename_section(self, old, name, codes=()):
        name = self._name(name)
        names = self.section_names(codes)
        if name == old:
            return
        if name in names:
            raise ValueError('当前自选表已有同名分组')
        names[names.index(old)] = name
        members = {code: name if group == old else group for code, group in self.sections().items()}
        self._save_sections(names, members)

    def reorder_section(self, name, direction, codes=()):
        names = self.section_names(codes)
        index = names.index(name)
        target = index + direction
        if 0 <= target < len(names):
            names[index], names[target] = names[target], names[index]
            self._save_sections(names, self.sections())

    def remove_section(self, name, codes=()):
        names = self.section_names(codes)
        names.remove(name)
        self._save_sections(names, {code: group for code, group in self.sections().items() if group != name})

    def move_symbol(self, code, section, codes, before=None):
        """Move a symbol in the full list, even when the widget shows a filter."""
        order = list(dict.fromkeys(codes))
        if code not in order or before == code:
            return
        names = self.section_names(order)
        if section and section not in names:
            raise ValueError('当前自选表没有这个分组')
        members = dict(self.sections())
        if section:
            members[code] = section
        else:
            members.pop(code, None)
        order.remove(code)
        order.insert(order.index(before) if before in order else len(order), code)
        self._save_sections(names, members, order)

    def columns(self):
        selected = set(self.data['columns'])
        return tuple(c for c in COLUMNS if c in selected or c in ('code', 'name'))


def import_codes(text):
    """Validate the entire import before the first Store write."""
    reader = csv.reader(io.StringIO(text.lstrip('\ufeff')))
    codes = []
    for n, row in enumerate(reader):
        if not row or not row[0].strip():
            continue
        value = row[0].strip()
        if n == 0 and value.casefold() in ('code', '代码', 'symbol'):
            continue
        codes.append(watch_code(value))
        if len(codes) > 5000:
            raise ValueError('一次最多导入 5000 个标的')
    return list(dict.fromkeys(codes))


def export_rows(rows):
    target = io.StringIO(newline='')
    writer = csv.writer(target)
    writer.writerow(('代码', '名称', '备注'))
    for row in rows:
        values = [row.get(key, '') for key in ('code', 'name', 'notes')]
        writer.writerow(["'" + str(v) if str(v).startswith(('=', '+', '-', '@', '\t', '\r')) else v for v in values])
    return target.getvalue()
