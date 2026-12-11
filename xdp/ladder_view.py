"""Render the XDPPro ladder cell records; keep unidentified metadata visible."""
from __future__ import annotations

from dataclasses import dataclass
from html import escape
from math import ceil


@dataclass(frozen=True)
class Instruction:
    row: int
    col: int
    flags: int
    code: int
    text: str


@dataclass(frozen=True)
class Wire:
    row: int
    col: int
    code: int


@dataclass(frozen=True)
class WireShape:
    horizontal: bool
    up: bool
    down: bool


# XDPPro 3.8.2_20261106. Explicit values from the seven-cell comparison,
# so future or reserved codes never acquire a guessed connection.
WIRE_SHAPES = {
    1: WireShape(False, True, False),
    2: WireShape(False, False, True),
    3: WireShape(False, True, True),
    10: WireShape(True, False, False),
    11: WireShape(True, True, False),
    12: WireShape(True, False, True),
    13: WireShape(True, True, True),
}


@dataclass(frozen=True)
class Ladder:
    title: str
    instructions: tuple[Instruction, ...]
    wires: tuple[Wire, ...]
    unparsed: tuple[str, ...]


def decode(element, title):
    def records(tag, width):
        raw = element.findtext("LadNodes/" + tag, "")
        for line in raw.splitlines():
            if not line.strip():
                continue
            label, _, data = line.partition(":")
            cells = data.rstrip(",").split(",")
            try:
                row = int(label)
                if len(cells) % width or row < 0:
                    raise ValueError
                parsed = []
                for start in range(0, len(cells), width):
                    cell = cells[start:start+width]
                    if width == 2:
                        parsed.append(Wire(row, int(cell[0]), int(cell[1])))
                    else:
                        parsed.append(Instruction(row, int(cell[0]), int(cell[1]), int(cell[2]), cell[3]))
                yield from parsed
            except ValueError:
                unparsed.append(f"{tag} {line}")
    unparsed = []
    instructions = tuple(records("CompressLadNodes", 4))
    wires = tuple(records("CompressLines", 2))
    return Ladder(title, instructions, wires, tuple(unparsed))


ROWS = 20
TEXT = "#18283d"
LINE = "#284965"
UNKNOWN = "#95510e"


def _coordinates(ladder):
    rows = sorted({c.row for c in ladder.instructions} | {w.row for w in ladder.wires})
    cols = sorted({c.col for c in ladder.instructions} | {w.col for w in ladder.wires})
    # Standard projects have twelve columns. Keep real cell spacing for sparse rows,
    # but do not allocate a huge grid on a malformed column number.
    if cols and 0 <= cols[0] and cols[-1] < 64:
        cols = list(range(cols[-1] + 1))
    else:
        cols = _separate_gaps(cols)
    return _separate_gaps(rows), cols


def _separate_gaps(positions):
    """An empty grid position prevents nonadjacent source cells from touching."""
    separated = []
    for pos in positions:
        if separated and pos > separated[-1] + 1:
            separated.append(separated[-1] + 1)
        separated.append(pos)
    return separated


def page_count(ladder):
    return max(1, ceil(len(_coordinates(ladder)[0]) / ROWS))


