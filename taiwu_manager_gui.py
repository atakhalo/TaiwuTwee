#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
太吾绘卷 剧情导出管理器 GUI
集成 目标选择 → 反编译 → 导出 全流程
"""

import os
import re
import sys
import json
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path

# ──────────────── 常量 ────────────────
WORKSPACE_DIR = Path(__file__).resolve().parent
DEFAULT_GAME_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\The Scroll Of Taiwu"
DEFAULT_EVENTLIB_DIR = DEFAULT_GAME_DIR + r"\Event\EventLib"
DEFAULT_LANGUAGE_DIR = DEFAULT_GAME_DIR + r"\Event\EventLanguages"
DEFAULT_DLL_OUTPUT_DIR = str(WORKSPACE_DIR / "TaiwuEventDllOutput")
DEFAULT_TWEE_OUTPUT_DIR = str(WORKSPACE_DIR / "twee_output")
DEFAULT_YAML_OVERRIDE_DIR = str(WORKSPACE_DIR / "twee_overrides")
CONVERTER_SCRIPT = str(WORKSPACE_DIR / "taiwu_twee_converter.py")
PRESETS_FILE = str(WORKSPACE_DIR / "presets.json")
CONFIG_FILE = str(WORKSPACE_DIR / "config-user.json")

# 不再使用 taiwu_categories；GroupName 从本地化文件直接提取


def load_presets():
    """加载预设配置"""
    if os.path.exists(PRESETS_FILE):
        try:
            with open(PRESETS_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_presets(presets):
    """保存预设配置"""
    os.makedirs(os.path.dirname(PRESETS_FILE), exist_ok=True)
    with open(PRESETS_FILE, 'w', encoding='utf-8') as f:
        json.dump(presets, f, ensure_ascii=False, indent=2)


def load_config():
    """加载持久化的路径配置"""
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def save_config(config):
    """保存路径配置"""
    os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


def _extract_group_name(lang_file):
    """
    从本地化 TXT 文件中提取 GroupName（显示名），如 "地区主线然山"。
    必须分两轮扫描：第一行是 - Group : ... 第二行才是 - GroupName : ...，
    单次循环中 Group 的匹配会抢在 GroupName 之前返回。
    """
    try:
        with open(lang_file, 'r', encoding='utf-8') as f:
            # 第一轮：找 GroupName
            for line in f:
                m = re.match(r'^- GroupName\s*:\s*(.+)', line)
                if m:
                    return m.group(1).strip()
        # 第二轮：回退到 Group
        with open(lang_file, 'r', encoding='utf-8') as f:
            for line in f:
                m = re.match(r'^- Group\s*:\s*(.+)', line)
                if m:
                    return m.group(1).strip()
    except Exception:
        pass
    return ''


class TaiwuManagerGUI:
    """主 GUI 窗口"""

    def __init__(self):
        # 先创建窗口再立即隐藏，最小化闪烁
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("太吾绘卷 - 剧情导出管理器")
        self.root.geometry("960x780")

        # ── 状态变量 ──
        self.selected_set = set()         # 当前选中的 DLL 名集合
        self.all_entries = []             # [(group_name, dll_name), ...]
        self.group_map = {}               # {dll_name: group_name}
        self._sort_col = None             # 排序列 (group/dll)
        self._sort_rev = False            # 是否降序

        # ── 路径变量 ──
        cfg = load_config()
        self.game_path_var = tk.StringVar(self.root, value=cfg.get('game_path', DEFAULT_GAME_DIR))
        self.dnspy_path_var = tk.StringVar(self.root, value=cfg.get('dnspy_path', ''))
        self.dll_dir_var = tk.StringVar(self.root, value=cfg.get('dll_dir', DEFAULT_EVENTLIB_DIR))
        self.dll_output_dir_var = tk.StringVar(self.root, value=cfg.get('dll_output_dir', DEFAULT_DLL_OUTPUT_DIR))
        self.lang_dir_var = tk.StringVar(self.root, value=cfg.get('lang_dir', DEFAULT_LANGUAGE_DIR))
        self.twee_output_dir_var = tk.StringVar(self.root, value=cfg.get('twee_output_dir', DEFAULT_TWEE_OUTPUT_DIR))
        self.twee_override_dir_var = tk.StringVar(self.root, value=cfg.get('twee_override_dir', DEFAULT_YAML_OVERRIDE_DIR))

        # ── 预设 ──
        self.presets = load_presets()
        self.preset_var = tk.StringVar(self.root)

        # ── 搜索 ──
        self.search_var = tk.StringVar(self.root)
        self.search_var.trace('w', lambda *a: self._refresh_batch_list())
        self.search_mode_var = tk.StringVar(self.root, value='group')
        self.search_regex_var = tk.BooleanVar(self.root, value=False)

        # ── 单行日志 ──
        self.status_var = tk.StringVar(self.root, value='就绪')

        # 构建 UI
        self._build_ui()

        # 初始索引
        self._update_index()

        # UI 构建完毕，显示窗口
        self.root.deiconify()

        # 窗口关闭
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ═══════════════════════ 工具方法 ═══════════════════════

    @staticmethod
    def _find_overview_dir(base_dir, pkg_name):
        """
        查找反编译输出的实际目录。
        dnSpy 有时会在输出目录内再创建一层同名子目录。
        返回 (overview_file_path, actual_dir) 或 (None, None)。
        """
        # 情况 1：扁平结构  pkg_dir/pkg_name.cs
        flat_dir = os.path.join(base_dir, pkg_name)
        flat_cs = os.path.join(flat_dir, f"{pkg_name}.cs")
        if os.path.exists(flat_cs):
            return flat_cs, flat_dir

        # 情况 2：嵌套结构  pkg_dir/pkg_name/pkg_name.cs
        nested_dir = os.path.join(flat_dir, pkg_name)
        nested_cs = os.path.join(nested_dir, f"{pkg_name}.cs")
        if os.path.exists(nested_cs):
            return nested_cs, nested_dir

        # 情况 3：完全不存在
        return None, None

    # ═══════════════════════ 索引 / 刷新 ═══════════════════════

    def _update_index(self):
        """扫描本地化路径，提取 GroupName 建立索引，缓存全文用于搜索"""
        self.all_entries = []
        self.group_map = {}
        self.fulltext_cache = {}  # dll_name → 完整文件内容
        lang_dir = self.lang_dir_var.get()
        if os.path.isdir(lang_dir):
            for fname in sorted(os.listdir(lang_dir)):
                if not fname.endswith('_Language_CN.txt'):
                    continue
                dll_name = fname[:-len('_Language_CN.txt')] + '.dll'
                lang_path = os.path.join(lang_dir, fname)
                group = _extract_group_name(lang_path)
                self.all_entries.append((group, dll_name))
                self.group_map[dll_name] = group
                # 缓存全文（用于全文搜索）
                try:
                    with open(lang_path, 'r', encoding='utf-8') as f:
                        self.fulltext_cache[dll_name] = f.read().lower()
                except Exception:
                    self.fulltext_cache[dll_name] = ''
        if not self.all_entries:
            self.all_entries.append(('(未找到本地化文件)', ''))
        self._refresh_batch_list()
        self._refresh_presets()

    # ═══════════════════════ UI 构建 ═══════════════════════

    def _build_ui(self):
        root = self.root

        # ── Notebook (选项卡) ──
        notebook = ttk.Notebook(root)
        notebook.pack(fill='both', expand=True, padx=5, pady=5)

        # 四个标签页（配置页放第一）
        self._build_config_tab(notebook)
        self._build_target_tab(notebook)
        self._build_decompile_tab(notebook)
        self._build_export_tab(notebook)

        # ── 状态栏 ──
        status_bar = ttk.Label(root, textvariable=self.status_var,
                                relief='sunken', anchor='w')
        status_bar.pack(fill='x', padx=5, pady=(0, 5))

        # ── 初始刷新 ──
        self._refresh_presets()

    # ──────── 目标标签页 ────────

    def _build_target_tab(self, notebook):
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="目标选择")

        # -- 预设 --
        preset_frame = ttk.LabelFrame(tab, text="预设", padding=5)
        preset_frame.pack(fill='x', pady=(0, 5))

        p_grid = tk.Frame(preset_frame)
        p_grid.pack(fill='x')
        ttk.Label(p_grid, text="预设:").pack(side='left')
        self.preset_combo = ttk.Combobox(p_grid, textvariable=self.preset_var,
                                          state='readonly', width=50)
        self.preset_combo.pack(side='left', padx=5)
        ttk.Button(p_grid, text="加载预设", command=self._on_preset_load).pack(side='left', padx=2)
        ttk.Button(p_grid, text="删除预设", command=self._on_preset_delete).pack(side='left', padx=2)

        # -- 搜索 --
        search_frame = ttk.LabelFrame(tab, text="搜索过滤", padding=5)
        search_frame.pack(fill='x', pady=(0, 5))

        search_row1 = tk.Frame(search_frame)
        search_row1.pack(fill='x')
        ttk.Label(search_row1, text="搜索:").pack(side='left')
        ttk.Entry(search_row1, textvariable=self.search_var, width=50).pack(side='left', padx=5)

        search_row2 = tk.Frame(search_frame)
        search_row2.pack(fill='x', pady=(3, 0))
        ttk.Label(search_row2, text="范围:").pack(side='left')
        ttk.Radiobutton(search_row2, text="事件包名", variable=self.search_mode_var,
                         value='group', command=self._refresh_batch_list).pack(side='left', padx=2)
        ttk.Radiobutton(search_row2, text="全文", variable=self.search_mode_var,
                         value='full', command=self._refresh_batch_list).pack(side='left', padx=2)
        ttk.Checkbutton(search_row2, text="正则", variable=self.search_regex_var,
                         command=self._refresh_batch_list).pack(side='left', padx=10)

        # -- 批量选择 --
        self._select_frame = ttk.LabelFrame(tab, text="事件包列表（勾选）", padding=5)
        self._select_frame.pack(fill='both', expand=True)

        # 操作按钮行
        btn_row = tk.Frame(self._select_frame)
        btn_row.pack(fill='x', pady=5)
        ttk.Button(btn_row, text="全选", command=self._batch_select_all).pack(side='left', padx=2)
        ttk.Button(btn_row, text="取消全选", command=self._batch_deselect_all).pack(side='left', padx=2)
        ttk.Button(btn_row, text="保存选中为预设", command=self._on_preset_save).pack(side='left', padx=10)

        # 列表 (Treeview 三列: 勾选 | 分组名 | 事件包)
        self._tree_container = tk.Frame(self._select_frame)
        self._tree_container.pack(fill='both', expand=True)
        scrollbar = ttk.Scrollbar(self._tree_container)
        scrollbar.pack(side='right', fill='y')

        columns = ('check', 'group', 'dll')
        self.batch_tree = ttk.Treeview(self._tree_container, columns=columns,
                                        show='headings', selectmode='none',
                                        yscrollcommand=scrollbar.set, height=15)
        # 选中行高亮样式（浅蓝色）
        style = ttk.Style()
        style.configure('checked.Treeview', fieldbackground='#d0e4f7')
        self.batch_tree.tag_configure('checked', background='#cce5ff')
        for col_id, col_text in [('check', ''), ('group', '分组名'), ('dll', '事件包')]:
            self.batch_tree.heading(col_id, text=col_text,
                                     command=lambda c=col_id: self._sort_by_column(c))
        self.batch_tree.column('check', width=36, anchor='center')
        self.batch_tree.column('group', width=280)
        self.batch_tree.column('dll', width=500)
        self.batch_tree.pack(fill='both', expand=True)
        scrollbar.config(command=self.batch_tree.yview)
        self.batch_tree.bind('<ButtonPress-1>', self._on_tree_click)
        # 支持 Ctrl+A 全选
        self.batch_tree.bind('<Control-a>', lambda e: self._batch_select_all())
        self.root.bind('<Control-a>', lambda e: self._on_ctrl_a(e))

        # 底部：可折叠的当前选择摘要
        self.summary_collapsed = False
        self._summary_frame = ttk.LabelFrame(tab, text="", padding=3)
        self._summary_frame.pack(fill='x', pady=(5, 0))
        # 点击标题行切换折叠
        summary_header = tk.Frame(self._summary_frame, cursor='hand2')
        summary_header.pack(fill='x')
        summary_header.bind('<Button-1>', self._toggle_summary)
        self.summary_title = tk.Label(summary_header, text="▼ 当前选择摘要", anchor='w',
                                       font=('', 9, 'bold'))
        self.summary_title.pack(side='left', padx=2)
        self.summary_one_liner = tk.Label(summary_header, text="已选择 0 个", anchor='w',
                                           fg='gray')
        self.summary_one_liner.pack(side='left', padx=10)
        summary_header.bind('<Button-1>', self._toggle_summary)
        self.summary_title.bind('<Button-1>', self._toggle_summary)
        self.summary_one_liner.bind('<Button-1>', self._toggle_summary)

        self.summary_text = tk.Text(self._summary_frame, height=6, font=('Consolas', 10))
        self.summary_text.pack(fill='both', expand=True)
        self.summary_text.config(state='disabled')

    # ──────── 列表 / 选择 ────────

    def _refresh_batch_list(self):
        """按搜索关键词和排序列刷新列表显示"""
        if not hasattr(self, 'batch_tree') or not self.batch_tree:
            return
        # 清空
        for item in self.batch_tree.get_children():
            self.batch_tree.delete(item)
        raw_keyword = self.search_var.get().strip()
        use_regex = self.search_regex_var.get()
        search_mode = self.search_mode_var.get()
        self._filtered_entries = []
        for group, dll_name in self.all_entries:
            if not dll_name:
                continue
            # 匹配搜索
            if raw_keyword:
                if search_mode == 'group':
                    targets = [group or '']
                else:
                    # 全文搜索：使用缓存的本地化文件内容
                    fulltext = self.fulltext_cache.get(dll_name, '')
                    targets = [fulltext, group or '', dll_name]
                if use_regex:
                    try:
                        ok = any(re.search(raw_keyword, t) for t in targets)
                    except re.error:
                        ok = False
                else:
                    kw = raw_keyword.lower()
                    ok = any(kw in t.lower() for t in targets)
                if not ok:
                    continue
            self._filtered_entries.append((group, dll_name))
        if not self._filtered_entries:
            hint = '未匹配' if raw_keyword else '请点击"更新索引"'
            self.batch_tree.insert('', 'end', values=('', hint, ''))
            return
        # 排序
        if self._sort_col == 'check':
            self._filtered_entries.sort(
                key=lambda x: (0 if x[1] in self.selected_set else 1),
                reverse=self._sort_rev)
        elif self._sort_col == 'group':
            self._filtered_entries.sort(key=lambda x: x[0] or '', reverse=self._sort_rev)
        elif self._sort_col == 'dll':
            self._filtered_entries.sort(key=lambda x: x[1] or '', reverse=self._sort_rev)
        # 填充数据
        for group, dll_name in self._filtered_entries:
            display = group if group else '(未获取分组名)'
            checked = '☑' if dll_name in self.selected_set else '☐'
            tags = ('checked',) if dll_name in self.selected_set else ()
            self.batch_tree.insert('', 'end', values=(checked, display, dll_name), tags=tags)
        self._update_summary()

    def _set_item_checked(self, item_id, checked):
        """设置单行勾选状态 + 高亮"""
        vals = self.batch_tree.item(item_id, 'values')
        if len(vals) < 3 or not vals[2]:
            return
        dll_name = vals[2]
        if checked:
            self.selected_set.add(dll_name)
            self.batch_tree.set(item_id, 'check', '☑')
            self.batch_tree.item(item_id, tags=('checked',))
        else:
            self.selected_set.discard(dll_name)
            self.batch_tree.set(item_id, 'check', '☐')
            self.batch_tree.item(item_id, tags=())

    def _on_tree_click(self, event):
        """单击切换勾选状态"""
        region = self.batch_tree.identify_region(event.x, event.y)
        if region != 'cell':
            return
        item_id = self.batch_tree.identify_row(event.y)
        if not item_id:
            return
        vals = self.batch_tree.item(item_id, 'values')
        if len(vals) < 3 or not vals[2]:
            return  # 跳过提示行
        new_state = vals[2] not in self.selected_set
        self._set_item_checked(item_id, new_state)
        self._update_summary()

    def _batch_select_all(self):
        if not hasattr(self, 'batch_tree'):
            return
        for item in self.batch_tree.get_children():
            vals = self.batch_tree.item(item, 'values')
            if len(vals) >= 3 and vals[2]:
                self._set_item_checked(item, True)
        self._update_summary()

    def _batch_deselect_all(self):
        if not hasattr(self, 'batch_tree'):
            return
        for item in self.batch_tree.get_children():
            vals = self.batch_tree.item(item, 'values')
            if len(vals) >= 3 and vals[2]:
                self._set_item_checked(item, False)
        self._update_summary()

    def _sort_by_column(self, col):
        """点击表头切换排序"""
        if self._sort_col == col:
            self._sort_rev = not self._sort_rev
        else:
            self._sort_col = col
            self._sort_rev = False
        # 更新表头箭头指示
        arrow = ' ▲' if not self._sort_rev else ' ▼'
        col_titles = {'check': '', 'group': '分组名', 'dll': '事件包'}
        for c in ('check', 'group', 'dll'):
            txt = col_titles[c]
            self.batch_tree.heading(c, text=txt + (arrow if c == col else ''))
        self._refresh_batch_list()

    def _on_ctrl_a(self, event):
        """Ctrl+A 全选（当焦点在 Treeview 或 root 上时）"""
        self._batch_select_all()

    def _toggle_summary(self, event=None):
        """折叠/展开当前选择摘要，同步调整树与摘要的空间"""
        self.summary_collapsed = not self.summary_collapsed
        # 重新布局树容器和摘要框的 expand 状态
        self._tree_container.pack_forget()
        self._summary_frame.pack_forget()
        if self.summary_collapsed:
            # 折叠：树占全部空间，摘要仅标题行高度
            self._tree_container.pack(fill='both', expand=True)
            self.summary_text.pack_forget()
            self._summary_frame.pack(fill='x', pady=(5, 0))
            self.summary_title.config(text='▶ 当前选择摘要')
        else:
            # 展开：树占大部分空间，摘要展开
            self._tree_container.pack(fill='both', expand=True)
            self.summary_text.pack(fill='both', expand=True)
            self._summary_frame.pack(fill='both', expand=True, pady=(5, 0))
            self.summary_title.config(text='▼ 当前选择摘要')
        self._update_summary()

    def _update_summary(self):
        count = len(self.selected_set)
        self.summary_one_liner.config(text=f"已选择 {count} 个")
        self.summary_text.config(state='normal')
        self.summary_text.delete('1.0', 'end')
        if not self.selected_set:
            self.summary_text.insert('end', '未选择任何事件包')
        else:
            lines = []
            for dll in sorted(self.selected_set):
                grp = self.group_map.get(dll, '')
                lines.append(f"  {grp} ： {dll}")
            self.summary_text.insert('end', f"已选择 {len(self.selected_set)} 个:\n" + '\n'.join(lines))
        self.summary_text.config(state='disabled')

    # ──────── 预设 ────────

    def _refresh_presets(self):
        names = list(self.presets.keys())
        self.preset_combo['values'] = names
        if names:
            self.preset_var.set(names[0])
        else:
            self.preset_var.set('')

    def _on_preset_load(self, event=None):
        name = self.preset_var.get()
        if name and name in self.presets:
            self.selected_set = set(self.presets[name])
            self._refresh_batch_list()
            # 刷新后重新应用标签（batch_list 重建了所有行）
            if hasattr(self, 'batch_tree'):
                for item in self.batch_tree.get_children():
                    vals = self.batch_tree.item(item, 'values')
                    if len(vals) >= 3 and vals[2] in self.selected_set:
                        self.batch_tree.item(item, tags=('checked',))
            self._update_summary()
            self.status_var.set(f'已加载预设: {name} ({len(self.selected_set)} 个)')

    def _on_preset_save(self):
        if not self.selected_set:
            messagebox.showwarning("提示", "请先选择事件包")
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("保存预设")
        dialog.geometry("400x120")
        dialog.resizable(False, False)

        tk.Label(dialog, text="预设名称:").pack(padx=10, pady=(10, 0))
        name_var = tk.StringVar()
        entry = ttk.Entry(dialog, textvariable=name_var, width=50)
        entry.pack(padx=10, pady=5)
        entry.focus_set()

        def do_save():
            name = name_var.get().strip()
            if not name:
                messagebox.showwarning("提示", "请输入预设名称")
                return
            self.presets[name] = sorted(self.selected_set)
            save_presets(self.presets)
            self._refresh_presets()
            self.preset_var.set(name)
            self.status_var.set(f'预设已保存: {name}')
            dialog.destroy()

        btn_frame = tk.Frame(dialog)
        btn_frame.pack(fill='x', padx=10, pady=10)
        ttk.Button(btn_frame, text="保存", command=do_save).pack(side='right', padx=5)
        ttk.Button(btn_frame, text="取消", command=dialog.destroy).pack(side='right', padx=5)
        dialog.bind('<Return>', lambda e: do_save())

    def _on_preset_delete(self):
        name = self.preset_var.get()
        if not name or name not in self.presets:
            return
        if messagebox.askyesno("确认", f"确定删除预设 \"{name}\"?"):
            del self.presets[name]
            save_presets(self.presets)
            self._refresh_presets()
            self.status_var.set(f'预设已删除: {name}')

    # ──────── 配置标签页 ────────

    def _build_config_tab(self, notebook):
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="配置")

        # -- 游戏路径（含所有关联路径） --
        game_frame = ttk.LabelFrame(tab, text="游戏路径", padding=5)
        game_frame.pack(fill='x', pady=(0, 10))

        # 游戏安装目录
        game_row = tk.Frame(game_frame)
        game_row.pack(fill='x', pady=5)
        ttk.Label(game_row, text="游戏安装目录:", width=22).pack(side='left')
        ttk.Entry(game_row, textvariable=self.game_path_var, width=60).pack(side='left', padx=5)
        ttk.Button(game_row, text="浏览...", command=self._browse_game_dir).pack(side='left')
        ttk.Button(game_row, text="自动填充相关路径",
                    command=self._auto_fill_paths).pack(side='left', padx=5)
        game_hint = ttk.Label(game_frame, text="例如: C:\\Program Files (x86)\\Steam\\steamapps\\common\\The Scroll Of Taiwu",
                               foreground='gray')
        game_hint.pack(anchor='w', padx=10)

        # 事件 dll 路径（游戏路径的子项）
        dll_row = tk.Frame(game_frame)
        dll_row.pack(fill='x', pady=5)
        ttk.Label(dll_row, text="  事件dll路径:", width=22).pack(side='left')
        ttk.Entry(dll_row, textvariable=self.dll_dir_var, width=60).pack(side='left', padx=5)
        ttk.Button(dll_row, text="浏览...", command=self._browse_dll_dir).pack(side='left')
        dll_hint = ttk.Label(game_frame, text="  自动填充: {游戏路径}\\Event\\EventLib",
                               foreground='gray')
        dll_hint.pack(anchor='w', padx=10)

        # 事件本地化文本路径（游戏路径的子项）
        lang_row = tk.Frame(game_frame)
        lang_row.pack(fill='x', pady=5)
        ttk.Label(lang_row, text="  事件本地化文本路径:", width=22).pack(side='left')
        ttk.Entry(lang_row, textvariable=self.lang_dir_var, width=60).pack(side='left', padx=5)
        ttk.Button(lang_row, text="浏览...", command=self._browse_lang_dir).pack(side='left')
        lang_hint = ttk.Label(game_frame, text="  自动填充: {游戏路径}\\Event\\EventLanguages",
                               foreground='gray')
        lang_hint.pack(anchor='w', padx=10)

    # ──────── 反编译标签页 ────────

    def _build_decompile_tab(self, notebook):
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="反编译")

        # dnSpy 路径
        dnspy_frame = ttk.LabelFrame(tab, text="dnSpy 设置", padding=5)
        dnspy_frame.pack(fill='x', pady=(0, 10))

        dnspy_row = tk.Frame(dnspy_frame)
        dnspy_row.pack(fill='x', pady=5)
        ttk.Label(dnspy_row, text="dnSpy.Console.exe 路径:", width=22).pack(side='left')
        ttk.Entry(dnspy_row, textvariable=self.dnspy_path_var, width=60).pack(side='left', padx=5)
        ttk.Button(dnspy_row, text="浏览...", command=self._browse_dnspy).pack(side='left')

        # DLL-CS 输出路径
        csout_frame = ttk.LabelFrame(tab, text="反编译输出路径", padding=5)
        csout_frame.pack(fill='x', pady=(0, 10))

        csout_row = tk.Frame(csout_frame)
        csout_row.pack(fill='x', pady=5)
        ttk.Label(csout_row, text="CS 输出目录:", width=22).pack(side='left')
        ttk.Entry(csout_row, textvariable=self.dll_output_dir_var, width=60).pack(side='left', padx=5)
        ttk.Button(csout_row, text="浏览...", command=self._browse_dll_output_dir).pack(side='left')

        # 状态检查
        check_frame = ttk.LabelFrame(tab, text="目标状态检查", padding=5)
        check_frame.pack(fill='x', pady=(0, 10))

        self.check_text = tk.Text(check_frame, height=4, font=('Consolas', 10))
        self.check_text.pack(fill='x')
        self.check_text.insert('end', '选择事件包后，点击"检查状态"查看哪些已反编译。')
        self.check_text.config(state='disabled')

        check_btn_row = tk.Frame(check_frame)
        check_btn_row.pack(fill='x', pady=5)
        ttk.Button(check_btn_row, text="检查已存在", command=self._check_decompiled).pack(side='left', padx=2)
        # 操作按钮
        action_frame = tk.Frame(tab)
        action_frame.pack(fill='x', pady=10)

        self.skip_exists_var = tk.BooleanVar(self.root, value=True)

        self.decompile_btn = ttk.Button(action_frame, text="开始反编译", command=self._run_decompile,
                                         style='Accent.TButton')
        self.decompile_btn.pack(side='left', padx=5)
        ttk.Checkbutton(action_frame, text="跳过已存在",
                         variable=self.skip_exists_var).pack(side='left', padx=10)

        ttk.Button(action_frame, text="打开输出目录", command=self._open_output_dir).pack(side='left', padx=5)

        # 反编译日志
        log_frame = ttk.LabelFrame(tab, text="反编译日志", padding=5)
        log_frame.pack(fill='both', expand=True)

        self.decompile_log = tk.Text(log_frame, height=8, font=('Consolas', 10), state='disabled')
        self.decompile_log.pack(fill='both', expand=True)

    def _save_all_config(self):
        """将所有路径持久化到 config-user.json"""
        cfg = {
            'game_path': self.game_path_var.get(),
            'dnspy_path': self.dnspy_path_var.get(),
            'dll_dir': self.dll_dir_var.get(),
            'dll_output_dir': self.dll_output_dir_var.get(),
            'lang_dir': self.lang_dir_var.get(),
            'twee_output_dir': self.twee_output_dir_var.get(),
            'twee_override_dir': self.twee_override_dir_var.get(),
        }
        save_config(cfg)

    def _browse_game_dir(self):
        path = filedialog.askdirectory(title="选择游戏安装目录")
        if path:
            self.game_path_var.set(path)
            self._save_all_config()

    def _auto_fill_paths(self):
        game = self.game_path_var.get().strip()
        if not game:
            messagebox.showwarning("提示", "请先设置游戏安装目录")
            return
        dll_path = os.path.join(game, "Event", "EventLib")
        lang_path = os.path.join(game, "Event", "EventLanguages")
        if os.path.isdir(dll_path):
            self.dll_dir_var.set(dll_path)
        else:
            self.status_var.set(f'[警告] EventLib 目录不存在: {dll_path}')
        if os.path.isdir(lang_path):
            self.lang_dir_var.set(lang_path)
        else:
            self.status_var.set(f'[警告] EventLanguages 目录不存在: {lang_path}')
        self._save_all_config()
        self._update_index()

    def _browse_dnspy(self):
        path = filedialog.askopenfilename(
            title="选择 dnSpy.Console.exe",
            filetypes=[("Executable", "*.exe"), ("All Files", "*.*")])
        if path:
            self.dnspy_path_var.set(path)
            self._save_all_config()

    def _browse_dll_dir(self):
        path = filedialog.askdirectory(title="选择游戏 EventLib 目录")
        if path:
            self.dll_dir_var.set(path)
            self._save_all_config()

    def _browse_dll_output_dir(self):
        path = filedialog.askdirectory(title="选择 CS 输出目录")
        if path:
            self.dll_output_dir_var.set(path)
            self._save_all_config()

    def _check_decompiled(self):
        self.check_text.config(state='normal')
        self.check_text.delete('1.0', 'end')

        if not self.selected_set:
            self.check_text.insert('end', '请先在【目标选择】标签页中选择事件包。\n')
            self.check_text.config(state='disabled')
            return

        output_dir = self.dll_output_dir_var.get()
        exists_count = 0
        for dll_name in sorted(self.selected_set):
            pkg_name = dll_name.replace('.dll', '')
            overview, _ = self._find_overview_dir(output_dir, pkg_name)
            if overview:
                exists_count += 1
                self.check_text.insert('end', f"[✓] {pkg_name} 已存在\n")
            else:
                pkg_dir = os.path.join(output_dir, pkg_name)
                if os.path.isdir(pkg_dir) and any(f.endswith('.cs') for f in os.listdir(pkg_dir)):
                    self.check_text.insert('end', f"[~] {pkg_name} 目录存在但缺总览文件\n")
                else:
                    self.check_text.insert('end', f"[ ] {pkg_name} 未反编译\n")

        total = len(self.selected_set)
        self.check_text.insert('end', f"\n共 {total} 个，{exists_count} 个已存在，{total - exists_count} 个待反编译。\n")
        self.check_text.config(state='disabled')

    def _run_decompile(self):
        dnspy = self.dnspy_path_var.get()
        if not os.path.isfile(dnspy):
            messagebox.showerror("错误", f"找不到 dnSpy.Console.exe:\n{dnspy}")
            return

        if not self.selected_set:
            messagebox.showwarning("提示", "请先在【目标选择】标签页中选择事件包。")
            return

        dll_dir = self.dll_dir_var.get()
        if not os.path.isdir(dll_dir):
            messagebox.showerror("错误", f"DLL 目录不存在:\n{dll_dir}")
            return

        output_dir = self.dll_output_dir_var.get()
        os.makedirs(output_dir, exist_ok=True)

        # 启用日志区域
        self.decompile_log.config(state='normal')
        self.decompile_log.delete('1.0', 'end')

        # 在后台线程中执行
        def task():
            sorted_dlls = sorted(self.selected_set)
            total = len(sorted_dlls)
            for i, dll_name in enumerate(sorted_dlls):
                pkg_name = dll_name.replace('.dll', '')
                pkg_dir = os.path.join(output_dir, pkg_name)
                dll_path = os.path.join(dll_dir, dll_name)

                if not os.path.isfile(dll_path):
                    self._append_log(f"[跳过] DLL 不存在: {dll_path}\n")
                    continue

                # 检查是否已存在（兼容嵌套目录）
                overview, _ = self._find_overview_dir(output_dir, pkg_name)
                if overview and self.skip_exists_var.get():
                    self._append_log(f"[跳过] 已存在: {pkg_name}\n")
                    continue

                self._append_log(f"[{i+1}/{total}] 正在反编译: {pkg_name} ...\n")

                cmd = [
                    dnspy,
                    dll_path,
                    "-o", pkg_dir
                ]

                try:
                    result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
                    # 验证输出文件是否实际生成（兼容嵌套）
                    overview, _ = self._find_overview_dir(output_dir, pkg_name)
                    if result.returncode == 0 and overview:
                        self._append_log(f"  -> 完成\n")
                    elif result.returncode == 0 and not overview:
                        detail = (result.stdout[-300:] or result.stderr[-300:] or '无输出')
                        self._append_log(f"  -> dnSpy 退出码为 0，但未生成目标文件\n")
                        self._append_log(f"     输出: {detail}\n")
                    else:
                        self._append_log(f"  -> 错误: {result.stderr[:300]}\n")
                except subprocess.TimeoutExpired:
                    self._append_log(f"  -> 超时\n")
                except Exception as e:
                    self._append_log(f"  -> 异常: {e}\n")

            self._append_log(f"\n=== 反编译完成 ===\n")
            self._update_status('反编译完成')

        threading.Thread(target=task, daemon=True).start()

    def _append_log(self, text):
        """向反编译日志追加文本（线程安全）"""
        def _do():
            self.decompile_log.config(state='normal')
            self.decompile_log.insert('end', text)
            self.decompile_log.see('end')
            self.decompile_log.config(state='disabled')
        self.root.after(0, _do)

    def _open_output_dir(self):
        path = self.dll_output_dir_var.get()
        if os.path.isdir(path):
            os.startfile(path)
        else:
            messagebox.showwarning("提示", "输出目录不存在")

    # ──────── 导出标签页 ────────

    def _build_export_tab(self, notebook):
        tab = ttk.Frame(notebook, padding=10)
        notebook.add(tab, text="导出 Twee")

        # 本地化路径（现在在配置页中设置）

        # YAML 干涉路径
        yaml_frame = ttk.LabelFrame(tab, text="YAML 强制干涉路径", padding=5)
        yaml_frame.pack(fill='x', pady=(0, 10))

        yaml_row = tk.Frame(yaml_frame)
        yaml_row.pack(fill='x', pady=5)
        ttk.Label(yaml_row, text="yaml目录路径（强制指定节点关系）:", width=30).pack(side='left')
        ttk.Entry(yaml_row, textvariable=self.twee_override_dir_var, width=60).pack(side='left', padx=5)
        ttk.Button(yaml_row, text="浏览...", command=self._browse_override_dir).pack(side='left')

        # Twee 输出路径
        twee_out_frame = ttk.LabelFrame(tab, text="Twee 输出路径", padding=5)
        twee_out_frame.pack(fill='x', pady=(0, 10))

        twee_out_row = tk.Frame(twee_out_frame)
        twee_out_row.pack(fill='x', pady=5)
        ttk.Label(twee_out_row, text="Twee 输出目录:", width=20).pack(side='left')
        ttk.Entry(twee_out_row, textvariable=self.twee_output_dir_var, width=60).pack(side='left', padx=5)
        ttk.Button(twee_out_row, text="浏览...", command=self._browse_twee_dir).pack(side='left')

        # 导出选项
        opt_frame = ttk.LabelFrame(tab, text="导出选项", padding=5)
        opt_frame.pack(fill='x', pady=(0, 10))

        self.export_mode_var = tk.StringVar(value='selected')
        ttk.Radiobutton(opt_frame, text="导出已选事件包",
                         variable=self.export_mode_var,
                         value='selected').pack(anchor='w', pady=2)
        ttk.Radiobutton(opt_frame, text="导出所有已反编译的事件包",
                         variable=self.export_mode_var,
                         value='all_decompiled').pack(anchor='w', pady=2)

        # 操作按钮
        action_frame = tk.Frame(tab)
        action_frame.pack(fill='x', pady=10)

        self.export_btn = ttk.Button(action_frame, text="开始导出",
                                      command=self._run_export, style='Accent.TButton')
        self.export_btn.pack(side='left', padx=5)

        ttk.Button(action_frame, text="打开 Twee 输出目录",
                    command=self._open_twee_dir).pack(side='left', padx=5)

        # 导出日志
        log_frame = ttk.LabelFrame(tab, text="导出日志", padding=5)
        log_frame.pack(fill='both', expand=True)

        self.export_log = tk.Text(log_frame, height=12, font=('Consolas', 10), state='disabled')
        self.export_log.pack(fill='both', expand=True)

    def _browse_lang_dir(self):
        path = filedialog.askdirectory(title="选择本地化文本目录")
        if path:
            self.lang_dir_var.set(path)
            self._save_all_config()

    def _browse_override_dir(self):
        path = filedialog.askdirectory(title="选择 YAML 干涉目录")
        if path:
            self.twee_override_dir_var.set(path)
            self._save_all_config()

    def _browse_twee_dir(self):
        path = filedialog.askdirectory(title="选择 Twee 输出目录")
        if path:
            self.twee_output_dir_var.set(path)
            self._save_all_config()

    def _run_export(self):
        mode = self.export_mode_var.get()

        if mode == 'selected' and not self.selected_set:
            messagebox.showwarning("提示", "请先在【目标选择】标签页中选择事件包。")
            return

        lang_dir = self.lang_dir_var.get()
        if not os.path.isdir(lang_dir):
            messagebox.showerror("错误", f"本地化目录不存在:\n{lang_dir}")
            return

        dll_output_dir = self.dll_output_dir_var.get()
        if not os.path.isdir(dll_output_dir):
            messagebox.showerror("错误", f"反编译输出目录不存在:\n{dll_output_dir}\n请先反编译。")
            return

        output_dir = self.twee_output_dir_var.get()
        override_dir = self.twee_override_dir_var.get()

        self.export_log.config(state='normal')
        self.export_log.delete('1.0', 'end')

        def log_msg(msg):
            def _do():
                self.export_log.config(state='normal')
                self.export_log.insert('end', msg + '\n')
                self.export_log.see('end')
                self.export_log.config(state='disabled')
            self.root.after(0, _do)

        def task():
            if mode == 'all_decompiled':
                # 遍历所有已反编译的目录
                if not os.path.isdir(dll_output_dir):
                    log_msg("[错误] 反编译输出目录不存在")
                    return
                packages = []
                for item in sorted(os.listdir(dll_output_dir)):
                    item_path = os.path.join(dll_output_dir, item)
                    if os.path.isdir(item_path):
                        overview = os.path.join(item_path, f"{item}.cs")
                        if os.path.exists(overview):
                            packages.append(item)
                if not packages:
                    log_msg("[提示] 未找到已反编译的事件包")
                    return
                log_msg(f"发现 {len(packages)} 个已反编译的事件包，开始导出...")
            else:
                # 导出已选
                packages = [dll.replace('.dll', '') for dll in self.selected_set]
                log_msg(f"导出已选的 {len(packages)} 个事件包...")

            success = 0
            failed = 0
            for pkg_name in packages:
                log_msg(f"\n处理: {pkg_name}")
                pkg_dir = os.path.join(dll_output_dir, pkg_name)
                if not os.path.isdir(pkg_dir):
                    log_msg(f"  [跳过] 目录不存在: {pkg_dir}")
                    failed += 1
                    continue

                # 使用 subprocess 调用 converter
                cmd = [
                    sys.executable, CONVERTER_SCRIPT,
                    pkg_name,
                    '--dll-dir', dll_output_dir,
                    '--lang-dir', lang_dir,
                    '--output', output_dir,
                    '--override-dir', override_dir,
                ]
                log_msg(f"  运行: python taiwu_twee_converter.py {pkg_name}")
                try:
                    result = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                    # 判断成功：退出码为 0 且 stdout 不含 [错误]
                    has_error = '[错误]' in result.stdout or '[失败]' in result.stdout
                    if result.returncode == 0 and not has_error:
                        log_msg(f"  [完成]")
                        success += 1
                    elif has_error:
                        log_msg(f"  [失败] 转换器报告了错误")
                        failed += 1
                    else:
                        log_msg(f"  [失败] 退出码={result.returncode}")
                        if result.stderr:
                            log_msg(f"      stderr: {result.stderr[:200]}")
                        failed += 1
                    # 输出 stdout 中的关键行
                    for line in result.stdout.split('\n'):
                        line = line.strip()
                        if line and not line.startswith('='):
                            log_msg(f"    {line}")
                except subprocess.TimeoutExpired:
                    log_msg(f"  [超时]")
                    failed += 1
                except Exception as e:
                    log_msg(f"  [异常] {e}")
                    failed += 1

            log_msg(f"\n{'='*50}")
            log_msg(f"导出完成: 成功 {success}, 失败 {failed}")
            self._update_status(f'导出完成: 成功 {success}, 失败 {failed}')

        threading.Thread(target=task, daemon=True).start()

    def _open_twee_dir(self):
        path = self.twee_output_dir_var.get()
        if os.path.isdir(path):
            os.startfile(path)
        else:
            messagebox.showwarning("提示", "Twee 输出目录不存在")

    # ──────── 工具方法 ────────

    def _update_status(self, text):
        def _do():
            self.status_var.set(text)
        self.root.after(0, _do)

    def _on_close(self):
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == '__main__':
    app = TaiwuManagerGUI()
    app.run()
