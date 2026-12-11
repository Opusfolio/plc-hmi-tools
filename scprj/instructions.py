"""Versioned Sysctrl Studio instruction reference and read-only project lookup."""
import hashlib
import json
from pathlib import Path
import re


SOFTWARE = "Sysctrl Studio 2.5.0.2150"
REFERENCE = Path(__file__).parent / "reference" / "instructions.json"
VERSION_NOTE = f"制作依据：{SOFTWARE} 中文版，系统库集合 1.2.4.0（PR1 / PR2）"
ST_OPERATIONS = {"and": "AND", "or": "OR", "xor": "XOR", "not": "NOT", "mod": "MOD",
                 "&": "AND", "goto": "JMP", ">=": "GE", "<=": "LE", "<>": "NE", ">": "GT", "<": "LT", "=": "EQ"}
ST_ARITHMETIC = {"+": "ADD", "-": "SUB", "*": "MUL", "/": "DIV", "**": "EXPT"}
ST_KEYWORDS = set("IF ELSIF THEN ELSE END_IF CASE OF END_CASE FOR TO BY DO END_FOR WHILE END_WHILE "
                  "REPEAT UNTIL END_REPEAT RETURN EXIT CONTINUE GOTO AND OR XOR NOT MOD VAR END_VAR AT".lower().split())
DATE_PART = r"\d{4}-\d{1,2}-\d{1,2}"
CLOCK_PART = r"\d{1,2}:\d{1,2}:\d{1,2}(?:\.\d+)?"
DURATION_PART = r"\d[\d_]*(?:\.\d+)?(?:ms|us|ns|d|h|m|s)"
ST_LITERAL = re.compile(
    rf"(?:L?DATE_AND_TIME|L?DT)\#{DATE_PART}-{CLOCK_PART}|"
    rf"(?:L?DATE|D)\#{DATE_PART}|(?:L?TIME_OF_DAY|L?TOD)\#{CLOCK_PART}|"
    rf"(?:L?TIME|LT|T)\#[+-]?(?:{DURATION_PART}_?)+|"
    r"(?:%[IQM][XBWDL]?\d+(?:\.\d+)*)|"
    r"(?:(?:[US]?INT|[US]?DINT|[US]?LINT|USINT|SINT|BOOL|BYTE|[DL]?WORD|L?REAL)\#[+-]?)?"
    r"(?:16\#[\da-f_]+|8\#[0-7_]+|2\#[01_]+|"
    r"(?:\d[\d_]*(?:\.(?!\.)[\d_]*)?|\.\d[\d_]*)(?:e[+-]?\d[\d_]*)?)",
    re.IGNORECASE)


def is_operand(word):
    if word.isidentifier():
        return word.casefold() not in ST_KEYWORDS
    return word[:1] in ("'", '"') or ST_LITERAL.fullmatch(word) is not None


def binary_operator(tokens, index):
    if not index:
        return False
    left = tokens[index-1][0]
    if left not in (")", "]", "^") and not is_operand(left):
        return False
    right = index + 1
    while right < len(tokens) and tokens[right][0].casefold() in ("+", "-", "not"):
        right += 1
    return right < len(tokens) and (tokens[right][0] == "(" or is_operand(tokens[right][0]))


def reference():
    return json.loads(REFERENCE.read_text(encoding="utf-8"))


def instruction(name):
    catalog = reference()
    key = name.strip().casefold()
    rows = [row for row in catalog["instructions"]
            if key in {n.casefold() for n in (row["name"], *row.get("aliases", []))}]
    if len(rows) != 1:
        raise ValueError(f"指令索引中精确命中 {len(rows)} 项，请用 --instructions 查看已收录的名称。")
    item = dict(rows[0])
    item["sources"] = [catalog["sources"][s] for s in item.pop("source_ids")]
    item["software"] = SOFTWARE
    item["producer"] = VERSION_NOTE
    item["verification"] = dict(catalog["capabilities"][item["kind"]])
    item["verification"]["manufacturer_support"] = item["models"]
    observations = json.loads(REFERENCE.with_name("observations.json").read_text(encoding="utf-8"))
    item["verification"]["real_projects"] = observations["observations"].get(item["name"],
        {"status":f"本轮 {observations['files']} 份工程未检出可归到此名称的调用或操作。"})
    if item["kind"]=="FB":
        pins = json.loads(REFERENCE.with_name("pin_writes.json").read_text(encoding="utf-8"))
        item["verification"]["pin_write_samples"] = pins["results"].get(item["name"], {"file_readback":"未用实样写回本类型引脚"})
    return item


