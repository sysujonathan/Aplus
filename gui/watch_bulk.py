"""Bulk organization for the visible watch rows; no trade or pool mutations."""
from sqlite3 import Error as DatabaseError
import tkinter as tk
from tkinter import messagebox, simpledialog

import ttkbootstrap as ttk


class WatchBulkDialog(simpledialog.Dialog):
    def __init__(self, parent, source_name, is_all, rows, targets, submit):
        self.source_name, self.is_all = source_name, is_all
        self.rows, self.targets, self.submit = rows, targets, submit
        super().__init__(parent, '批量整理当前标的')

    def body(self, parent):
        ttk.Label(parent, text=f'来自「{self.source_name}」当前显示的 {len(self.rows)} 只。'
                  '支持 Ctrl / Shift 多选；不会结束关注或改变交易记录。', wraplength=380).pack(anchor='w')
        frame = ttk.Frame(parent)
        frame.pack(fill='both', expand=True, pady=4)
        self.listing = tk.Listbox(frame, selectmode='extended', exportselection=False,
                                  height=min(16, max(4, len(self.rows))), width=42)
        bar = ttk.Scrollbar(frame, orient='vertical', command=self.listing.yview)
        self.listing.configure(yscrollcommand=bar.set)
        bar.pack(side='right', fill='y')
        self.listing.pack(side='left', fill='both', expand=True)
        for row in self.rows:
            self.listing.insert('end', row['code']+'   '+row['name'])
        ttk.Button(parent, text='全选当前显示', command=lambda: self.listing.selection_set(0, 'end')).pack(anchor='w')
        self.actions = (['copy'] if self.targets else []) + ([] if self.is_all else
                                                              (['move'] if self.targets else []) + ['remove'])
        labels = dict(copy='复制到另一张表', move='移到另一张表', remove='只从当前表移除')
        self.mode = ttk.Combobox(parent, state='readonly', values=[labels[key] for key in self.actions])
        self.mode.pack(fill='x', pady=(8, 2))
        self.mode.current(0)
        self.target = ttk.Combobox(parent, state='readonly', values=[name for _, name in self.targets])
        self.target.pack(fill='x')
        if self.targets:
            self.target.current(0)
        self.mode.bind('<<ComboboxSelected>>', self._update_state)
        self._update_state()
        return self.listing

    def _update_state(self, _event=None):
        self.target.configure(state='disabled' if self.actions[self.mode.current()] == 'remove' else 'readonly')

    def validate(self):
        codes = [self.rows[i]['code'] for i in self.listing.curselection()]
        action = self.actions[self.mode.current()]
        target = self.targets[self.target.current()][0] if action != 'remove' else None
        try:
            self.submit(codes, action, target)
        except (OSError, ValueError, TypeError, DatabaseError) as exc:
            messagebox.showerror('批量整理未保存', str(exc), parent=self)
            return False
        self.result = True
        return True
