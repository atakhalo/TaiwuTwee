#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
太吾绘卷 剧情转换工具 (DLL → Twee)
将反编译的事件DLL代码 + 本地化文本 导出为 Twine/SugarCube 兼容的 .twee 格式
"""

import os
import re
import sys
import json
import glob
from pathlib import Path

# ============================================================
# 配置区
# ============================================================
DLL_OUTPUT_DIR = r"TaiwuEventDllOutput"
LANGUAGE_DIR = r"C:\Program Files (x86)\Steam\steamapps\common\The Scroll Of Taiwu\Event\EventLanguages"
OUTPUT_DIR = r"twee_output"
YAML_OVERRIDE_DIR = r"twee_overrides"

# 白名单标签（从单独文件导入）
from whitelist_tags import WHITELIST_TAGS

# ============================================================
# 工具函数
# ============================================================

def extract_guid_from_filename(filename):
    """从文件名 TaiwuEvent_86886176d87e48ddbf9b0d63f049fec1.cs 提取 GUID"""
    m = re.search(r'TaiwuEvent_([0-9a-fA-F]{32})\.cs', filename)
    if m:
        raw = m.group(1)
        return f'{raw[0:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:32]}'
    return None


def extract_guid_from_text(text):
    """从代码中提取 Guid.Parse("...") 的 GUID"""
    m = re.search(r'Guid\.Parse\s*\(\s*"([^"]+)"\s*\)', text)
    if m:
        return m.group(1)
    return None


def normalize_guid(g):
    """统一 GUID 格式为小写"""
    return g.strip().lower()


def parse_localization(filepath):
    """
    解析本地化文本文件
    返回: dict[guid] = {
        'event_name': str,
        'event_content': str,
        'options': [str],  # Option_1, Option_2, ...
    }
    """
    result = {}
    current_guid = None
    current_name = None
    current_content = None
    current_options = []

    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    for line in lines:
        line = line.rstrip('\n').rstrip('\r')

        # Group line
        m = re.match(r'^- Group\s*:\s*(.+)', line)
        if m:
            group_name = m.group(1).strip()

        m = re.match(r'^- EventGuid\s*:\s*(\S+)', line)
        if m:
            # Save previous
            if current_guid:
                result[normalize_guid(current_guid)] = {
                    'event_name': current_name or '',
                    'event_content': current_content or '',
                    'options': current_options,
                }
            current_guid = m.group(1).strip()
            current_name = None
            current_content = None
            current_options = []

        m = re.match(r'\s+- EventName\s*:\s*(.*)', line)
        if m and current_guid:
            current_name = m.group(1).strip()

        m = re.match(r'\s+-- EventContent\s*:\s*(.*)', line)
        if m and current_guid:
            current_content = m.group(1).strip()

        m = re.match(r'\s+-- Option_(\d+)\s*:\s*(.*)', line)
        if m and current_guid:
            current_options.append(m.group(2).strip())

    # Last entry
    if current_guid:
        result[normalize_guid(current_guid)] = {
            'event_name': current_name or '',
            'event_content': current_content or '',
            'options': current_options,
        }

    return result


def parse_override_yaml(yaml_path):
    """
    解析外部干涉 YAML 文件
    格式:
    graph:
      - node:
        guid: 3c35af6d-5492-4951-a4fd-b4152c70d996
        options:
          - text: 较艺失败
            guid: ae473b6c-e35f-4d00-937b-faf6d94ae452
          - text: 较艺胜利
            guid: 8f8b9c2d-f7f7-4048-8e56-879e5a634ed6
    """
    overrides = {}
    if not os.path.exists(yaml_path):
        return overrides

    try:
        import yaml as yaml_lib
    except ImportError:
        print("[警告] 未安装 PyYAML，尝试使用内置简易解析...")
        return _simple_yaml_parse(yaml_path)

    with open(yaml_path, 'r', encoding='utf-8') as f:
        data = yaml_lib.safe_load(f)

    if not data or 'graph' not in data:
        return overrides

    for item in data['graph']:
        node = item.get('node', {})
        guid = normalize_guid(node.get('guid', ''))
        if not guid:
            continue
        opts = node.get('options', [])
        override_options = []
        for opt in opts:
            override_options.append({
                'text': opt.get('text', ''),
                'target_guid': normalize_guid(opt.get('guid', '')),
            })
        overrides[guid] = override_options

    return overrides


def _simple_yaml_parse(filepath):
    """简易 YAML 解析（当 PyYAML 未安装时）"""
    overrides = {}
    current_guid = None
    current_options = []

    with open(filepath, 'r', encoding='utf-8') as f:
        lines = f.readlines()

    for line in lines:
        line = line.rstrip()
        m = re.match(r'\s+guid:\s*(\S+)', line)
        if m:
            guid = normalize_guid(m.group(1))
            # 检查上一级是否是 node
            current_guid = guid
            current_options = []
            continue

        m = re.match(r'\s+text:\s*(.*)', line)
        if m and current_guid:
            text = m.group(1).strip().strip('"').strip("'")
            current_options.append({'text': text, 'target_guid': ''})
            continue

        m = re.match(r'\s+guid:\s*(\S+)', line)
        if m and current_guid and current_options:
            current_options[-1]['target_guid'] = normalize_guid(m.group(1))
            continue

        # 遇到下一个 node 或 graph 结束，保存当前
        if re.match(r'\s+node:', line) and current_guid:
            overrides[current_guid] = current_options
            current_guid = None
            current_options = []

    if current_guid and current_options:
        overrides[current_guid] = current_options

    return overrides


def find_files_by_guid(dll_dir, guid):
    """根据 GUID 找到对应的 CS 文件路径"""
    # 格式: TaiwuEvent_<guid_nodash>.cs
    guid_nodash = guid.replace('-', '')
    pattern = os.path.join(dll_dir, f'TaiwuEvent_{guid_nodash}.cs')
    if os.path.exists(pattern):
        return pattern
    # 也尝试不区分大小写
    for f in os.listdir(dll_dir):
        if f.lower().startswith('taiwuevent_') and f.lower().endswith('.cs'):
            if guid_nodash.lower() in f.lower():
                return os.path.join(dll_dir, f)
    return None


def extract_method_body(text, method_name):
    """从 C# 代码中提取指定方法的方法体（大括号内内容），处理嵌套大括号"""
    pattern = (
        r'(?:public|private|internal|protected)\s+'
        r'(?:override\s+)?(?:static\s+)?(?:\w+\s+)?'
        + re.escape(method_name) + r'\s*\([^)]*\)\s*'
    )
    m = re.search(pattern, text)
    if not m:
        return None

    start = m.end()
    body_start = text.find('{', start)
    if body_start == -1:
        return None

    depth = 1
    i = body_start + 1
    while i < len(text) and depth > 0:
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
        i += 1

    if depth != 0:
        return None
    return text[body_start + 1 : i - 1]