# Preserve all character positions, including line breaks in multiline strings
# and nested IEC comments, so locations identify the original source precisely.
def st_tokens(source):
    i = 0
    depth = 0
    line = 1
    column = 1
    while i < len(source):
        start = i
        if depth or source.startswith("(*", i):
            if source.startswith("(*", i):
                depth += 1
                i += 2
            elif source.startswith("*)", i):
                depth -= 1
                i += 2
            else:
                i += 1
        elif source.startswith("//", i):
            i = source.find("\n", i)
            if i < 0:
                i = len(source)
        elif source.startswith("/*", i):
            close = source.find("*/", i + 2)
            i = len(source) if close < 0 else close + 2
        elif source[i] == "{":
            close = source.find("}", i + 1)
            i = len(source) if close < 0 else close + 1
        elif source[i] in ("'", '"'):
            quote = source[i]
            i += 1
            while i < len(source):
                if source[i] == "$" or source.startswith(quote * 2, i):
                    i = min(len(source), i + 2)
                elif source[i] == quote:
                    i += 1
                    break
                else:
                    i += 1
            yield source[start:i], line, column
        elif source[i:i+2] in (":=", "=>", "<>", "<=", ">=", "**", ".."):
            i += 2
            yield source[start:i], line, column
        elif literal := ST_LITERAL.match(source, i):
            i = literal.end()
            yield literal.group(), line, column
        elif source[i].isalnum() or source[i] == "_":
            i += 1
            while i < len(source) and (source[i].isalnum() or source[i] == "_"):
                i += 1
            yield source[start:i], line, column
        else:
            i += 1
            if not source[start].isspace():
                yield source[start], line, column
        segment = source[start:i]
        if "\n" in segment:
            line += segment.count("\n")
            column = len(segment.rsplit("\n", 1)[1]) + 1
        else:
            column += len(segment)


def instruction_sites(project):
    """Yield the exact lookup keys for each decoded call, contact or coil."""
    globals_ = [v for table in project.configuration.get("global_tables", []) for v in table["variables"]]
    for block in project.programs:
        base = {"block": block["name"], "language": block["language"], "block_offset": block["offset"]}
        if "source" in block:
            original = block["source"]
            source = re.sub(r"\r\r\n|\r\n|\r", "\n", original)
            lines = source.split("\n")
            declared = {}
            for v in [*globals_, *block.get("variables", [])]:
                declared[v["name"].casefold()] = v.get("type", "").casefold()
            tokens = list(st_tokens(source))
            digest = hashlib.sha256(original.encode("utf-8")).hexdigest()
            for j, (word, line, col) in enumerate(tokens):
                key = word.casefold()
                if j and tokens[j-1][0] == ".":
                    continue
                op = ST_OPERATIONS.get(key)
                if key in ST_ARITHMETIC and binary_operator(tokens, j):
                    op = ST_ARITHMETIC[key]
                if op:
                    yield {op.casefold()}, dict(base, line=line, column=col, operator=word, name=op,
                                                 source_line=lines[line-1], block_sha256=digest)
                    continue
                if j+1 == len(tokens) or tokens[j+1][0] != "(" or not word.isidentifier() or key in {"if", "while"}:
                    continue
                kind = declared.get(key)
                yield {key, kind} - {None, ""}, dict(base, line=line, column=col, call=word, declared_type=kind,
                                                     source_line=lines[line-1], block_sha256=digest)
        if "networks" in block:
            base["block_sha256"] = project.lad_sha256(block)
        for net in block.get("networks", []):
            for node in (net.get("layout") or {}).get("nodes", []):
                call = node.get("name", "").casefold()
                inst = node.get("instance", "").casefold()
                if node["type"] == "call":
                    keys = {call, inst} - {""}
                elif node["type"] in ("contact", "coil"):
                    keys = {node["type"]}
                else:
                    continue
                yield keys, dict(base, network=net["number"], node=node, network_offset=net["offset"])


def find_instruction(project, name):
    key = name.strip().casefold()
    if not key:
        raise ValueError("请输入完整的指令、调用名或实例名。")
    matches = [site for keys, site in instruction_sites(project) if key in keys]
    return dict(software=SOFTWARE, source_sha256=project.container["file_sha256"], query=name,
                match_count=len(matches), matches=matches, warnings=project.configuration.get("warnings", []),
                scope="LAD 调用或实例精确匹配，contact / coil 按节点类别查。ST 匹配直接调用、已识别的标量实例、二元算术、逻辑及比较操作和 GOTO。运算符按语法定位，具体操作数类型及数组或成员实例请查看块正文。")
