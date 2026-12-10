"""Tk layout exchange. Choosing a file or declining the preview never applies changes."""

from sqlite3 import Error as DatabaseError
from tkinter import filedialog, messagebox

from workbench import layout_exchange as exchange


def exchange_dialog(controls, mode):
    parent = controls.grid
    if not controls.store or controls._saving_layout() or controls._load_error:
        return
    if not controls._enabled:
        controls.caption.set('当前布局仍在恢复，请稍后操作，原设置不会写入')
        return
    common = dict(parent=parent, filetypes=[('Aplus 个人布局包', '*.aplayout')])
    try:
        if mode == 'export':
            file = filedialog.asksaveasfilename(
                **common, defaultextension='.aplayout', initialfile='个人布局.aplayout'
            )
            if not file:
                return
            raw = exchange.export(
                controls.store,
                controls.current['id'],
                controls._layout_payload(clear_timer=False),
                controls.revision,
            )
            value = exchange.decode(raw)
            template_names = '、'.join(value['templates']) or '无'
            symbols = (
                '、'.join(p['binding']['code'] for p in value['layout']['panes'] if p['binding']) or '无'
            )
            if messagebox.askyesno(
                '确认导出当前个人布局',
                f"布局：{value['layout']['name']}\n图格标的：{symbols}\n指标模板：{template_names}"
                "\n另含布局分组、可见范围、收藏、已登记行情/信号的标识。自定义名称会原样保存，请勿将敏感信息写进名称。"
                "\n不含行情原文、绘图/笔记、账户或交易。保存到所选文件？",
                parent=parent,
            ):
                exchange.save(file, raw)
                controls.caption.set('个人布局包已保存；不会上传或自动同步')
            return
        file = filedialog.askopenfilename(**common)
        if not file:
            return
        if controls._save_timer or controls._autosave_pending:
            controls.caption.set('当前布局有待保存更改，请先保存，再预览导入')
            return
        value = exchange.read(file)
        pristine = controls._layout_payload(clear_timer=False) if controls.revision == 0 else None
        if pristine is not None:
            pristine['toolbar'] = {}  # No stored toolbar preference to replace on a fresh profile.
        result = exchange.plan(controls.store, value, pristine)
        if result['expected'][0] != controls.revision:
            raise ValueError('本机布局已在另一窗口更改，请重新打开工作区后再导入')
        lay = value['layout']
        lines = [
            f"布局：{lay['name']} → {result['name']}（{lay['rows']} 行 × {lay['columns']} 列）",
            f"文件版本（布局／周期／模板）：{value['revisions']}；本机：{result['expected']}",
            '模板：' + ('、'.join(result['templates']) or '无'),
            '每格绑定：'
            + (
                '；'.join(
                    f"{i + 1} {p['binding']['code']}" if p['binding'] else f"{i + 1} 空位"
                    for i, p in enumerate(lay['panes'])
                )
                or '空布局'
            ),
            *result['notices'],
            *result['pending'],
            '两边的收藏只增不删；不覆盖已有命名布局和同名模板。手动关注只按原行情快照固定打开，不自动接新源；缺原快照/信号的格位保留待绑定。',
            '导入后从布局菜单主动打开；不会下载行情、同步云账号或修改交易数据。继续？',
        ]
        if not messagebox.askyesno('预览个人布局导入', '\n'.join(lines), parent=parent):
            return
        # Do not overwrite an in-memory layout edit which arrived while the modal was open.
        if controls._saving_layout() or controls._save_timer:
            raise ValueError('预览期间工作区已变化，请先保存后重试')
        saved = controls.store.import_layout_exchange(value, result['digest'], pristine)
        data = saved['data']
        controls.revision = saved['revision']
        from workbench.workspace_layouts import validate_layout

        old = controls.current['id']
        controls.layouts = [validate_layout(v) for v in data['layouts']]
        controls.current = next((v for v in controls.layouts if v['id'] == old), controls.layouts[0])
        toolbar = data.get('toolbar', {})
        controls.favorite_layouts = list(toolbar.get('favoriteLayouts', []))
        tools = controls.drawing_tools
        tools.visible = toolbar.get('favoritesVisible', tools.visible)
        tools.position = tuple(toolbar.get('position', tools.position))
        tools.favorite_selection = set(toolbar.get('favorites', tools.favorite_selection))
        tools.rebuild_favorites()
        controls._reload_period_favorites()
        controls._pack_period_favorites()
        if old == result['id'] and any(
            (getattr(slot, '_workspace_restore', None) or {}).get('pendingBinding')
            and i < len(controls.current['panes'])
            and controls.current['panes'][i].get('item')
            for i, slot in enumerate(parent._slots)
        ):
            controls.open_layout(old, save_previous=False)
        controls._layout_menu()
        controls.caption.set(
            f"个人布局“{result['name']}”已导入；在布局菜单打开。待绑定 {len(result['pending'])} 格。"
        )
    except (DatabaseError, OSError, ValueError, TypeError, KeyError, UnicodeError) as exc:
        messagebox.showerror('布局包未完成', str(exc), parent=parent)