def parse_node_cs(filepath):
    """
    解析单个节点 CS 文件，提取关键信息
    返回: {
        'guid': str,
        'options': [(option_index, target_guid_or_None, has_special_logic)],
        'event_enter_jumps': [(condition_text, target_guid)],
        'special_calls': [(method_name, args)],
        'option_count': int,
    }
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        text = f.read()

    guid = extract_guid_from_text(text)

    # ------ 提取选项数量 ------ 并提取 Behavior 值
    options = []
    option_count = 0
    behavior_values = []

    # 查找 EventOptions 数组
    array_match = re.search(
        r'this\.EventOptions\s*=\s*new\s+TaiwuEventOption\s*\[\s*\](.*?);',
        text, re.DOTALL
    )
    if array_match:
        # 统计大括号内的 new TaiwuEventOption 个数
        option_count = len(re.findall(r'new\s+TaiwuEventOption', array_match.group(1)))
        # 提取每个选项的 Behavior 值
        opt_blocks = re.finditer(
            r'new\s+TaiwuEventOption\s*\{([^}]+?)\}',
            array_match.group(1), re.DOTALL
        )
        for ob in opt_blocks:
            bm = re.search(r'Behavior\s*=\s*(\d+)', ob.group(1))
            behavior_values.append(int(bm.group(1)) if bm else 0)

    # 如果没有找到标准数组，尝试找 new TaiwuEventOption[] { ... }
    if option_count == 0:
        option_count = len(re.findall(r'this\.EventOptions\[(\d+)\]\.', text))
        if option_count == 0:
            # 可能根本没有选项
            option_count = 0

    # ------ 提取每个选项的 Select 返回值 ------
    for i in range(option_count):
        idx = i + 1
        # 找 OnOptionXSelect() 方法
        method_body = extract_method_body(text, f'OnOption{idx}Select')
        if method_body is None:
            options.append((idx, None, False, None, [],
                             behavior_values[idx - 1] if idx - 1 < len(behavior_values) else 0, False))
            continue

        # 检查特殊调用并提取其中的 GUID
        special_match = re.search(
            r'EventHelper\.(\w+)\s*\(([^)]+)\)',
            method_body
        )
        has_special = bool(special_match)
        special_next_guid = None
        if special_match:
            method_name = special_match.group(1)
            args_str = special_match.group(2)
            args = [a.strip() for a in args_str.split(',')]

            # EventHelper 方法名 → 事件ID参数的索引(0-based)
            EVENT_ID_ARG_MAP = {
                # 战斗相关
                'StartCombat': 2,                          # (charId/configId, combatConfigId, combatCompleteEvent, argBox)
                'StartPickupCombatContinuously': 2,         # (charIds, combatConfigId, combatCompleteEvent, argBox)
                'StartCombatWithMapRandomEnemyGroup': 2,    # (group, combatConfigId, combatCompleteEvent, argBox)
                # 生活技艺战斗
                'StartLifeSkillCombat': 2,                  # (characterId, lifeSKillType, onFinishEventId, argBox)
                'StartLifeSkillCombatHideTaiwuAudience': 2, # (characterId, lifeSKillType, onFinishEventId, argBox)
                'StartLifeSkillCombatWithRandomEnemy': 2,   # (templateId, lifeSKillType, onFinishEventId, argBox)
                # 剃头
                'StartShavingAction': 2,                    # (cutterCharId, targetCharId, shavingFinishEventId, argBox)
                'StartShavingActionWithTimeLimit': 2,        # (cutterCharId, targetCharId, shavingFinishEventId, time, argBox)
                # 斗蛐蛐
                'StartCricketCombatWithChild': 1,            # (enemyId, onFinishEventId, argBox)
                'StartCricketCombat': 1,                     # (enemyId, onFinishEventId, argBox)
                'StartCricketCombatWithConfig': 5,           # (charId, doubleDmg, onlyNoInjury, minGrade, maxGrade, onFinishEventId, argBox)
                # 播放CG
                'PlayCg': 1,                                # (cgName, onCompleteEventId, argBox)
                # 医疗/商店
                'StartDoctorAction': 1,                      # (charId, onCompleteEventId, argBox)
                'StartMerchantShopAction': 0,                # (onCompleteEventId, argBox)
                # 跨包跳转
                'ExitMajorEvent': 1,                         # (argBox, nextEventId) — 实际上 ExitMajorEvent 的签名是 (EventArgBox, string postEvent)
                # 选择界面
                'StartSelectCombatSkill': 2,                 # (charId, combatSKillIdList, nextEventGuid, argBox)
                'StartSelectChar': 0,                        # (selectCompleteEvent, argBox, predicate)
                'StartUltimateSelectCharacterForDirectSamsaraMother': 0, # (selectCompleteEvent, argBox)
                'StartSelectSoul': 0,                        # (selectCompleteEvent, argBox)
                'StartCommonSelectCharacterFeature': 1,      # (list, afterEvent, saveKey, contentKey, eventTexture, argBox)
                # 龙语琼 related
                'JiaoConfirmNurturance': 0,                  # (afterEvent, argBox)
                'JiaoShowDialog': 2,                         # (dialogTitleIdName, dialogContentIdName, nextEventGuid, argBox)
                # 驿站
                'StartUnlockTaiwuStation': 1,                # (argBox, afterEvent)
                # 还恩
                'ApplyVowRewards': 0,                        # (afterEvent, argBox, selectIgnore)
                'FinishVowJumpAsJoinGroup': 0,               # (afterEvent, argBox)
                'FinishVowJumpAsJoinOrganization': 0,         # (afterEvent, argBox)
                # 商会/交易
                'TransferCaravanItemToTaiwu': 4,             # (caravanId, index, itemKey1, itemKey2, afterEvent, argBox)
                # 动画/音效
                'PlayLoongDebuffAnimation': 1,               # (templateId, afterEvent, argBox)
                # 月度通知
                'OpenMonthNotifyForStartCricketContent': 0,   # (listenEventId, argBox)
            }
            arg_idx = EVENT_ID_ARG_MAP.get(method_name)
            if arg_idx is not None and len(args) > arg_idx:
                special_next_guid = args[arg_idx].strip('"').strip("'")

        # 提取 return 的 GUID
        ret_match = re.search(r'return\s+"([^"]*)"\s*;', method_body)
        target_guid = ret_match.group(1) if ret_match else None

        # 如果 return 是变量（没有直接 GUID），则从方法体中提取所有条件分支 GUID
        fallback_guids = []
        if not target_guid:
            # 先尝试特殊调用
            if special_next_guid:
                target_guid = special_next_guid
            else:
                # 搜索方法体中所有 GUID 字面量（条件分支中的赋值）
                fallback_guids = list(set(re.findall(
                    r'"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"',
                    method_body
                )))

        options.append((idx, target_guid, has_special, special_next_guid, fallback_guids,
                         behavior_values[idx - 1] if idx - 1 < len(behavior_values) else 0, False))

    # ------ 提取 OnEventEnter 中的跳转 (中转节点) ------
    event_enter_jumps = []
    enter_body = extract_method_body(text, 'OnEventEnter')
    if enter_body:

        # 提取 ToEvent 调用
        to_event_calls = list(re.finditer(
            r'EventHelper\.ToEvent\s*\(\s*"([^"]*)"\s*\)',
            enter_body
        ))
        for te in to_event_calls:
            target = te.group(1)
            if target:  # 跳过空字符串
                event_enter_jumps.append(('', target))

        # 尝试提取条件分支中的 ToEvent
        # 模式: if (condition) { EventHelper.ToEvent("guid"); } else { EventHelper.ToEvent("guid"); }
        if_statements = re.finditer(
            r'if\s*\((.*?)\)\s*\{(.*?)EventHelper\.ToEvent\s*\(\s*"([^"]*)"\s*\)\s*;?\s*\}'
            r'(?:\s*else\s*\{(.*?)EventHelper\.ToEvent\s*\(\s*"([^"]*)"\s*\)\s*;?\s*\})?',
            enter_body, re.DOTALL
        )
        for is_match in if_statements:
            condition = is_match.group(1).strip()
            true_target = is_match.group(3)
            false_target = is_match.group(5)

            event_enter_jumps = []  # 替换为条件跳转
            if true_target:
                event_enter_jumps.append((f"if ({condition})", true_target))
            if false_target:
                event_enter_jumps.append((f"else", false_target))

        # 也找 switch 等复杂逻辑
        # 这里只处理 if/else 和直接调用, 更复杂的留到外部 YAML 处理

    # ---- 备选提取：如果标准模式没提取到，尝试从方法体中找所有 GUID ----
    if not event_enter_jumps and enter_body:
        # 搜索所有直接 ToEvent("guid") 调用
        direct_calls = re.findall(
            r'EventHelper\.ToEvent\s*\(\s*"([^"]*)"\s*\)',
            enter_body
        )
        for guid in direct_calls:
            if guid:
                if guid not in [t for _, t in event_enter_jumps]:
                    event_enter_jumps.append(('', guid))

        # 如果仍然没有，搜索方法体中所有 GUID 字面量
        if not event_enter_jumps:
            all_guids = re.findall(
                r'"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"',
                enter_body
            )
            for found_guid in all_guids:
                if found_guid not in [t for _, t in event_enter_jumps]:
                    event_enter_jumps.append(('', found_guid))

    # 提取判断依据的变量名（从 enter_body 中查找 ArgBox.Get / GetAdventureParameter）
    enter_condition = ''
    if enter_body and event_enter_jumps and any(c for c, _ in event_enter_jumps):
        vm = re.search(r'ArgBox\.Get\s*\(\s*["\'](\w+)["\']', enter_body)
        if vm:
            enter_condition = vm.group(1)
        if not enter_condition:
            am = re.search(r'GetAdventureParameter\s*\(\s*["\'](\w+)["\']', enter_body)
            if am:
                enter_condition = am.group(1)

    # ------ 提取特殊调用 (StartLifeSkillCombatHideTaiwuAudience 等) ------
    special_calls = []
    # 在所有方法中查找特殊调用
    for m in re.finditer(r'EventHelper\.(\w+)\s*\(([^)]*)\)', text):
        method_name = m.group(1)
        args_str = m.group(2)
        args = [a.strip() for a in args_str.split(',')]
        special_calls.append((method_name, args))

    return {
        'guid': normalize_guid(guid) if guid else None,
        'options': options,
        'event_enter_jumps': event_enter_jumps,
        'special_calls': special_calls,
        'enter_condition': enter_condition,
        'option_count': option_count,
    }


def parse_overview_cs(filepath):
    """
    解析总览 CS 文件，获取事件列表和 Group 信息
    返回: {
        'group': str,
        'event_guids': [str],  # 保持顺序
    }
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        text = f.read()

    group_m = re.search(r'base\.Group\s*=\s*"([^"]+)"', text)
    group = group_m.group(1) if group_m else None

    # 提取所有 new TaiwuEvent_<guid>() 调用
    event_guids = []
    for m in re.finditer(r'new\s+TaiwuEvent_([0-9a-fA-F]{32})\s*\(\)', text):
        raw = m.group(1)
        guid = f'{raw[0:8]}-{raw[8:12]}-{raw[12:16]}-{raw[16:20]}-{raw[20:32]}'
        event_guids.append(normalize_guid(guid))

    return {
        'group': group,
        'event_guids': event_guids,
    }


