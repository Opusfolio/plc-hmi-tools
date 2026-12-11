"""Build the XDPPro 3.8.2_20261106 lookup from the installed Chinese references.

Offline maintenance only. PDF page numbers are one-based file page numbers.
The runtime lookup needs no PDF library or installed vendor editor.
"""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from xml.etree import ElementTree as ET

from usage import NOTES, ST_OPERATORS, make_example, models_and_trigger
from manual_pins import LIBRARY_TREE, add_pins

VERSION = "XDPPro 3.8.2_20261106"
EDITION = {"1": "PD03 20261026 1.6", "2": "PD05 20261030 1.7",
           "3": "PD02 20260114 1.2", "4": "PD11 20250717 1.4.1",
           "5": "PD07 20260114 1.5", "6": "PD01 20260114 1.5",
           "7": "PD12 20230828 1.1", "ZG": "ZC01 20250221 1.0"}
MANUAL = {"1":"XD/XL/XG 系列可编程控制器用户手册［软件篇］",
          "2":"XD/XL 系列可编程控制器用户手册［基本指令篇］",
          "3":"XD/XL 系列可编程控制器用户手册［定位控制篇］",
          "4":"XDH/XLH/XG2 系列可编程控制器用户手册［高级运动控制篇］",
          "5":"以太网通讯用户手册", "6":"XD/XL 系列可编程控制器用户手册［硬件篇］",
          "7":"工艺库用户手册", "ZG":"ZG系列整体式控制器用户手册"}
