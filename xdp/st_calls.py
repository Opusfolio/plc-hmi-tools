"""Locate XDPPro ST calls against saved POU and global declaration rows."""

from bisect import bisect_right
from collections import defaultdict
import re
from typing import NamedTuple


_WORD = re.compile(r"\b[^\W\d]\w*")
_TOKEN = re.compile(
    r"(?P<comment>//[^\r\n]*|\(\*)|"
    r"""(?P<string>'(?:\$[\s\S]|''|[^'])*(?:'|\Z)|"(?:\$[\s\S]|""|[^"])*(?:"|\Z))|"""
    r"(?P<identifier>[^\W\d]\w*)|(?P<number>\d[\d_]*)|"
    r"(?P<operator>:=|=>|<>|<=|>=|\*\*|\S)"
)
_COMMENT_EDGE = re.compile(r"\(\*|\*\)")
_KEYWORDS = frozenset("""
IF THEN ELSIF ELSE END_IF CASE OF END_CASE FOR TO BY DO END_FOR WHILE END_WHILE
REPEAT UNTIL END_REPEAT RETURN EXIT CONTINUE AND OR XOR NOT MOD AND_THEN OR_ELSE
VAR VAR_INPUT VAR_OUTPUT VAR_TEMP VAR_GLOBAL VAR_IN_OUT END_VAR STRUCT END_STRUCT
FUNCTION FUNCTION_BLOCK PROGRAM END_FUNCTION END_FUNCTION_BLOCK END_PROGRAM
""".split())
_KINDS = dict(comment="注释", string="字符串", identifier="标识符候选",
              operator="操作符候选", call="调用", declaration="变量声明")


class Token(NamedTuple):
    start: int
    end: int
    kind: str
    value: str


def lex(source):
    pos = 0
    while match := _TOKEN.search(source, pos):
        pos = match.end()
        if match[0] == "(*":
            depth = 1
            pos = len(source)
            for edge in _COMMENT_EDGE.finditer(source, match.end()):
                depth += 1 if edge[0] == "(*" else -1
                if not depth:
                    pos = edge.end()
                    break
        yield Token(match.start(), pos, match.lastgroup, source[match.start():pos])


def code_tokens(source):
    """Preserve the token stream used to compute historical ST coverage."""
    for token in lex(source):
        if token.kind == "identifier" or token.value in {
            ":=", "<>", "<=", ">=", "**", "+", "-", "*", "/", "=", "<", ">", "&", "^", "("
        }:
            yield token.start, "()" if token.value == "(" else token.value
        elif token.value == "=>":
            yield token.start, "="
            yield token.start + 1, ">"


def _pairs(tokens):
    """Match nested delimiters without crossing an incomplete statement."""
    pairs = {}
    starts = []
    for i, token in enumerate(tokens):
        if token.value in ("(", "["):
            starts.append(i)
        elif token.value in (")", "]"):
            if not starts:
                continue
            start = starts.pop()
            if tokens[start].value + token.value not in ("()", "[]"):
                starts.clear()
            else:
                pairs[start] = i
                pairs[i] = start
        elif token.value == ";":
            starts.clear()
    return pairs


def _arguments(source, tokens, pairs, opening):
    # Only top-level commas delimit slots. XDP allows empty output bindings.
    closing = pairs[opening]
    if opening + 1 == closing:
        return []
    start = i = opening + 1
    args = []
    while i <= closing:
        value = tokens[i].value
        if value in ("[", "("):
            i = pairs[i] + 1
            continue
        if value in (",", ")"):
            name = binding = None
            if (start + 1 < i and tokens[start].kind == "identifier"
                    and tokens[start+1].value in (":=", "=>")):
                name = tokens[start].value
                binding = tokens[start+1].value
                start += 2
            actual = source[tokens[start].start:tokens[i-1].end] if start < i else ""
            args.append(dict(position=len(args)+1, name=name, binding=binding, value=actual))
            start = i + 1
        i += 1
    return args