def process_event_text(text):
    """
    处理事件文本中的特殊标签
    - 白名单标签 → 替换为指定内容
    - 其他标签 → 转义 &lt; &gt;
    """
    if not text:
        return text

    # 1. 先处理白名单标签（替换为指定内容）
    for pattern, replacement in WHITELIST_TAGS:
        text = re.sub(pattern, replacement, text)

    # 2. 剩余的 <...> 标签做转义
    # 但保留 <NL> 等通用标签
    # 方法：找到所有形如 <xxx /> 或 <xxx> 但不在白名单中的，转义
    # 先保护 <NL>
    text = text.replace('<NL>', '\n')  # <NL> 转为换行

    # 将剩余的 < > 转义（但避免重复转义已有的 &lt; &gt;）
    text = re.sub(r'<(?!lt;)([^>]+)>', lambda m: f'&lt;{m.group(1)}&gt;', text)

    return text


def build_node_name(event_name, short_guid):
    """
    构建 Twee 节点名
    格式: EventName
    如果 EventName 为空，使用 short_guid
    """
    if event_name:
        # 移除可能冲突的字符
        name = event_name.strip()
        return name
    return f"node_{short_guid}"


def resolve_target_node_name(target_guid, guid_to_name):
    """将目标 GUID 解析为节点名"""
    target_guid = normalize_guid(target_guid)
    if target_guid in guid_to_name:
        return guid_to_name[target_guid]
    # 如果找不到，用 short GUID
    short = target_guid[:8]
    return f"node_{short}"


# ============================================================
# 主转换逻辑
# ============================================================