WORD = r"[A-Za-z_][A-Za-z0-9_$]*(?:<>|<=|>=|[<>=□])?"
ADDRESS = r"(?:[A-Z]{1,5}-?(?:\d+(?:\.\d+)?|(?<=H)[\dA-F]+)|[-+]?\d+(?:\.\d+)?)"
FLAGS = re.I | re.ASCII
# Transcribed mnemonic columns in ZC01 1.0, PDF pp. 30–33. An asterisk
# represents the handbook's ※1. A 32-bit form is linked only if the supplied
# editor also names it. Table 3.2.4 expressly limits interpolation to ZGM.
ZG_TABLE = {
    30: """LD LDI OUT AND ANI OR ORI LDP LDF ANDP ANDF ORP ORF LDD LDDI ANDD ANDDI ORD
           ORDI OUTD ORB ANB MCS MCR ALT PLS PLF SET RST END GROUP GROUPE TMR""",
    31: """CJ CALL SRET STL STLE SET ST FOR NEXT FEND
           LD=* LD>* LD<* LD<>* LD>=* LD<=* AND=* AND>* AND<* AND<>* AND>=* AND<=*
           OR=* OR>* OR<* OR<>* OR>=* OR<=*
           CMP* ZCP* MOV* BMOV PMOV FMOV* EMOV FWRT* MSET ZRST SWAP XCH*
           ADD* SUB* MUL* DIV* INC* DEC* MEAN* WAND* WOR* WXOR* CML* NEG*
           SHL* SHR* LSL* LSR* ROL* ROR* SFTL* SFTR* WSFL WSFR
           WTD FLT* INT* ENCO ASCI HEX DECO BIN""",
    32: """ENCOL BCD ECMP EZCP EADD ESUB EMUL EDIV ESQR SIN COS TAN ASIN ACOS ATAN
           TRD TWR MOV TO TADD TSUB HTOS STOH TCMP DACMP
           PLSR PLSF DRVI DRVA STOP GOON ZRN CNT CNT_AB RST DMOV
           COLR INPR COLW MCLW SEND CFGCR REGR INRR REGW MRGW RCV CFGCW STR""",
    33: """DMOV EI DI IRET SBSTOP SBGOON WAIT FROM TO PWM* FRQM PID NAME_C""",
}
EXTRA = {
    "2": [(21, "1-4-2 表达式执行顺序", ["()","^","-","*","/","ADR","SIZEOF","NOT","**","MOD"]),
          (22, "1-4-2 表达式执行顺序（续）", ["+","-","<",">","<=",">=","=","<>","&","AND","XOR","OR"]),
          (59,"2 计数器 32 位复位示例",["DRST"]),
          (83,"3-7 串联结果脉冲和取反的指令表形式",["ANDMEP","ANDMEF","ANDINV"]),
          (95,"3-14-2-1 增计数器实例复位",["CNT_RST_FC","DCNT_RST_FC"]),
          (96,"3-14-2-2 减计数器实例复位",["CNT_D_RST_FC","DCNT_D_RST_FC"]),
          (98,"3-15-2-1 定时器实例复位",["TMR_RST_FC"]),
          (99,"3-15-2-2 保持定时器实例复位",["TMR_A_RST_FC"]),
          (209, "4-8-18 数据类型转换", ["<>_TO_<>"]),
          (362, "7-1 PID 控制指令", ["PID"]), (376, "7-2-2 温控功能块", ["BPC_TEMP_PID"]),
          (432, "9-1 BLOCK 的结构", ["SBLOCK","SBLOCKE"]),
          (439, "9-3-3 等待标志位或定时到、投递信号量", ["WAIT","POST"]),
          (440, "9-3-4 读写模块", ["FROM","TO"]),
          (470, "10-5-3 读 SD 卡", ["READSD"]), (471, "10-5-3 写 SD 卡", ["WRITESD"]),
          (210, "4-8-19 TO_<数据类型>", ["TO_<>"]),
          (489, "11-2-1 取余", ["MOD"]), (490, "11-2-2 指数", ["**"]),
          (491, "11-2-3 数据类型大小", ["SIZEOF"]), (492, "11-2-4 位逻辑", ["AND","OR","XOR","NOT"]),
          (494,"11-3-1 赋值",[":="]), (495,"11-3-3 返回",["RETURN"]),
          (504,"11-3 跳转",["JMP"]), (523,"11-5-1 取地址",["ADR"])],
    "4": [(64,"4-5-2 查看 POU 引脚定义（单轴库目录与 MoveR 声明）",LIBRARY_TREE),
          (65,"4-5-4-1 梯形图中调用 POU",["BMC_A_POWER","BMC_A_MOVER","BMC_A_RESET"]),
          (69,"4-5-5 梯形图中 POU 使用案例",["BMC_A_PLSR"])],
    "7": [(7,"2 追剪 POU 使用说明",["FS_FlyingShear"]),
          (22,"3 飞剪 POU 使用说明",["RC_RotatingCutter"])],
    "6": [(135,"指令一览表：极坐标快速定位",["DRVR"])],
}


def norm(text):
    return unicodedata.normalize("NFKC", text).replace("\r", "").strip()


def documents(root, zg, cache):
    from pypdf import PdfReader
    import pypdfium2 as pdfium
    for number, path in [(str(i), next((root/"zh-CHS/Help").glob(f"{i}. *.pdf")))
                         for i in range(1, 8)] + [("ZG", zg)]:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        cachefile = cache / (digest+".json") if cache else None
        if cachefile and cachefile.exists():
            book = json.loads(cachefile.read_text("utf-8"))
        else:
            reader = PdfReader(path)
            def items(nodes):
                for item in nodes:
                    if isinstance(item, list):
                        yield from items(item)
                    else:
                        yield [reader.get_destination_page_number(item)+1, item.title]
            pages = []
            with pdfium.PdfDocument(path) as doc:
                for page in doc:
                    textpage = page.get_textpage()
                    pages.append(norm(textpage.get_text_bounded()))
                    textpage.close()
                    page.close()
            book = dict(outline=list(items(reader.outline)), pages=pages)
            if cachefile:
                cachefile.parent.mkdir(parents=True, exist_ok=True)
                cachefile.write_text(json.dumps(book, ensure_ascii=False), "utf-8")
        yield number, dict(title=MANUAL[number], edition=EDITION[number],
                           filename=path.name, sha256=digest), book