def _call(source, tokens, pairs, i):
    if tokens[i].value.upper() in _KEYWORDS:
        return None
    opening = i + 1
    while opening in pairs and tokens[opening].value == "[":
        opening = pairs[opening] + 1
    if opening not in pairs or tokens[opening].value != "(":
        return None
    # Preserve a qualified designator, but never infer its type from a bare name.
    start = i
    while start >= 2 and tokens[start-1].value == ".":
        index = start - 2
        while index in pairs and tokens[index].value == "]":
            index = pairs[index] - 1
        if index < 0 or tokens[index].kind != "identifier":
            break
        start = index
    target = source[tokens[start].start:tokens[opening-1].end]
    return target, opening, start == i


def _type_name(declaration):
    return declaration["type"].partition("[")[0].strip()


def st_matches(catalog, selected, matches, calls_only, instance):
    """Index all requested identifiers in one pass over each editable ST body."""
    declarations = defaultdict(list)
    visible = {n.block for n in catalog.nodes if n.block}
    blocks = {b.key: b for b in catalog.project.blocks if b.key in visible}
    terms = {"(" if key == "()" else key for key in matches}
    for row in catalog.variable_declarations():
        name = row["name"].upper()
        declaration_type = _type_name(row).upper()
        declarations[row["plc"], row["block"], name].append(row)
        if declaration_type in matches:
            terms.add(name)
        if calls_only or (selected and row["block"] != selected):
            continue
        for key in {name, declaration_type} & matches.keys():
            block = blocks.get(row["block"])
            matches[key].append(dict(language="ST", kind=_KINDS["declaration"],
                                     source_kind="declaration", declaration=row, block=row["block"],
                                     block_sha256=block.source_sha256 if block else None))

    for block in blocks.values():
        if selected and selected != block.key:
            continue
        source = block.source
        # A type may only occur in the declaration of an aliased/array instance.
        upper = source.upper()
        if not any(term in upper for term in terms):
            continue
        starts = [0, *(m.end() for m in re.finditer(r"\r\n?|\n", source))]
        lines = re.split(r"\r\n?|\n", source)
        block_hash = block.source_sha256

        def add(key, kind, pos, **detail):
            line = bisect_right(starts, pos)
            matches[key].append(dict(language="ST", kind=_KINDS[kind], source_kind=kind,
                                     block=block.key, block_sha256=block_hash, line=line,
                                     column=pos-starts[line-1]+1, text=lines[line-1], **detail))

        tokens = []
        for token in lex(source):
            if not calls_only and token.kind in ("comment", "string"):
                for word in _WORD.finditer(token.value):
                    key = word[0].upper()
                    if key in matches:
                        add(key, token.kind, token.start + word.start())
            if token.kind != "comment":
                tokens.append(token)
        pairs = _pairs(tokens)
        for i, token in enumerate(tokens):
            key = "()" if token.value == "(" else token.value.upper()
            call = _call(source, tokens, pairs, i) if token.kind == "identifier" else None
            if call:
                target, opening, simple = call
                rows = declarations.get((block.plc, block.key, key)) or declarations.get((block.plc, None, key))
                declaration = rows[0] if simple and rows and len(rows) == 1 else None
                type_name = _type_name(declaration) if declaration else None
                if instance and (not declaration or instance.upper() not in (key, target.upper())):
                    continue
                lookup = {key}
                if type_name:
                    lookup.add(type_name.upper())
                for term in lookup & matches.keys():
                    add(term, "call", token.start, callee=target, instance=target if declaration else None,
                        instance_type=type_name, declaration=declaration,
                        arguments=_arguments(source, tokens, pairs, opening),
                        raw=source[token.start:tokens[pairs[opening]].end])
            elif not calls_only and token.kind in ("identifier", "operator"):
                if key in matches:
                    add(key, token.kind, token.start)
                # Existing operator searches count the two symbols in an output binding.
                if key == "=>":
                    for offset, symbol in enumerate(key):
                        if symbol in matches:
                            add(symbol, "operator", token.start + offset)

    # Declarations have XML row paths, source hits are ordered by block and position.
    order = {key: i for i, key in enumerate(blocks)}
    for items in matches.values():
        items.sort(key=lambda m: (order.get(m["block"], -1), m.get("line", 0), m.get("column", 0)))