def convert_event_package(package_name, dll_dir, lang_file, overrides=None):
    """
    转换单个事件包
    package_name: 如 "Taiwu_EventPackage_SectMainStoryRanshanAdventure1"
    dll_dir: DLL 反编译输出目录
    lang_file: 本地化文本文件路径
    overrides: 外部干涉的选项覆盖 dict[guid] -> [options]
    """
    if overrides is None:
        overrides = {}

    print(f"\n{'='*60}")
    print(f"转换: {package_name}")
    print(f"{'='*60}")

    # 1. 解析总览文件
    overview_path = os.path.join(dll_dir, f"{package_name}.cs")
    if not os.path.exists(overview_path):
        print(f"[错误] 找不到总览文件: {overview_path}")
        return None

    overview = parse_overview_cs(overview_path)
    group_name = overview['group'] or package_name
    event_guids = overview['event_guids']

    print(f"  组名: {group_name}")
    print(f"  事件节点数: {len(event_guids)}")

    # 2. 解析本地化文本
    localization = {}
    if lang_file and os.path.exists(lang_file):
        localization = parse_localization(lang_file)
        print(f"  本地化条目数: {len(localization)}")
    else:
        print(f"  [警告] 找不到本地化文件: {lang_file}")

    # 3. 解析每个节点 CS 文件
    nodes_info = {}
    unresolved_guids = set()
    for guid in event_guids:
        cs_path = find_files_by_guid(dll_dir, guid)
        if not cs_path:
            print(f"  [警告] 找不到节点文件: {guid}")
            unresolved_guids.add(guid)
            continue
        info = parse_node_cs(cs_path)
        if info['guid']:
            nodes_info[info['guid']] = info
        else:
            # 用文件名中的 GUID
            nodes_info[guid] = info
            info['guid'] = guid

    # 4. 查找不在总览列表中的节点（通过引用发现）
    all_mentioned_guids = set()
    for guid, info in nodes_info.items():
        for _, target, _, _, _, _, _ in info.get('options', []):
            if target and target not in event_guids:
                all_mentioned_guids.add(target)
        for _, target in info['event_enter_jumps']:
            if target and target not in event_guids:
                all_mentioned_guids.add(target)

    # 尝试加载被引用但不在列表中的节点
    for guid in all_mentioned_guids:
        if guid not in nodes_info:
            cs_path = find_files_by_guid(dll_dir, guid)
            if cs_path:
                info = parse_node_cs(cs_path)
                if info['guid']:
                    nodes_info[info['guid']] = info
                    print(f"  [附加] 发现额外节点: {guid[:8]}...")

    # 5. 构建 GUID → 节点名 映射
    guid_to_name = {}
    name_counter = {}
    for guid, info in nodes_info.items():
        loc = localization.get(guid, {})
        event_name = loc.get('event_name', '') or ''
        short_guid = guid[:8]

        if event_name:
            name = event_name
        else:
            name = f"node_{short_guid}"

        # 处理重名
        if name in name_counter:
            name_counter[name] += 1
            name = f"{name}-{name_counter[name]}"
        else:
            name_counter[name] = 1

        guid_to_name[guid] = name

    # ---- 处理选项中的条件分支：创建虚拟中转节点 ----
    for guid in list(nodes_info.keys()):
        info = nodes_info[guid]
        new_options = []
        for idx, target_guid, has_special, special_next_guid, fallback_guids, behavior, is_loop_entry in info.get('options', []):
            if not target_guid and fallback_guids and len(fallback_guids) >= 2:
                # 创建虚拟中转节点
                branch_id = f"__BRANCH__{guid}__opt{idx}__"
                branch_name = f"{guid_to_name.get(guid, guid[:8])}-选项{idx}-选项中转"

                # 从方法体中提取条件名
                cs_path = find_files_by_guid(dll_dir, guid)
                branch_condition = ''
                if cs_path:
                    with open(cs_path, 'r', encoding='utf-8') as bf:
                        cs_text = bf.read()
                    body = extract_method_body(cs_text, f'OnOption{idx}Select')
                    if body:
                        # 提取条件判断依据
                        cm = re.search(r'(Get\w+)\s*\(', body)
                        if cm:
                            branch_condition = cm.group(1)
                        if not branch_condition:
                            cm = re.search(r'ArgBox\.Get\s*\(\s*["\'](\w+)["\']', body)
                            if cm:
                                branch_condition = cm.group(1)

                # 添加到 nodes_info（用 normalize 后的键）
                normalized_branch_id = normalize_guid(branch_id)
                nodes_info[normalized_branch_id] = {
                    'options': [],
                    'event_enter_jumps': [(branch_condition, fg) for fg in fallback_guids],
                    'special_calls': [],
                    'enter_condition': branch_condition,
                    'option_count': 0,
                }
                # 添加到 guid_to_name
                guid_to_name[normalize_guid(branch_id)] = branch_name
                # 修改原选项指向虚拟节点
                new_options.append((idx, normalized_branch_id, False, None, [],
                                     behavior, is_loop_entry))
            else:
                new_options.append((idx, target_guid, has_special, special_next_guid, fallback_guids,
                                     behavior, is_loop_entry))
        info['options'] = new_options

    # ---- 检测多入口：计算每个节点的入度 ----
    has_incoming = set()
    for guid, info in nodes_info.items():
        for _, target_guid, has_special, special_next_guid, fallback_guids, _, _ in info.get('options', []):
            if target_guid:
                has_incoming.add(normalize_guid(target_guid))
            elif fallback_guids:
                for fb in fallback_guids:
                    has_incoming.add(normalize_guid(fb))
            elif has_special and special_next_guid:
                has_incoming.add(normalize_guid(special_next_guid))
        for _, target in info.get('event_enter_jumps', []):
            if target:
                has_incoming.add(normalize_guid(target))
    for guid, opts in overrides.items():
        for opt in opts:
            tg = normalize_guid(opt.get('target_guid', ''))
            if tg:
                has_incoming.add(tg)

    entry_guid = event_guids[0] if event_guids else None
    alt_entries = []
    skipped_entries = []
    for guid in event_guids:
        if guid not in has_incoming:
            # 检查节点是否有实质内容（EventContent 或选项）
            loc = localization.get(guid, {})
            has_content = bool(loc.get('event_content', '')) or bool(loc.get('options', []))
            info = nodes_info.get(guid, {})
            has_auto_options = bool(info.get('event_enter_jumps', [])) or bool(info.get('options', []))
            if has_content or has_auto_options:
                alt_entries.append(guid)
            else:
                skipped_entries.append(guid)

    if skipped_entries:
        names = [guid_to_name.get(g, g[:8]) for g in skipped_entries]
        print(f"  [提示] {len(skipped_entries)} 个无内容节点被排除出入口: {', '.join(names)}")

    multi_entry_node = None
    if len(alt_entries) >= 1:
        # 创建虚拟总入口节点
        multi_entry_node = f"__MULTI_ENTRY__{package_name}__"
        # 加入 nodes_info，用于布局计算
        nodes_info[multi_entry_node] = {
            'options': [(i+1, g, False, None, [], 0, False) for i, g in enumerate(alt_entries)],
            'event_enter_jumps': [],
            'special_calls': [],
            'enter_condition': '',
            'option_count': len(alt_entries),
        }
        # 加入 event_guids 最前面（让布局从它开始）
        event_guids.insert(0, multi_entry_node)
        guid_to_name[multi_entry_node] = '总入口'
        print(f"  检测到 {len(alt_entries)} 个入口节点，已创建总入口包装器")

    # ---- 选项文本前缀 ----
    BEHAVIOR_NAMES = {1: '刚正', 2: '仁善', 3: '中庸', 4: '叛逆', 5: '唯我'}

    def prefix_option_text(opt_text, behavior, is_loop_entry):
        prefix = ''
        if behavior in BEHAVIOR_NAMES:
            prefix = BEHAVIOR_NAMES[behavior]
        elif is_loop_entry:
            prefix = '👁'
        if prefix:
            opt_text = f'（{prefix}）{opt_text}'
        return opt_text

    def _make_cross_package_option(full_guid, entry_name):
        """生成跨包跳转选项文本，指向总入口"""
        text = f"事件后续不在本故事中，请回到故事总入口重新选择事件。（后续guid为{full_guid}）"
        return f"[[{text}->{entry_name}]]"

    # 6. 生成 Twee 内容
    lines = []

    # 文件头
    # 确定入口节点
    if multi_entry_node:
        entry_guid = multi_entry_node
    else:
        entry_guid = event_guids[0] if event_guids else None
    entry_name = guid_to_name.get(entry_guid, 'Start') if entry_guid else 'Start'

    lines.append(":: StoryTitle")
    lines.append(group_name)
    lines.append("")
    lines.append("")
    lines.append(":: StoryData")
    lines.append('{')
    lines.append(f'  "ifid": "{package_name}",')
    lines.append('  "format": "Harlowe",')
    lines.append('  "format-version": "3.3.9",')
    lines.append(f'  "start": "{entry_name}",')
    lines.append('  "zoom": 1')
    lines.append('}')
    lines.append("")

    # 节点布局计算（简单树形布局）
    layout_positions = calculate_layout(event_guids, nodes_info, guid_to_name, overrides)

    # 写入每个节点
    written_nodes = set()
    for guid in event_guids:
        if guid not in nodes_info:
            _write_placeholder_node(lines, guid, localization, guid_to_name, layout_positions, entry_name)
            written_nodes.add(guid)
            continue

        info = nodes_info[guid]
        loc = localization.get(guid, {})
        node_name = guid_to_name.get(guid, f"node_{guid[:8]}")
        pos = layout_positions.get(guid, "800,350")

        # 检查是否有外部干涉
        override_options = overrides.get(guid, None)

        lines.append(f":: {node_name} {{\"position\":\"{pos}\",\"size\":\"100,100\"}}")

        # 事件内容
        event_content = loc.get('event_content', '')
        if guid == multi_entry_node:
            # 虚拟总入口节点
            lines.append('请选择一个事件开始')
            lines.append('')
        elif event_content:
            processed = process_event_text(event_content)
            if processed:
                lines.append(processed)
                lines.append("")

        # --- 处理选项 ---
        # 优先级: 外部干涉 > 中转节点(OnEventEnter) > 普通选项
        options_output = []

        if override_options is not None:
            # 外部干涉
            for opt in override_options:
                target_name = resolve_target_node_name(opt['target_guid'], guid_to_name)
                text = opt['text']
                options_output.append(f"[[{text}->{target_name}]]")
        else:
            if info['event_enter_jumps']:
                # 中转节点：EventHelper.ToEvent 作为选项
                # 从解析结果中获取判断依据
                display_condition = info.get('enter_condition', '')
                if display_condition:
                    lines.append(f"（根据 {display_condition} 判断）")
                    lines.append("")
                for condition_text, target in info['event_enter_jumps']:
                    if target:
                        if normalize_guid(target) in guid_to_name:
                            target_name = resolve_target_node_name(target, guid_to_name)
                            target_loc = localization.get(normalize_guid(target), {})
                            target_event_name = target_loc.get('event_name', '') or target[:8]
                            options_output.append(f"[[{target_event_name}->{target_name}]]")
                        else:
                            options_output.append(_make_cross_package_option(target, entry_name))

            if info['options']:
                # 普通选项
                for idx, target_guid, has_special, special_next_guid, fallback_guids, behavior, is_loop_entry in info['options']:
                    # 从 options 元组中直接获取特殊调用的目标 GUID
                    special_next = special_next_guid

                    # 选项文本
                    opt_idx = idx - 1  # 0-based
                    opt_text = ''
                    if loc and opt_idx < len(loc.get('options', [])):
                        opt_text = loc['options'][opt_idx]

                    # 虚拟总入口节点：用目标节点的 EventName 作为选项文本
                    if not opt_text and guid == multi_entry_node and target_guid:
                        target_loc = localization.get(normalize_guid(target_guid), {})
                        opt_text = target_loc.get('event_name', '') or target_guid[:8]

                    if not opt_text:
                        opt_text = f"选项{idx}"

                    # 处理选项文本中的标签
                    opt_text = process_event_text(opt_text)
                    opt_text = prefix_option_text(opt_text, behavior, is_loop_entry)

                    if not opt_text:
                        opt_text = f"选项{idx}"

                    # 确定目标 GUID：优先用 OnOptionSelect 返回值，其次用特殊调用的参数
                    effective_target = target_guid
                    if not effective_target and has_special and special_next:
                        effective_target = special_next

                    if effective_target:
                        if normalize_guid(effective_target) in guid_to_name:
                            target_name = resolve_target_node_name(effective_target, guid_to_name)
                            if has_special and special_next:
                                if '较艺' in opt_text or '比武' in opt_text:
                                    options_output.append(f"[[{opt_text}->{target_name}]]")
                                else:
                                    options_output.append(f"[[{opt_text}（触发外部事件，如战斗、较艺）->{target_name}]]")
                            else:
                                options_output.append(f"[[{opt_text}->{target_name}]]")
                        else:
                            options_output.append(_make_cross_package_option(effective_target, entry_name))
                    elif fallback_guids and len(fallback_guids) == 1:
                        if normalize_guid(fallback_guids[0]) in guid_to_name:
                            fb_name = resolve_target_node_name(fallback_guids[0], guid_to_name)
                            options_output.append(f"[[{opt_text}->{fb_name}]]")
                        else:
                            options_output.append(_make_cross_package_option(fallback_guids[0], entry_name))
                    elif fallback_guids and len(fallback_guids) >= 2:
                        # 多分支：应该已被虚拟中转节点处理，若未处理则直接取第一个
                        if normalize_guid(fallback_guids[0]) in guid_to_name:
                            fb_name = resolve_target_node_name(fallback_guids[0], guid_to_name)
                            options_output.append(f"[[{opt_text}->{fb_name}]]")
                        else:
                            options_output.append(_make_cross_package_option(fallback_guids[0], entry_name))
                    else:
                        # 没有目标 GUID 的选项（如 EscOption 等）
                        options_output.append(f"[[{opt_text}(事件结束，请回到故事总入口重新选择事件)->{entry_name}]]")

        # 如果没有任何选项，添加回到总入口的选项
        if not options_output:
            options_output.append(f"[[事件结束，请回到故事总入口重新选择事件->{entry_name}]]")

        # 写选项
        for opt_line in options_output:
            lines.append(opt_line)

        lines.append("")
        lines.append("")
        written_nodes.add(guid)

    # 添加总览中未出现的节点（被引用但不在列表）
    extra_y = 350 + (len(event_guids) + 1) * 170
    for guid, info in nodes_info.items():
        if guid not in written_nodes:
            node_name = guid_to_name.get(guid, f"node_{guid[:8]}")
            loc = localization.get(guid, {})

            # 虚拟节点在布局中可能没有位置，为它分配一个
            if guid not in layout_positions:
                layout_positions[guid] = f"800,{extra_y}"
                extra_y += 170

            pos = layout_positions.get(guid, "800,350")

            lines.append(f":: {node_name} {{\"position\":\"{pos}\",\"size\":\"100,100\"}}")

            # 判断依据显示（同主循环的中转节点处理）
            display_condition = info.get('enter_condition', '')
            if display_condition:
                lines.append(f"（根据 {display_condition} 判断）")
                lines.append("")

            # 选项
            extra_options = []
            if info['event_enter_jumps']:
                for condition_text, target in info['event_enter_jumps']:
                    if target:
                        if normalize_guid(target) in guid_to_name:
                            target_name = resolve_target_node_name(target, guid_to_name)
                            target_loc = localization.get(normalize_guid(target), {})
                            target_event_name = target_loc.get('event_name', '') or target[:8]
                            extra_options.append(f"[[{target_event_name}->{target_name}]]")
                        else:
                            extra_options.append(_make_cross_package_option(target, entry_name))
            elif info['options']:
                for idx, target_guid, has_special, special_next_guid, fallback_guids, behavior, is_loop_entry in info['options']:
                    opt_idx = idx - 1
                    opt_text = ''
                    if loc and opt_idx < len(loc.get('options', [])):
                        opt_text = loc['options'][opt_idx]
                    if not opt_text:
                        opt_text = f"选项{idx}"
                    opt_text = process_event_text(opt_text)
                    opt_text = prefix_option_text(opt_text, behavior, is_loop_entry)

                    if target_guid:
                        if normalize_guid(target_guid) in guid_to_name:
                            target_name = resolve_target_node_name(target_guid, guid_to_name)
                            extra_options.append(f"[[{opt_text}->{target_name}]]")
                        else:
                            extra_options.append(_make_cross_package_option(target_guid, entry_name))
                    else:
                        extra_options.append(f"[[{opt_text}(事件结束，请回到故事总入口重新选择事件)->{entry_name}]]")

            if extra_options:
                for opt_line in extra_options:
                    lines.append(opt_line)
            else:
                lines.append(f"[[事件结束，请回到故事总入口重新选择事件->{entry_name}]]")

            lines.append("")
            lines.append("")

    # ---- 生成未解析节点报告 ----
    unresolved = []
    for guid in event_guids:
        if guid not in nodes_info or guid in overrides:
            continue
        info = nodes_info[guid]
        loc = localization.get(guid, {})
        name = guid_to_name.get(guid, guid[:8])
        has_content = bool(loc.get('event_content', ''))
        has_jumps = bool(info.get('event_enter_jumps', []))
        has_options = bool(info.get('options', []))

        if not has_jumps and not has_options and has_content:
            unresolved.append(f"    - {name} ({guid[:8]}...)")

    if unresolved:
        print(f"  [注意] 以下 {len(unresolved)} 个节点有内容但未提取到选项:")
        for line in unresolved:
            print(line)
        print(f"  提示: 可通过 YAML override 文件指定这些节点的选项关系")
    else:
        # 统计提取情况
        auto_count = sum(1 for g in event_guids if g in nodes_info and
                        nodes_info[g].get('event_enter_jumps', []))
        override_count = len(overrides)
        option_count = sum(1 for g in event_guids if g in nodes_info and
                          nodes_info[g].get('options', []))
        print(f"  节点提取统计: {option_count} 代码选项 / {auto_count} 自动提取中转 / {override_count} YAML覆盖")

    return '\n'.join(lines)