def children(elem, path):
    return [n.text for n in elem.findall(path) if n.text]


def vendor_data(root):
    serial = root/"Serial"
    db = defaultdict(dict)
    desc = {n.get("name"):n.text for n in ET.parse(root/"localizations/InstDescription/zh.xml").getroot()}
    source = ET.parse(serial/"InstFind.xml").getroot()
    for item in source:
        name = item[0][0].text
        info = item[1][0]
        entry = db[name.upper()]
        entry.update(group=info.findtext("OperGroup"), function=info.findtext("OperateDesc") or desc.get(name),
                     editor_operands=[{a.tag:a.text for a in arg} for arg in info.findall("Operand/OperandEx")],
                     editor_codes=(info.findtext("OperatorCode") or "").split(","))
    for fname in ("InstInfo.xml","SoftInstInfo.xml"):
        for item in ET.parse(serial/fname).getroot().findall("InstInfoList/InstInfoStruct"):
            name = item.findtext("UserOperatorStr")
            if not name or item.findtext("IsHide") == "true":
                continue
            entry = db[name.upper()]
            args = []
            for arg in item.findall("Operand/Operand_InfoStruct"):
                args.append(dict(forms=children(arg, "Object/OperandType/*"),
                                 bit=children(arg, "Object/BitObjType/*"),
                                 word=children(arg, "Object/WordObjType/*"),
                                 constant_flag=arg.findtext("ConstantType")))
            variant = dict(code=item.findtext("OperatorCode"), trigger=item.findtext("TriggerType"),
                           permit=item.findtext("InstPermit"), operands=args)
            entry.setdefault("lad_signatures", [])
            if variant not in entry["lad_signatures"]:
                entry["lad_signatures"].append(variant)
            if not entry.get("function"):
                entry["function"] = desc.get(name) or desc.get(variant["code"])
    for item in ET.parse(serial/"pouinstinfo.xml").getroot().findall("InstInfo/ClassicalInst"):
        name = item.findtext("UserInstName")
        if name:
            db[name.upper()]["pou_signatures"] = [
                dict(returns=f.findtext("RvalType"), params=[
                    dict(name=p.findtext("ParamName"), type=p.findtext("ParamType"), io=p.findtext("VarClassify"))
                    for p in f.findall("ParamInfoLst/CInstParamSigInfo")])
                for f in item.findall("FuncLst/CInstFuncSigInfo")]
    for item in ET.parse(serial/"syspou/zh-CHS/syspou.xml").getroot().findall("POUList/POUInfo"):
        name = item.findtext("Name").upper()
        db[name]["function"] = item.findtext("ExtendInfo/Comment")
        db[name]["pins"] = [dict(name=p.findtext("VarName"), type=p.findtext("VarType"),
                                  io=p.findtext("VarClassify"), meaning=p.findtext("VarComment"))
                             for p in item.findall("ParamVars/VarDataInfo/BaseInfo")
                             if p.findtext("VarClassify") in ("VAR_INPUT","VAR_OUTPUT","VAR_IN_OUT")]
    for item in ET.parse(serial/"STSysFunc.xml").getroot():
        name = item.findtext("FuncName").upper()
        db[name]["st_signatures"] = [[dict(name=p.findtext("Name"), type=p.findtext("Type"))
                                      for p in f.findall("COperands/COperand")]
                                     for f in item.findall("CFuncs/SysCFunc")]
    for item in ET.parse(serial/"ToolBoxXML/STDirectivesXML.xml").getroot().iter("TreeNodeData"):
        template = item.findtext("Implementation")
        if template and template.strip():
            name = item.findtext("Name").upper()
            db[name]["st_template"] = template.strip()
            if not db[name].get("function"):
                db[name]["function"] = item.findtext("Description")
    return db


