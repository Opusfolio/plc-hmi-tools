"""Load UTF-8 edits; ST sources may be in separate files next to the manifest."""
import json
from pathlib import Path


def load_changes(path):
    path = Path(path)
    changes = json.loads(path.read_text(encoding="utf-8-sig"))
    return resolve_sources(changes, path.parent)


def resolve_sources(changes, base_dir):
    if not isinstance(changes, dict):
        raise ValueError("变更清单必须是 JSON 对象。")
    st = changes.get("st", [])
    if not isinstance(st, list):
        raise ValueError("st 必须是 ST 修改项列表。")
    for edit in st:
        if isinstance(edit, dict) and "source_file" in edit:
            if "source" in edit:
                raise ValueError("每个 ST 修改只能选用 source 或 source_file。")
            source_name = edit.pop("source_file")
            if not isinstance(source_name, str) or not source_name.strip():
                raise ValueError("source_file 需要有效的文件路径。")
            source_file = base_dir / source_name
            # Preserve line endings, including older projects' CRCRLF sequences.
            edit["source"] = source_file.read_bytes().decode("utf-8-sig")
    return changes