def _write_placeholder_node(lines, guid, localization, guid_to_name, layout_positions, entry_name='Start'):
    """为找不到CS文件的节点写占位符"""
    loc = localization.get(guid, {})
    node_name = guid_to_name.get(guid, f"node_{guid[:8]}")
    pos = layout_positions.get(guid, "800,350")

    lines.append(f":: {node_name} {{\"position\":\"{pos}\",\"size\":\"100,100\"}}")
    event_content = loc.get('event_content', '')
    if event_content:
        processed = process_event_text(event_content)
        if processed:
            lines.append(processed)
            lines.append("")

    lines.append(f"[[事件结束，请回到故事总入口重新选择事件->{entry_name}]]")
    lines.append("")
    lines.append("")


def calculate_layout(event_guids, nodes_info, guid_to_name, overrides=None):
    """
    两遍布局法：
    Pass 1: 按 event_guids 顺序线性分配所有节点的基本位置
    Pass 2: 根据代码 + override 的父子关系，调整子节点的位置
            - 单一子节点继承父节点 X（线性推进）
            - 多分支子节点从父节点 X 处水平展开
    """
    if overrides is None:
        overrides = {}

    positions = {}
    if not event_guids:
        return positions

    start_x = 800
    start_y = 350
    level_height = 170
    node_spacing = 280

    # 构建完整父子关系（代码选项 + event_enter_jumps + override）
    children_map = {}

    def add_child(parent, child):
        pg = normalize_guid(parent) if parent else None
        cg = normalize_guid(child) if child else None
        if pg and cg and cg in nodes_info:
            children_map.setdefault(pg, {})[cg] = True  # 用 dict 去重

    for guid, info in nodes_info.items():
        for _, target_guid, _, _, fallback_guids, _, _ in info.get('options', []):
            add_child(guid, target_guid)
            if not target_guid and fallback_guids:
                for fb in fallback_guids:
                    add_child(guid, fb)
        for _, target in info.get('event_enter_jumps', []):
            add_child(guid, target)

    for guid, opts in overrides.items():
        for opt in opts:
            add_child(guid, opt.get('target_guid', ''))

    # 转为列表形式
    children_map_list = {k: list(v.keys()) for k, v in children_map.items()}
    print(f"  [布局] 构建了 {len(children_map_list)} 组父子关系")

    # ---- 检测并移除回环节点关系 ----
    # 环: 终点D-04 → D5021 → D5022 → D5023 → 终点D-04
    # 环入口: 被外部节点指向的节点（终点D-04）
    # 回环边: 环中指向入口的边（D5023 → 终点D-04）
    _pm = {}
    for p, children in children_map_list.items():
        for c in children:
            _pm[c] = p

    def _is_ancestor_of(node, ancestor, pm, visited=None):
        if visited is None:
            visited = set()
        if node in visited or node not in pm:
            return False
        visited.add(node)
        if pm[node] == ancestor:
            return True
        return _is_ancestor_of(pm[node], ancestor, pm, visited)

    def _get_cycle_nodes(start, target, pm):
        """从 start 沿 parent_map 追溯到 target，返回路径上所有节点"""
        nodes = {start}
        curr = start
        while curr in pm and curr != target:
            curr = pm[curr]
            nodes.add(curr)
        return nodes

    def _has_outside_parent(node, cmap, cycle_nodes):
        """检查 node 是否有来自 cycle_nodes 外部的父节点"""
        for parent, children in cmap.items():
            if parent not in cycle_nodes and node in children:
                return True
        return False

    # 收集所有可能的回环边
    loop_candidates = []
    for p, children in children_map_list.items():
        for c in children:
            if _is_ancestor_of(p, c, _pm):
                loop_candidates.append((p, c))

    # 只保留 c 是环入口的回环边（有外部入边）
    confirmed_loops = []
    for p, c in loop_candidates:
        cycle_nodes = _get_cycle_nodes(p, c, _pm)
        if _has_outside_parent(c, children_map_list, cycle_nodes):
            confirmed_loops.append((p, c))

    for p, c in confirmed_loops:
        children_map_list[p] = [x for x in children_map_list[p] if x != c]
        if not children_map_list[p]:
            del children_map_list[p]
        # 标记环入口节点指向环内的选项（用于 👁 图标）
        # 例如 终点D-04 → D-05-01-01（入口边），而非 D-05-01-03 → 终点D-04（回环边）
        cycle_nodes = _get_cycle_nodes(p, c, _pm)
        if c in nodes_info:
            for i, opt in enumerate(nodes_info[c].get('options', [])):
                if len(opt) >= 2 and opt[1] is not None:
                    target = normalize_guid(opt[1])
                    if target in cycle_nodes and target != c:
                        lst = list(opt)
                        lst[-1] = True  # is_loop_entry = True
                        nodes_info[c]['options'][i] = tuple(lst)

    if loop_candidates:
        skipped = len(loop_candidates) - len(confirmed_loops)
        print(f"  [布局] 检测到 {len(loop_candidates)} 条候选回环，确认移除 {len(confirmed_loops)} 条（跳过 {skipped} 条前向边）")
    elif confirmed_loops:
        print(f"  [布局] 移除了 {len(confirmed_loops)} 条回环节点关系")

    # ---- Pass 1: 线性分配 ----
    index_of = {normalize_guid(g): i for i, g in enumerate(event_guids)}
    extra_nodes = [g for g in nodes_info if normalize_guid(g) not in index_of]
    print(f"  [布局] Pass1: 为 {len(event_guids)} 个主节点 + {len(extra_nodes)} 个额外节点分配基础位置")

    for i, guid in enumerate(event_guids):
        positions[guid] = f"{start_x},{start_y + i * level_height}"

    offset = len(event_guids)
    for guid in extra_nodes:
        positions[guid] = f"{start_x},{start_y + offset * level_height}"
        offset += 1

    # ---- Pass 2: 根据父子关系调整 ----
    # 收集所有需要调整的父-子关系（按 event_guids 顺序处理，靠前的优先级高）
    # 记录每个子节点已经被哪个父节点调整过，先到先得
    child_claimed = set()

    def reposition(parent_guid, level_children):
        """调整一组兄弟节点的位置"""
        if parent_guid not in positions:
            return
        parent_pos = positions[parent_guid]
        px, py = [int(v) for v in parent_pos.split(',')[:2]]

        ny = py + level_height

        if len(level_children) == 1:
            # 单一子节点：线性继承
            c = level_children[0]
            positions[c] = f"{px},{ny}"
            child_claimed.add(c)
        else:
            # 多分支子节点从父节点 X 处水平展开
            spread = (len(level_children) - 1) * node_spacing // 2
            for i, c in enumerate(level_children):
                cx = px - spread + i * node_spacing
                positions[c] = f"{cx},{ny}"
                child_claimed.add(c)

    # 按 event_guids 顺序遍历父节点，调整子节点位置
    # 先处理主列表，再处理额外节点
    # 重复多遍处理单子链，让线性关系能递归传递
    max_passes = 5
    for _pass in range(max_passes):
        any_repositioned = False
        all_parents = list(event_guids) + extra_nodes
        for guid in all_parents:
            nguid = normalize_guid(guid)
            children = children_map_list.get(nguid, [])
            if children:
                old_positions = {c: positions.get(c) for c in children}
                reposition(guid, children)
                for c in children:
                    if positions.get(c) != old_positions.get(c):
                        any_repositioned = True
        if not any_repositioned:
            break
    print(f"  [布局] Pass2: 父子关系调整完成 (迭代 {_pass+1} 次)")

    # ---- Pass 3: 分支推挤冲突解决 ----
    # 构建父节点映射（从子到父）
    parent_map = {}
    for parent, children in children_map_list.items():
        for child in children:
            parent_map[child] = parent

    # 确定分支根节点列表（多入口总入口的直接子节点，按 X 顺序）
    branch_roots = []
    multi_entry_nodes = [g for g in event_guids if g.startswith('__MULTI_ENTRY__')]
    if multi_entry_nodes:
        # 多入口场景：总入口的直接子节点即为分支根
        me = multi_entry_nodes[0]
        nme = normalize_guid(me)
        branch_roots = list(children_map_list.get(nme, []))
    else:
        # 非多入口场景：取无入度的 event_guids 作为分支根
        has_incoming = set()
        for guid, info in nodes_info.items():
            for _, target_guid, has_special, special_next_guid, fallback_guids, _, _ in info.get('options', []):
                if target_guid:
                    has_incoming.add(normalize_guid(target_guid))
                elif fallback_guids:
                    for fb in fallback_guids:
                        has_incoming.add(normalize_guid(fb))
                elif has_special and special_next_guid:
                    has_incoming.add(normalize_guid(special_next_guid))
            for _, target in info.get('event_enter_jumps', []):
                if target:
                    has_incoming.add(normalize_guid(target))
        branch_roots = [g for g in event_guids if g not in has_incoming]

    # 按出现顺序保留，避免空列表
    if branch_roots:
        # 按初始 X 坐标排序（从左到右）
        br_with_x = []
        for br in branch_roots:
            if br in positions:
                bx = int(positions[br].split(',')[0])
                br_with_x.append((br, bx))
        br_with_x.sort(key=lambda x: x[1])
        branch_roots = [br for br, _ in br_with_x]
    branch_roots_set = set(branch_roots)

    def find_branch_root(node, pm, br_set, visited=None):
        """沿父链追溯，找到该节点所属的分支根节点"""
        if visited is None:
            visited = set()
        if node in visited:
            return node
        visited.add(node)
        if node in br_set:
            return node
        if node in pm:
            return find_branch_root(pm[node], pm, br_set, visited)
        return node

    def belongs_to_branch(node, branch_root, pm, visited=None):
        """判断 node 是否属于 branch_root 分支（沿父链追溯）"""
        if visited is None:
            visited = set()
        if node in visited:
            return False
        visited.add(node)
        if node == branch_root:
            return True
        if node in pm:
            return belongs_to_branch(pm[node], branch_root, pm, visited)
        return False

    def shift_branch(branch_root, shift, pos, pm):
        """偏移分支根及其所有后代的 X 坐标（遍历所有节点，通过 parent_map 判断归属）"""
        for guid in list(pos.keys()):
            if belongs_to_branch(guid, branch_root, pm):
                xs, ys = pos[guid].split(',')
                pos[guid] = f"{int(xs) + shift},{ys}"

    # 按 y 坐标分组
    level_groups = {}
    for guid, pos_str in positions.items():
        x_str, y_str = pos_str.split(',')
        y = int(y_str)
        level_groups.setdefault(y, []).append(guid)

    min_gap = node_spacing  # 同层节点最小间距
    total_resolved = 0

    for y in sorted(level_groups.keys()):
        max_iter = 100  # 安全上限
        for _iter in range(max_iter):
            # 读取当前层级所有节点的实时 X 坐标
            current_level = []
            for guid in level_groups[y]:
                if guid in positions:
                    dx_str, _ = positions[guid].split(',')
                    current_level.append((guid, int(dx_str)))
            current_level.sort(key=lambda item: item[1])

            conflicts = False
            for i in range(1, len(current_level)):
                prev_guid, prev_x = current_level[i - 1]
                curr_guid, curr_x = current_level[i]
                gap = curr_x - prev_x
                if gap < min_gap and gap == 0 and branch_roots:
                    # 判断两个重叠节点是否属于同一分支
                    curr_branch_root = find_branch_root(curr_guid, parent_map, branch_roots_set)
                    prev_branch_root = find_branch_root(prev_guid, parent_map, branch_roots_set)
                    if curr_branch_root in branch_roots_set and curr_branch_root != prev_branch_root:
                        # 不同分支的节点重叠 → 仅偏移冲突分支自身，不级联右侧所有分支
                        shift_branch(curr_branch_root, min_gap, positions, parent_map)
                        total_resolved += 1
                        conflicts = True
                        break
                    # 同分支重叠：分支推挤无法解决，跳过

            if not conflicts:
                break
        else:
            print(f"  [布局] Pass3: 层级 Y={y} 达到最大迭代次数 {max_iter}，强制跳过")

    print(f"  [布局] Pass3: 分支推挤完成 (共解决 {total_resolved} 处不同分支重叠)")

    print(f"  [布局] Pass4: 整体偏移")
    # ---- Pass 4: 整体偏移，确保最小 X >= 100 ----
    min_x = float('inf')
    for pos_str in positions.values():
        x = int(pos_str.split(',')[0])
        if x < min_x:
            min_x = x
    if min_x < 100:
        shift_x = 100 - min_x
        for guid, pos_str in positions.items():
            x, y = pos_str.split(',')
            positions[guid] = f"{int(x) + shift_x},{y}"

    return positions