def section_names(number, title):
    if "样例程序" in title or "使用案例" in title:
        return []
    names = []
    for group in re.findall(r"[\[【]([^\]】]+)[\]】]", title):
        if not re.fullmatch(r"[A-Za-z0-9_$<>＝=.,、\s□…]+", group):
            continue
        for token in re.findall(WORD, group, FLAGS):
            if token.endswith("□"):
                comparisons = ("=","<>") if "$" in token else ("=",">","<","<>",">=","<=")
                names.extend(token[:-1]+s for s in comparisons)
            elif "_TO_" not in token and token != "TO_<>":
                names.append(token)
    if number == "2" and re.match(r"11-(?:3|4)-", title):
        names.extend(re.findall(r"\b[A-Z][A-Z0-9_]*\b", re.sub(r"[\u3400-\u9fff]", " ", title)))
        names = [n for n in names if n not in {"ST","POU","FB"}]
    if "A_PROBE_1" in names and "A_PROBE_5" in names:
        names.extend(f"A_PROBE_{i}" for i in (2,3,4,6))
    if "BMC_G_SetOverridelmd" in names:
        names = ["BMC_G_SetOverrideImd"]  # Body and pin table spell Immediate with I.
    if "EC_ESCWR" in names:
        names.append("EC_REGWR")  # Book heading vs body/editor mnemonic.
    return list(dict.fromkeys(n.upper() for n in names))


def snip(text, begin, end):
    match = re.search(begin, text)
    if not match:
        return ""
    tail = text[match.end():]
    stop = re.search(end, tail)
    return tail[:stop.start()].strip() if stop else ""


def handbook_section(text):
    # Keep the width-specific table as a unit. QMOV and MOV on the same page
    # have different CPU/firmware conditions.
    table = snip(text, r"(?:\n|^)(?=(?:16\s*位指令|32\s*位指令|64\s*位指令|指令形式|执行条件))",
                 r"\n(?:\d[)、.]\s*(?:操作数|指令表现|相关变量|指令说明|功能|引脚)|指令\s*名称\s*图形)")
    operands = snip(text, r"\n\d[)、.]\s*操作数\s*\n", r"\n\d[)、.]\s*")
    variables = snip(text, r"\n\d[)、.]\s*相关变量\s*\n", r"\n\d[)、.]\s*")
    summary = snip(text, r"\n1[)、.]\s*指令概述\s*\n", r"\n")
    result = {}
    for k,v in (("function_summary",summary),("execution_model_firmware_table",table),
                ("operand_table",operands),("variable_table",variables)):
        if v:
            result[k] = v
    return result


def example(section, name, entry):
    signatures = entry.get("lad_signatures",[])
    arities = {len(v["operands"]) for v in signatures if v["code"] in entry.get("editor_codes",[])}
    if "editor_operands" in entry:
        arities.add(len(entry["editor_operands"]))
    for line in section.splitlines():
        m = re.search(r"(?<![A-Za-z0-9_])"+re.escape(name)+r"[ \t]+("+ADDRESS+
                      r"(?:[ \t]+"+ADDRESS+r"){0,18})(?![A-Za-z0-9_.])", line, FLAGS)
        if m and len(m[1].split()) in arities:
            return " ".join([name, *m[1].split()])
    return None


