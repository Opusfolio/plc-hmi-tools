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


def _collect_references(controls, candidates):
    """Index direct switch actions and stored string-table links, including nested objects."""
    by_page = defaultdict(list)
    by_text = defaultdict(list)
    for control in controls:
        identity = {k: control[k] for k in ('page', 'object_id', 'name')}
        for action in control['actions']:
            if 'numbered_target_page' in action:
                by_page[action['numbered_target_page']].append(
                    dict(identity, event=action['event'], index=action['index']))
        for caption in control['captions']:
            if 'library_ref' in caption:
                by_text[tuple(caption['library_ref'])].append(dict(identity, path=caption['path']))
    for candidate in candidates:
        candidate['page_references'] = [
            dict(target_page=target, references=by_page[target])
            for target in sorted({a['numbered_target_page'] for a in candidate['actions']
                                  if 'numbered_target_page' in a})]
        candidate['text_references'] = [
            dict(library_ref=key, references=by_text[key])
            for key in sorted({tuple(c['library_ref']) for c in candidate['captions'] if 'library_ref' in c})]


def find_controls(project, term, page, at, switch_to, event, offset, limit, *, object_id=None, references=False):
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
    sha, controls, fields = read_controls(project, None if references else page)
    by_object = defaultdict(list)
    for field in fields:
        by_object[field['page'], field['object_id']].append(field)

    matches = []
    for control in controls:
        if page is not None and control['page'] != page:
            continue
        if object_id is not None and control['object_id'] != object_id:
            continue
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
    if references:
        _collect_references(controls, candidates)
    return dict(vendor_software=vendor_version(), source_sha256=sha, match_count=len(matches),
                offset=offset, candidates=candidates)
