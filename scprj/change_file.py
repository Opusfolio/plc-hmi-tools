"""Load UTF-8 edits; ST sources may be in separate files next to the manifest."""
import json
from pathlib import Path


def load_changes(path, *, require_hashes=False):
    path = Path(path)
    changes = json.loads(path.read_text(encoding="utf-8-sig"))
    return resolve_sources(changes, path.parent, require_hashes=require_hashes)


def resolve_sources(changes, base_dir, *, require_hashes=False):
    if not isinstance(changes, dict):
        raise ValueError("变更清单必须是 JSON 对象。")
    st = changes.get("st", [])
    if not isinstance(st, list):
        raise ValueError("st 必须是 ST 修改项列表。")
    # The CLI requires explicit snapshot identifiers, including on legacy plans.
    # writer verifies their values against the source it will actually edit.
    if require_hashes:
        if "source_sha256" not in changes:
            raise ValueError("--apply 需要顶层 source_sha256。请用 --blocks 核对原工程并更新旧清单。")
        for index, edit in enumerate(st):
            if not isinstance(edit, dict) or "expected_block_sha256" not in edit:
                raise ValueError(f"--apply 需要 st[{index}].expected_block_sha256。请核对 --blocks 中目标块的 block_sha256。")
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
