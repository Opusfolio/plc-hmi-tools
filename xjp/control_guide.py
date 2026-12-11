"""Versioned TouchWin Pro control reference and native field lookup."""
from collections import defaultdict
from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name('控件用法.json').read_text(encoding='utf-8'))


def vendor_version():
    return catalog()['制作依据']


def reference(term):
    guide = catalog()
    if not term:
        return {k: guide[k] for k in ('制作依据', '目录来源', '说明', '实样口径', '现场验证', '厂家组件补测')} | {
            '总数': len(guide['控件']),
            '控件': [{k: row[k] for k in ('名称', '保存类型', '创建入口')} for row in guide['控件']]}
    for row in guide['控件']:
        names = [row['名称'], row['保存类型'], *row['关联旧类型'],
                 *row.get('旧名称绑定', {}), *row.get('别名', [])]
        if term.casefold() in {n.casefold() for n in names}:
            legacy = row.get('旧名称绑定', {}).get(term)
            if legacy is None:
                legacy = next((t for t in row['关联旧类型'] if t.casefold() == term.casefold()), None)
            if legacy:
                return dict(row, 匹配保存类型=legacy, 实样查询=guide['旧类型实样'][legacy],
                            版本说明='当前名称和示例对应此发行版工具箱。旧保存类型的可用操作按本次工程字段清单核对。')
            return row
    raise ValueError(f'目录没有名为 {term} 的工具箱控件，用 --guide 列出全部名称。')


def find_controls(project, term, page, at, switch_to, event, offset, limit):
    from xjp_writer import read_controls

    types = None
    if term:
        item = reference(term)
        types = {item['保存类型'], *item['关联旧类型']}
        exact = {typ for typ in types if typ.casefold() == term.casefold()}
        if exact:
            types = exact
        elif term in item.get('旧名称绑定', {}):
            types = {item['旧名称绑定'][term]}
    sha, controls, fields = read_controls(project, page)
    by_object = defaultdict(list)
    for field in fields:
        by_object[field['page'], field['object_id']].append(field)

    matches = []
    for control in controls:
        if types is not None and control['type'] not in types:
            continue
        if at is not None and not any(x <= at[0] < x + w and y <= at[1] < y + h
                                      for x, y, w, h in control['bounds']):
            continue
        if switch_to is not None or event:
            if not any((switch_to is None or a.get('numbered_target_page') == switch_to)
                       and (not event or a['event'] == event) for a in control['actions']):
                continue
        matches.append(control)
    candidates = [dict(c, fields=by_object[c['page'], c['object_id']]) for c in matches[offset:offset+limit]]
    return dict(vendor_software=vendor_version(), source_sha256=sha, match_count=len(matches),
                offset=offset, candidates=candidates)