# ============================================================
# 入口
# ============================================================

def _find_cs_dir(base_dir, pkg_name):
    """
    查找反编译 CS 文件实际所在目录。
    dnSpy 有时会在输出目录内再创建一层同名子目录。
    返回 (overview_file_path, cs_dir) 或 (None, None)。
    """
    # 扁平结构：  base_dir/pkg_name/pkg_name.cs
    flat_dir = os.path.join(base_dir, pkg_name)
    flat_cs = os.path.join(flat_dir, f"{pkg_name}.cs")
    if os.path.exists(flat_cs):
        return flat_cs, flat_dir

    # 嵌套结构：  base_dir/pkg_name/pkg_name/pkg_name.cs
    nested_dir = os.path.join(flat_dir, pkg_name)
    nested_cs = os.path.join(nested_dir, f"{pkg_name}.cs")
    if os.path.exists(nested_cs):
        return nested_cs, nested_dir

    return None, None


def convert_single(package_name):
    """转换单个事件包"""
    overview_path, dll_dir = _find_cs_dir(DLL_OUTPUT_DIR, package_name)
    if not dll_dir:
        print(f"[错误] 找不到反编译输出: {DLL_OUTPUT_DIR}\\{package_name}")
        return False

    # 查找本地化文件（精确匹配包名，避免 Taiwu_EventPackage_SectMainStoryRanshan
    # 错误匹配到 Taiwu_EventPackage_SectMainStoryRanshanAdventure1...）
    lang_file = None
    expected_cn = f"{package_name}_Language_CN.txt"
    for fname in os.listdir(LANGUAGE_DIR):
        if fname == expected_cn:
            lang_file = os.path.join(LANGUAGE_DIR, fname)
            break

    if not lang_file:
        print(f"[警告] 找不到 CN 本地化文件，尝试其他语言...")
        for fname in os.listdir(LANGUAGE_DIR):
            if fname.startswith(package_name + '_Language_') and fname.endswith('.txt'):
                lang_file = os.path.join(LANGUAGE_DIR, fname)
                break

    # 加载外部干涉文件
    overrides = {}
    yaml_path = os.path.join(YAML_OVERRIDE_DIR, f"{package_name}.yaml")
    if os.path.exists(yaml_path):
        overrides = parse_override_yaml(yaml_path)
        print(f"  外部干涉条目: {len(overrides)}")

    # 转换
    result = convert_event_package(package_name, dll_dir, lang_file, overrides)

    if result is None:
        return False

    # 输出
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    output_path = os.path.join(OUTPUT_DIR, f"{package_name}.twee")
    with open(output_path, 'w', encoding='utf-8') as f:
        f.write(result)

    print(f"\n[完成] 导出到: {output_path}")
    return True


