#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
白名单标签配置：不做转义，直接替换
格式: (pattern_regex, replacement)
"""

WHITELIST_TAGS = [
    # <Character key=RoleTaiwu str=Name /> → 太吾茄
    (r'<Character\s+key=RoleTaiwu\s+str=Name\s*/>', '太吾茄'),
]