def page_layout(ladder, page_index=0):
    """Return width, height, and primitive tuples shared with the Tk canvas."""
    rows, cols = _coordinates(ladder)
    count = max(1, ceil(len(rows) / ROWS))
    if not 0 <= page_index < count:
        raise IndexError("梯形图页码超出范围")
    rows = rows[page_index * ROWS:(page_index + 1) * ROWS]
    cell_width, row_height, left, top = 128, 76, 62, 105
    width = max(780, left + cell_width * len(cols) + 30)
    height = top + row_height * max(len(rows), 1) + 58
    items = []

    def text(x, y, value, color=TEXT):
        items.append(("text", x, y, value, color))
    def line(x1, y1, x2, y2, color=LINE):
        items.append(("line", x1, y1, x2, y2, color))
    def vertical(x, y, up, down):
        if up:
            line(x, y-row_height*.45, x, y)
        if down:
            line(x, y, x, y+row_height*.55)

    text(width/2, 23, f"{ladder.title}    第 {page_index+1}/{count} 页")
    text(width/2, 48, "列、行沿用工程坐标。未确认的线码和节点标志以原值标注。")
    for i,col in enumerate(cols):
        text(left + (i + .5)*cell_width, top-18, f"列 {col}", "#4a6277")
    positions = {col:left+i*cell_width for i,col in enumerate(cols)}
    heights = {row:top+(i+.45)*row_height for i,row in enumerate(rows)}
    for row,y in heights.items():
        text(28, y, str(row))
        line(left, y+row_height*.55, width-25, y+row_height*.55, "#e6ebef")
    for w in ladder.wires:
        if w.row not in heights:
            continue
        x,y = positions[w.col],heights[w.row]
        if shape := WIRE_SHAPES.get(w.code):
            if shape.horizontal:
                line(x,y,x+cell_width,y)
            vertical(x, y, shape.up, shape.down)
        else:
            text(x+cell_width/2,y+18,f"线码 {w.code}",UNKNOWN)
    for cell in ladder.instructions:
        if cell.row not in heights:
            continue
        x,y = positions[cell.col],heights[cell.row]
        cx = x+cell_width/2
        words = cell.text.split()
        op = words[0].upper() if words else ""
        operand = " ".join(words[1:])
        # The opcodes for these plain contacts and coils were verified against
        # actual XDP instruction mnemonics. All others keep their instruction box.
        if op in ("LD","LDI","AND","ANI","OR","ORI"):
            line(x,y,cx-7,y)
            line(cx-7,y-9,cx-7,y+9)
            line(cx+7,y-9,cx+7,y+9)
            line(cx+7,y,x+cell_width,y)
            if op in ("LDI","ANI","ORI"):
                line(cx-11,y+12,cx+11,y-12)
            text(cx,y-19,_shorten(operand))
        elif op in ("OUT","SET","RST"):
            line(x,y,cx-22,y)
            items.append(("oval",cx-22,y-11,44,22,LINE))
            line(cx+22,y,x+cell_width,y)
            text(cx,y,{"OUT":"","SET":"S","RST":"R"}[op])
            text(cx,y-20,_shorten(operand))
        else:
            line(x,y,x+5,y)
            items.append(("rect",x+5,y-12,cell_width-10,24,LINE))
            line(x+cell_width-5,y,x+cell_width,y)
            text(cx,y,_shorten(words[0] if words else f"类型 {cell.code}"))
            if operand and operand != "( )":
                text(cx,y+23,_shorten(operand))
        # The vendor's public UnCompressLadNodes returns CLT unchanged:
        # 0 NONE, 1 UP, 2 DOWN, 3 BOTH. The junction is on the cell's left.
        if cell.flags in (1,2,3):
            vertical(x, y, cell.flags in (1,3), cell.flags in (2,3))
        elif cell.flags:
            text(cx,y+35,f"节点标志 {cell.flags}",UNKNOWN)
    if not rows:
        text(width/2, top+25, "未识别到可绘制的梯形图单元")
    if ladder.unparsed:
        text(width/2,height-20,f"{len(ladder.unparsed)} 行记录未解析，原始记录可在完整归档中查看。",UNKNOWN)
    return width,height,items


def _shorten(value):
    return value if len(value) <= 16 else value[:15] + "…"


def svg_pages(ladder):
    for page in range(page_count(ladder)):
        width,height,items = page_layout(ladder,page)
        out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
               f'viewBox="0 0 {width} {height}" font-family="Microsoft YaHei, sans-serif" font-size="12">',
               '<rect width="100%" height="100%" fill="white"/>']
        for kind,*args in items:
            if kind == "text":
                x,y,s,color = args
                out.append(f'<text x="{x}" y="{y}" dy=".35em" text-anchor="middle" fill="{color}">{escape(s)}</text>')
            elif kind == "line":
                x,y,x2,y2,color = args
                out.append(f'<line x1="{x}" y1="{y}" x2="{x2}" y2="{y2}" stroke="{color}"/>')
            else:
                x,y,w,h,color = args
                if kind == "oval":
                    out.append(f'<ellipse cx="{x+w/2}" cy="{y+h/2}" rx="{w/2}" ry="{h/2}" fill="white" stroke="{color}"/>')
                else:
                    out.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="white" stroke="{color}"/>')
        out.append('</svg>')
        yield "\n".join(out)