def convert_all():
    """批量转换所有事件包"""
    success = 0
    failed = 0
    for item in os.listdir(DLL_OUTPUT_DIR):
        item_path = os.path.join(DLL_OUTPUT_DIR, item)
        if os.path.isdir(item_path) and item != 'TaiwuTwee':
            # 检查是否有总览 CS 文件（兼容嵌套目录）
            overview, _ = _find_cs_dir(DLL_OUTPUT_DIR, item)
            if overview:
                print(f"\n处理: {item}")
                if convert_single(item):
                    success += 1
                else:
                    failed += 1

    print(f"\n{'='*60}")
    print(f"批量转换完成: 成功 {success}, 失败 {failed}")


if __name__ == '__main__':
    import argparse

    parser = argparse.ArgumentParser(description='太吾绘卷 剧情转换工具 (DLL → Twee)')
    parser.add_argument('package', nargs='?', default=None,
                        help='事件包名，如 Taiwu_EventPackage_SectMainStoryRanshanAdventure1。不指定则批量转换所有')
    parser.add_argument('--output', '-o', default=OUTPUT_DIR,
                        help=f'输出目录 (默认: {OUTPUT_DIR})')
    parser.add_argument('--dll-dir', default=DLL_OUTPUT_DIR,
                        help=f'DLL输出目录 (默认: {DLL_OUTPUT_DIR})')
    parser.add_argument('--lang-dir', default=LANGUAGE_DIR,
                        help=f'本地化文本目录 (默认: {LANGUAGE_DIR})')
    parser.add_argument('--override-dir', default=YAML_OVERRIDE_DIR,
                        help=f'外部干涉 YAML 目录 (默认: {YAML_OVERRIDE_DIR})')

    args = parser.parse_args()

    # 更新全局配置
    OUTPUT_DIR = args.output
    DLL_OUTPUT_DIR = args.dll_dir
    LANGUAGE_DIR = args.lang_dir
    YAML_OVERRIDE_DIR = args.override_dir

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    os.makedirs(YAML_OVERRIDE_DIR, exist_ok=True)

    if args.package:
        success = convert_single(args.package)
        sys.exit(0 if success else 1)
    else:
        convert_all()
