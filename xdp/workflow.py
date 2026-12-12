"""Shared GUI / CLI operations for Xinje offline engineering projects."""

from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile


def apply_manifest(project, manifest_path, output, *, require_hashes=False):
    """The CLI requires pinned snapshots. Older GUI manifests remain readable."""
    path = Path(manifest_path)
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    return apply_changes(project, data, path.parent, output, require_hashes=require_hashes)


def apply_changes(project, data, base_dir, output, *, require_hashes=False):
    allowed = {"st", "config", "globals", "lad", "imports", "locals", "native", "source_sha256"}
    if not isinstance(data, dict) or set(data) - allowed:
        raise ValueError("清单字段为 st、config、globals、lad、imports、locals、native 和 source_sha256。")
    if require_hashes and "source_sha256" not in data:
        raise ValueError("--apply 清单须包含 source_sha256，请用当前工程的 --blocks 核对。")
    if "source_sha256" in data:
        expected = data["source_sha256"]
        if not isinstance(expected, str) or expected.lower() != project.sha256:
            raise ValueError("输入工程与清单的 source_sha256 不符，请确认工程版本。")
    for key in allowed - {"source_sha256"}:
        if not isinstance(data.get(key, []), list):
            raise ValueError(f"{key} 应为数组。")
    if not any(data.get(key) for key in allowed - {"source_sha256"}):
        raise ValueError("清单至少需要一项修改。")
    sources = {}
    for number, item in enumerate(data.get("st", []), start=1):
        if not isinstance(item, dict) or (set(item) - {"expected_block_sha256"}) not in (
            {"block", "source_file"}, {"block", "source"}
        ) or not all(isinstance(value, str) for value in item.values()):
            raise ValueError(f"第 {number} 项 ST 修改应包含块名 block 和 source_file 或 source。")
        block = project.get_block(item["block"])
        key = block.key
        if require_hashes and "expected_block_sha256" not in item:
            raise ValueError(f"第 {number} 项 ST 修改 {key} 缺少 expected_block_sha256，请核对 --blocks 中的 block_sha256。")
        if "expected_block_sha256" in item and item["expected_block_sha256"].lower() != block.source_sha256:
            raise ValueError(f"程序块 {key} 原正文摘要不匹配，请重新读取。")
        if key in sources:
            raise ValueError(f"清单重复指定程序块 {key}。")
        if "source_file" in item:
            sources[key] = (base_dir / item["source_file"]).read_text(encoding="utf-8-sig")
        else:
            sources[key] = item["source"]
    imports=[]
    for item in data.get('imports',[]):
        if not isinstance(item,dict) or set(item)-{'source_file','plc'} or not isinstance(item.get('source_file'),str):
            raise ValueError('imports 项需 source_file 和可选 plc。')
        imports.append(dict(source=(base_dir/item['source_file']).read_text(encoding='utf-8-sig'),
                            **({'plc':item['plc']} if 'plc' in item else {})))
    native=[]
    for item in data.get('native',[]):
        if not isinstance(item,dict) or set(item)-{'kind','name','plc','source_file','declaration_file'}:
            raise ValueError('原生替换清单字段无效。')
        resolved={k:v for k,v in item.items() if k not in ('source_file','declaration_file')}
        for field,target in [('source_file','xml'),('declaration_file','declaration')]:
            if field in item:
                resolved[target]=(base_dir/item[field]).read_text(encoding='utf-8-sig')
        native.append(resolved)
    return project.write_copy(output, sources, data.get("config", []),
                              globals=data.get("globals", []), lad=data.get("lad", []), imports=imports,
                              locals=data.get('locals',[]),native=native)


def field_rows(project, member):
    return [{"member": member, "path": field.path, "old": field.value, "value": field.value}
            for field in project.config_fields(member)]


def export_bundle(project, path):
    from catalog import Catalog
    from ladder_view import svg_pages

    path = Path(path).absolute()
    if path.suffix.lower() != ".zip" or path.exists():
        raise ValueError("解析包应保存为新的 .zip 文件。")
    catalog = Catalog(project)
    snapshot = project._snapshot
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stage:
        staged = Path(stage.name)
    def write_json(archive, name, obj):
        archive.writestr(name, json.dumps(obj, indent=2, ensure_ascii=False).encode("utf-8"))
    try:
        with ZipFile(staged, "w", compression=ZIP_DEFLATED) as archive, ZipFile(BytesIO(snapshot)) as source:
            archive.writestr("工程概览.txt", catalog.summary())
            write_json(archive, "工程对象索引.json", catalog.index())
            config = []
            for member in source.namelist():
                if member.lower().endswith((".xml", ".xmd")):
                    config.extend(field_rows(project, member))
            write_json(archive, "可编辑配置字段.json", config)
            for number, block in enumerate(project.blocks, 1):
                name = re.sub(r'[^\w.-]', "_", block.name)[:90]
                archive.writestr(f"ST/{number:03d}_{name}.st", block.source)
            for num, node in enumerate(catalog.nodes, 1):
                if node.parent == "programs":
                    ladder = catalog.ladder(node.id)
                    if ladder is not None:
                        for page, svg in enumerate(svg_pages(ladder), 1):
                            archive.writestr(f"梯形图/{num:04d}/第{page:03d}页.svg", svg)
                if node.id.startswith("file:") and node.member:
                    # One readable summary per archive member, independent of object names.
                    filename = re.sub(r'[^\w.-]', "_", node.member)[:100]
                    archive.writestr(f"成员预览/{num:05d}_{filename}.txt", catalog.detail(node.id))
            archive.writestr("原始归档/" + project.path.name, snapshot)
        with ZipFile(staged) as saved:
            if saved.testzip() is not None:
                raise ValueError("解析包 CRC 校验失败。")
        if os.name == "nt":
            staged.rename(path)
        else:
            os.link(staged, path)
        return path
    finally:
        staged.unlink(missing_ok=True)