def include_books(db, root, zg, cache):
    manuals, sections = {}, {}
    editor_tokens = re.compile(r"(?<![A-Z0-9_])(?:"+"|".join(re.escape(n) for n in sorted(db,key=len,reverse=True))+r")(?![A-Z0-9_])", re.ASCII|re.I)
    mentions=defaultdict(list)
    for number, source, book in documents(root, zg, cache):
        manuals[number] = source
        pages = [norm(t) for t in book["pages"]]
        for pg,text in enumerate(pages,1):
            for label in {m[0].upper() for m in editor_tokens.finditer(text)}:
                mentions[label].append((number,pg))
        doc_sections = []
        if number not in ("1","6","ZG"):
            for pg, title in book["outline"]:
                title = norm(title)
                names = section_names(number,title)
                if names:
                    doc_sections.append((pg,title,names))
        doc_sections.extend(EXTRA.get(number, []))
        if number == "2":
            for pg in range(23,30):
                seen = []
                for line in pages[pg-1].splitlines():
                    m = re.fullmatch(r"("+WORD+r")\s+(.+?)\s+(LD(?:、ST)?|ST)",line)
                    if m and m[1].upper() in db:
                        key = m[1].upper()
                        seen.append(key)
                        db[key].setdefault("languages", [])
                        for lang in m[3].split("、"):
                            if lang not in db[key]["languages"]:
                                db[key]["languages"].append(lang)
                        if not db[key].get("function"):
                            db[key]["function"] = m[2]
                if seen:
                    doc_sections.append((pg,"2-1 指令速查表",seen))
        if number == "ZG":
            for pg, column in ZG_TABLE.items():
                names = []
                for token in column.split():
                    name = token.removesuffix("*")
                    names.append(name)
                    if token.endswith("*") and "D"+name in db:
                        names.append("D"+name)
                doc_sections.append((pg,"3.2 指令一览表（ZG，插补专属 ZGM 小节另列）",names))
        if not doc_sections:
            continue
        for pg,title,names in sorted(doc_sections, key=lambda s:s[0]):
            sid = f"{number}:{pg}:{title}"
            first = pages[pg-1]
            # A page may contain the end of the preceding instruction.
            norm_title = re.match(r"^(\d+(?:[-.]\d+)+)[.、\s]",title)
            if norm_title and (m:=re.search(r"(?m)^"+re.escape(norm_title[1])+r"[.、\s]",first)):
                first = first[m.start():]
            section_end = min([start for start, _, _ in doc_sections if start > pg] + [len(pages)+1])
            full = "\n".join([first,*pages[pg:section_end-1]])
            part = dict(section=title, pdf_page=pg)
            if number != "ZG" and title != "2-1 指令速查表":
                part.update(handbook_section(full[:10000]))
            if number=="7" and pg in (7,22):
                fields=[]
                for i in (range(8,22) if pg==7 else range(23,36)):
                    for line in pages[i-1].splitlines():
                        match=re.fullmatch(r"([A-Za-z][A-Za-z0-9_]*)\s+(BOOL|D?INT|U?D?INT|L?REAL|WORD|DWORD)\s+(.+)", line, re.I)
                        if match:
                            fields.append(dict(name=match[1],type=match[2],meaning=match[3],pdf_page=i))
                part["parameter_tables"]=fields
            sections[sid] = part
            for name in names:
                name = name.upper()
                entry = db[name]
                refs = entry.setdefault("sections",[])
                if sid not in refs:
                    refs.append(sid)
                if number == "ZG":
                    entry["zg3_table_page"] = pg
                elif title != "2-1 指令速查表" and not entry.get("manual_example"):
                    ex = example(full,name,entry)
                    if ex:
                        entry["manual_example"] = dict(text=ex,source=sid)
                if not entry.get("function") and number != "ZG":
                    entry["function"] = part.get("function_summary") or title
        if number == "2":
            convert = next(k for k in sections if k.startswith("2:209:"))
            for name, entry in db.items():
                if re.fullmatch(r"[A-Z]+_TO_[A-Z]+",name):
                    entry.setdefault("sections",[]).append(convert)
            generic = next(k for k in sections if k.startswith("2:210:4-8-19"))
            for typ in ("BIT","BOOL","SINT","INT","DINT","LINT","USINT","UINT","UDINT",
                        "ULINT","REAL","LREAL","BYTE","WORD","DWORD","LWORD","STRING"):
                db["TO_"+typ].setdefault("sections",[]).append(generic)
    for name,entry in db.items():
        if not entry.get("sections"):
            entry["body_name_hits"]=[dict(manual=n,pdf_page=p) for n,p in mentions.get(name,[])]
    return manuals, sections


