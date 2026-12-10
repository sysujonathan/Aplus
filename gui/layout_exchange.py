"""Tk layout exchange. Choosing a file or declining the preview never applies changes."""

from sqlite3 import Error as DatabaseError
from tkinter import filedialog, messagebox

from workbench import layout_exchange as exchange


def _export_bytes(controls, with_geometry):
    if with_geometry and any(
        state.get(key)
        for state in controls.states.values()
        for key in ('dirty', 'saveError', 'replay', 'replayFollower')
    ):
        raise ValueError('绘图尚未保存或正在回放；请返回实盘视图并等保存完成，再预览布局内几何')
    return exchange.export(
        controls.store,
        controls.current['id'],
        controls._layout_payload(clear_timer=False),
        controls.revision,
        include_geometry=with_geometry,
    )


def exchange_dialog(controls, mode):
    parent = controls.grid
    if not controls.store or controls._saving_layout() or controls._load_error:
        return
    if not controls._enabled:
        controls.caption.set('当前布局仍在恢复，请稍后操作，原设置不会写入')
        return
    common = dict(parent=parent, filetypes=[('Aplus 个人布局包', '*.aplayout')])
    from workbench.layout_geometry import EXCLUDED

    try:
        with_geom = mode == 'export-geometry'
        if mode == 'export' or with_geom:
            file = filedialog.asksaveasfilename(
                **common, defaultextension='.aplayout', initialfile='个人布局.aplayout'
            )
            if not file:
                return
            raw = _export_bytes(controls, with_geom)
            value = exchange.decode(raw)
            template_names = '、'.join(value['templates']) or '无'
            symbols = (
                '、'.join(p['binding']['code'] for p in value['layout']['panes'] if p['binding']) or '无'
            )
            if messagebox.askyesno(
                '确认导出当前个人布局',
                f"布局：{value['layout']['name']}\n图格标的：{symbols}\n指标模板：{template_names}"
                "\n另含布局分组、可见范围、收藏、已登记行情/信号的标识。自定义名称会原样保存，请勿将敏感信息写进名称。"
                + (
                    f"\n选中随包保存布局内简单几何：{len(value['geometry'])} 个（含锚点日期、价格、颜色和宽度）。"
                    + EXCLUDED
                    if with_geom
                    else "\n不含任何绘图。"
                )
                + "\n不含行情原文、笔记、账户或交易。保存到所选文件？",
                parent=parent,
            ):
                if with_geom and raw != _export_bytes(controls, True):
                    raise ValueError('预览后图形内容、共享范围或布局已变化；文件未写入，请重新预览')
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
        allow_geometry = False
        if value.get('geometry'):
            choice = messagebox.askyesnocancel(
                '是否也导入布局内几何？',
                f"该文件带有 {len(value['geometry'])} 个布局内简单几何。是：另核对同一快照；否：仅偏好；取消：不导入。"
                + EXCLUDED,
                parent=parent,
                default='no',
            )
            if choice is None:
                return
            allow_geometry = choice is True
        result = exchange.plan(controls.store, value, pristine, include_geometry=allow_geometry)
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
        if allow_geometry:
            g = result['geometry']
            lines.insert(
                -1,
                f"布局内几何：新增 {g['added']}，已有相同 {g['existing']}，无法核实 {g['unavailable']}，保留冲突副本 {g['copies']}。"
                + EXCLUDED,
            )
        if not messagebox.askyesno('预览个人布局导入', '\n'.join(lines), parent=parent):
            return
        # Do not overwrite an in-memory layout edit which arrived while the modal was open.
        if controls._saving_layout() or controls._save_timer:
            raise ValueError('预览期间工作区已变化，请先保存后重试')
        saved = controls.store.import_layout_exchange(
            value, result['digest'], pristine, include_geometry=allow_geometry
        )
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