def main():
    cli = argparse.ArgumentParser(description=f"{VERSION} 厂家资料索引维护")
    cli.add_argument("--install",type=Path,default=Path(r"C:\Program Files\XDPPro\3.8.2_20261106"))
    cli.add_argument("--zg-manual",type=Path,required=True)
    cli.add_argument("--cache",type=Path)
    cli.add_argument("--output",type=Path,default=Path(__file__).with_name("instructions.json"))
    args=cli.parse_args()
    db=vendor_data(args.install)
    manuals,sections=include_books(db,args.install,args.zg_manual,args.cache)
    for name,entry in db.items():
        if name in {n.upper() for n in LIBRARY_TREE} and all("4-5-2 查看 POU" in s for s in entry["sections"]):
            related=name.removeprefix("BMC_")
            entry["function"]=("对应传统梯形图条目：" + db[related]["function"]
                               if related in db and db[related].get("function")
                               else "厂家单轴运动库图列名称，功能说明待本库声明核实。")
            entry["catalog_only"]=True
            entry["example"]=dict(kind="实例声明；接线签名待核",text=f"VAR instance : {name}; END_VAR")
            entry["related_lad_mnemonic"]=related if related in db else None
            entry["operands_note"]="PDF 图中此项只列库目录名，所选变量表是 BMC_A_MoveR 的声明。应从所用库的公开声明核对本项类型和顺序。"
        add_pins(name,entry,sections)
        if name in NOTES:
            entry["function"]=NOTES[name]
        if name in ST_OPERATORS:
            function,example_text,operands=ST_OPERATORS[name]
            entry.update(function=function, languages=["ST"], operands_note=operands,
                         example=dict(kind="ST",text=example_text))
        if name==":=":
            entry["operands_note"]="先写可赋值的目标，:= 后为与目标类型兼容的表达式。"
        if name=="NAME_C":
            entry["operands_note"]="C 函数块的参数个数、顺序和类型取自当前工程的块声明。"
        if re.fullmatch(r"[A-Z]+_TO_[A-Z]+",name):
            left,right=name.split("_TO_")
            entry["function"]=f"将 {left} 输入值转换为 {right} 结果。"
        elif name.startswith("TO_") and name[3:].isalpha():
            entry["function"]=f"将输入值转换为 {name[3:]}。"
        if name=="EC_ESCWR":
            entry["function"]="高级运动控制篇使用此章节标题，正文和编辑器的可输入助记符为 EC_REGWR。"
            entry["example"]={"kind":"正文指令名","text":"按 EC_REGWR 的六个位置参数接线，详见 EC_REGWR。"}
        if "example" not in entry:
            entry["example"]=make_example(name,entry)
        entry["models"],entry["execution"]=models_and_trigger(name,entry,sections)
        if entry.get("catalog_only"):
            entry["reference_class"]="手册库目录补充"
        else:
            entry["reference_class"]="厂家手册" if entry.get("sections") else "编辑器补充"
    data = dict(vendor_software=VERSION, manuals=manuals, sections=sections, instructions=dict(sorted(db.items())))
    # One record per line for small, reviewable future reference changes.
    with args.output.open("w",encoding="utf-8",newline="\n") as out:
        out.write('{\n"vendor_software": '+json.dumps(VERSION)+',\n')
        for key in ("manuals","sections","instructions"):
            out.write(json.dumps(key)+': {\n')
            out.write(',\n'.join(json.dumps(name,ensure_ascii=False)+': '+json.dumps(val,ensure_ascii=False,
                                  separators=(",",":")) for name,val in data[key].items()))
            out.write('\n}'+(',' if key!="instructions" else '')+'\n')
        out.write('}\n')
    print(f"{len(db)} 个索引名称，{len(sections)} 处章节入口")


if __name__ == "__main__":
    main()
