"""Interpret the extracted XDPPro 3.8.2_20261106 handbook records for display."""
import re

ST_OPERATORS = {
    "+": ("加法", "result := a + b;", "a、b、result 为同型数值，例如 INT。"),
    "-": ("减法或一元求负", "result := a - b;", "同型数值。仅给一个操作数时取负。"),
    "*": ("乘法", "result := a * b;", "a、b、result 为同型数值，例如 INT。"),
    "/": ("除法", "result := a / 2.0;", "本例 a、result 为 REAL；除数须非零。"),
    "^": ("解引用", "result := ptr^;", "ptr 应指向有效变量，result 与所指数据同型。"),
    "()": ("括号内表达式优先求值", "result := (a + b) * 2;", "本例 a、b、result 为 INT。"),
    "&": ("与", "both := a & b;", "本例 a、b、both 为 BOOL。"),
    **{op: (label,f"match := a {op} b;","本例 a、b 为 INT，match 为 BOOL。")
       for op,label in (("=","等于"),("<>","不等于"),("<","小于"),(">","大于"),("<=","小于等于"),(">=","大于等于"))},
}

EXAMPLES = {
    "DRST": ("LD", "DRST C0"),
    "DRVR": ("LD 操作数格式示例", "DRVR D0 D2 Y0 Y1；按硬件指令表的极坐标快速定位条目，使用不同的输出端口。极坐标数值单位及参数范围须在目标机型确认。"),
    "NAME_C": ("C 功能块调用占位名", "在 XDPPro 建立名为 AddOne 的 C 功能块并声明其输入、输出。梯形图从功能块列表插入 AddOne，按该块声明接线。NAME_C 代表用户定义的块名。"),
    "WAIT": ("BLOCK", "在顺序功能块的等待配置中选择信号量 SEM0。另一个梯级用上升沿接 POST SEM0；执行 WAIT SEM0 后该信号量复位。"),
    "POST": ("LD", "LDP M30\nPOST SEM0"),
    "SBLOCK": ("BLOCK", "在梯形图插入编号为 0 的顺序功能块，编辑器生成 SBLOCK 与 SBLOCKE。为块设置上升沿条件，每次触发按序执行一次。"),
    "SBLOCKE": ("BLOCK", "在 SBLOCK 0 的顺序功能段末尾由配置界面生成 SBLOCKE。"),
    ":=": ("ST", "target := source;  (* source 和 target 声明为 INT *)"),
    "<>_TO_<>": ("ST", "VAR a : INT; b : DINT; END_VAR\nb := INT_TO_DINT(a);"),
    "TO_<>": ("ST", "VAR a : INT; b : DINT; END_VAR\nb := TO_DINT(a);"),
    "DRVI": ("LD", "DRVI K1000 K1000 K100 Y0 Y1"),
    "DRVA": ("LD", "DRVA K1000 K1000 K100 Y0 Y1"),
    "STOP": ("LD", "STOP Y0 K0  （脉冲端口 Y0 缓停；定位控制篇 1-2-7）。精确定时另有 STOP ET0，参见基本指令篇的精确定时。"),
    "COLR": ("LD", "COLR K1 K500 K3 M1 K2"),
    "BMC_A_JOG": ("POU 接线", "声明实例 jog；Axis 接有效 BMC_AXIS_REF，Enable 先置 TRUE，再接通 JogForward。监视 Busy、Error 和 ErrorID。"),
    "BMC_A_INCH": ("POU 接线", "声明实例 inch；Axis 接有效 BMC_AXIS_REF，给定 Distance、Velocity 等运动参数。先接通 Enable，再接通 InchForward，监视 Busy。"),
    "BMC_A_POWER": ("POU 接线", "在梯形图插入 BMC_A_POWER，声明一个实例；Axis 接系统轴引用，Enable 接 BOOL 请求信号，观察状态输出。"),
    "BMC_A_MOVER": ("POU 接线", "在梯形图插入 BMC_A_MOVER 并声明实例，连接已使能的轴引用；给定相对位移和运动参数后用 Execute 启动。"),
    "BMC_A_PLSR": ("POU 接线", "实例输入 Axis 接 BMC_Axis000，pPLSRData 指向两段 BMC_AXIS_PLSRDATA，SegmentTotal 给 2；Execute 上升沿启动，Done 接 BOOL。"),
    "BMC_A_RESET": ("POU 接线", "在系统轴 ErrorStop 状态触点的上升沿调用实例的 Execute，Axis 连接该系统轴。见高级运动控制篇 PDF 第 65 页图。"),
    "BMC_G_SETOVERRIDEIMD": ("POU 接线", "实例 AxesGroup 接有效轴组，Enable 接 BOOL，VelFactor 给 100.0 表示 100% 插补倍率；读取 Busy、Error。"),
    "BMC_G_READPATHSEL": ("POU 接线", "轴组使能且路径选择完成；实例 AxesGroup 接该轴组，Mode=1，LineNum=4，触发 Execute，Done 后读取 PathSelPara。"),
    "BPC_TEMP_PID": ("POU 接线", "插入 BPC_TEMP_PID，由软件建立 _SYS_PID 实例；SetValue 和 PresentValue 接 REAL，Enable 接 BOOL，观察 HeatOutput 和 ErrorFlag。"),
    "FS_FLYINGSHEAR": ("工艺库配置", "建立 FS_FlyingShear 实例，为追剪参数组选择 PacMode=0，填入料长 CutLength 并按第 2.1 节配置滑台运动范围。定长剪切配套例在 PDF 第 14 页。"),
    "RC_ROTATINGCUTTER": ("工艺库配置", "建立 RC_RotatingCutter 实例，为飞剪参数组选择 PacMode=0 和料长 CutLength，按第 3.1 节选择同步模式。定长剪切配套例在 PDF 第 26 页。"),
}

TRIGGER = {"HIGHLEVEL":"电平有效", "RISING":"上升沿", "FALLING":"下降沿",
           "LOWLEVEL":"低电平", "NONE":"无触发属性"}

NOTES = {
    "DRST": "对按 32 位方式计数的计数器复位。",
    "DRVR": "极坐标快速定位。",
    "NAME_C": "ZG 手册用 NAME_C 表示用户自定义的 C 函数功能块，调用名称及参数以项目声明为准。",
    "SBLOCK": "开始编号指定的顺序功能块。", "SBLOCKE": "结束对应的顺序功能块。",
    "WAIT": "在顺序功能块中等待指定信号量或定时到。", "POST": "投递信号量 SEM，配合顺序功能块内的 WAIT 使用。",
    "ANDINV": "对前段逻辑结果取反。", "ANDMEP": "对前段逻辑结果检测上升沿。", "ANDMEF": "对前段逻辑结果检测下降沿。",
    "A_PROBE_6": "第六路探针，将满足探针触发条件时的轴位置锁存。",
    "BMC_G_READPATHSEL": "读取轴组当前行或指定行的已加载路径参数。",
    "BMC_A_POWER": "使能轴。","BMC_A_MOVER": "轴的相对定位。","BMC_A_PLSR": "发送多段脉冲。",
    "BMC_A_RESET": "对指定轴执行错误复位。",
    "BPC_TEMP_PID": "依据给定值和反馈值执行温度闭环控制。",
    "FS_FLYINGSHEAR": "按滑台工艺参数执行定长、定标或不定长追剪。",
    "RC_ROTATINGCUTTER": "按同步模式、料长和刀轴参数执行旋转飞剪。",
}


def models_and_trigger(name, entry, sections):
    tables = []
    conditions = []
    for sid in entry.get("sections",[]):
        part=sections[sid]
        table=part.get("execution_model_firmware_table","")
        if "适用机型" not in table:
            continue
        # Preserve width-specific table blocks. Match the mnemonic listed in
        # front of a block before choosing between 16/32 and 64 bit variants.
        blocks=re.split(r"\n(?=(?:16|32|64)\s*位指令|\d+ 路探针\[)",table)
        candidates=[b for b in blocks if re.search(r"(?<![A-Z0-9_])"+re.escape(name)+
                         r"(?![A-Z0-9_])",b.split("执行条件")[0],re.I)]
        if not candidates or not any("适用机型" in b for b in candidates):
            candidates=blocks
            comparison=re.fullmatch(r"(Q|ED|D|E)?(?:LD|OR|AND)(?:\$)?[<>=]+", name)
            if comparison and "下述" in table:
                width = 64 if comparison[1] in ("Q","ED") else 32 if comparison[1] in ("D","E") else 16
                group=[b for b in blocks if f"{width} 位指令" in b.split("执行条件")[0]]
                if group:
                    candidates=group
            if name=="A_PROBE":
                candidates=blocks[:1]
        for item in candidates:
            if "适用机型" not in item:
                continue
            before, after=item.split("适用机型",1)
            model=re.split(r"(?:固件要求|软件要求|\n\d[)、.])",after)[0].strip()
            trigger=before.rsplit("执行条件",1)[-1].strip() if "执行条件" in before else ""
            if model:
                variant=before.split("执行条件")[0].strip()
                tables.append(dict(scope=variant or "本条/同组规格表",model=" ".join(model.split()),source=sid))
            if trigger and trigger!="-":
                conditions.append(dict(condition=trigger,source=sid))
    refs=entry.get("sections",[])
    specific=None
    if name=="DRST":
        specific=("XD/XL 基本指令篇的 32 位计数器复位格式，目标应为支持 32 位计数的 C/HC 计数器。","基本指令篇 PDF 第 59 页")
        conditions.append(dict(condition="在复位梯级导通时清除目标计数器。",source=specific[1]))
    elif name=="DRVR":
        specific=("XD/XL 硬件篇附录列出名称但未在该行逐系列划分。ZG 手册把极坐标插补放在 ZGM 专属表，并注暂不可用。","硬件篇 PDF 第 135 页；ZG 手册 PDF 第 33 页")
    elif name in ("FS_FLYINGSHEAR","RC_ROTATINGCUTTER"):
        p=7 if name=="FS_FLYINGSHEAR" else 22
        specific=("XDH、XLH，固件 V3.7.3a 及以上，软件 V3.7.17a 及以上。",f"工艺库用户手册 PDF 第 {p} 页")
        conditions.append(dict(condition="常开/闭线圈触发。",source=specific[1]))
    elif name in ("READSD","WRITESD"):
        specific=("带 SD 卡槽的 XD5（16 点除外）和 XDM。以太网型 PLC 不支持。","基本指令篇 PDF 第 470 页，10-5")
        conditions.append(dict(condition="在顺序功能块执行到已配置的 SD 模块读写步骤时执行。",source=specific[1]))
    elif name in ("SBLOCK","SBLOCKE","WAIT","POST"):
        specific=("XD、XL。XD 固件 V3.4.5 以下最多 8 个 BLOCK。其余见 9-1。","基本指令篇 PDF 第 432、439–440 页")
        conditions.append(dict(condition={"WAIT":"执行到等待步骤时检查 SEM0～SEM31 或配置的等待时间。","POST":"上升沿投递 SEM 信号，WAIT 消费后自动复位。","SBLOCK":"电平有效时顺序循环；上升沿触发时执行一次。","SBLOCKE":"执行到对应顺序功能块末端时结束本轮。"}[name],source=specific[1]))
    elif name=="BPC_TEMP_PID":
        specific=("仅 XD5E、XL5E，固件 ≥3.7.3，软件 ≥3.7.17c。","基本指令篇 PDF 第 388 页，7-2-3")
    elif name in ("BMC_A_POWER","BMC_A_MOVER","BMC_A_PLSR","BMC_A_RESET") or entry.get("catalog_only"):
        specific=("手册范围为 XDH、XLH、XG2，需安装相应运动控制库并配置轴引用。","高级运动控制篇 PDF 第 65–71 页，4-5")
    elif not tables and (name in ST_OPERATORS or any(s.startswith("2:") and sections[s]["section"].startswith("11-") for s in refs)):
        specific=("XD、XL 的 ST/POU 编程。软件 V3.7.16/3.7.16a 仅 EtherCAT 总线机型支持 POU；V3.7.17 及以上全系列支持 POU。","软件篇 PDF 第 147 页，第 6 章；基本指令篇第 11 章")
    if specific:
        tables.append(dict(scope="所引手册适用条件",model=specific[0],source=specific[1]))
    if name==":=":
        conditions.append(dict(condition="执行到赋值语句时，将右侧表达式的值写入左侧目标。",source="基本指令篇第 11-3-1 节"))
    if name=="NAME_C":
        conditions.append(dict(condition="按工程内所声明 C 功能块的输入和外层梯级条件执行。",source="ZC01 PDF 第 33 页；基本指令篇第 8 章"))
    if not tables and any(s.startswith("2:") and re.match(r"3[-.]",sections[s]["section"]) for s in refs):
        tables.append(dict(scope="基本顺控指令",model="XD、XL 全系列；POU 形式还需目标 PLC 支持 POU。",
                           source="基本指令篇 PDF 第 73 页，第 3-1 节"))
    if entry.get("zg3_table_page"):
        tables.append(dict(scope="ZG3",model="ZG 系列指令一览表列出本助记符",
                           source=f"ZC01 1.0 第 3.2 节，PDF 第 {entry['zg3_table_page']} 页"))
    # This note must never be turned into a supported model list.
    if not tables:
        tables.append(dict(scope="待逐型号核实",model="查下方章节、目标 CPU 和固件的指令列表。"))
    if not conditions and name in {"LD","LDI","AND","ANI","OR","ORI","OUT","SET","RST","LDP","LDF","TMR","TMR_A"}:
        explanation={
            "LD":"读取常开触点作为逻辑起点。","LDI":"读取常闭触点作为逻辑起点。",
            "AND":"常开触点串联。","ANI":"常闭触点串联。","OR":"常开触点并联。","ORI":"常闭触点并联。",
            "OUT":"线圈随本次扫描的逻辑结果更新。","SET":"导通时置位，条件撤销后保持。",
            "RST":"导通时复位目标；定时器/计数器的当前值按目标类型清零。",
            "LDP":"检测输入从 OFF 到 ON 的一次扫描。","LDF":"检测输入从 ON 到 OFF 的一次扫描。",
            "TMR":"条件导通后以指定时基计时，达到预置值后接通定时触点。",
            "TMR_A":"条件导通后以指定时基累计计时；复位及停电保持条件见 3-15-1。"}
        conditions.append(dict(condition=explanation[name],source="基本指令篇第 3 章"))
    if not conditions:
        for variant in entry.get("lad_signatures",[]):
            t=variant.get("trigger") or ""
            row=dict(condition=TRIGGER.get(t.upper(),t),variant=variant["code"],source="厂家编辑器 TriggerType")
            if t and row not in conditions:
                conditions.append(row)
    if not conditions:
        text="ST 语句或函数在所在控制流执行到该语句时求值。"
        if entry.get("pins") or name.startswith(("BMC_","FS_","RC_","BPC_")):
            text="按实例调用。使能、沿触发和完成位按本条输入/输出引脚或所引厂家例程核对。"
        elif not (entry.get("st_template") or entry.get("st_signatures") or "ST" in entry.get("languages",[])):
            text="本条未提取到独立触发条件，需核对对应指令页。"
        conditions.append(dict(condition=text))
    return tables,conditions


def make_example(name, entry):
    if ex:=entry.get("manual_example"):
        return dict(kind="厂家手册图中指令行",text=ex["text"],source=ex["source"])
    if name in EXAMPLES:
        kind,text=EXAMPLES[name]
        return dict(kind=kind,text=text)
    cv=re.fullmatch(r"([A-Z]+)_TO_([A-Z]+)",name)
    if cv or name.startswith("TO_") and len(name)>3:
        src,dst=cv.groups() if cv else ("INT",name[3:])
        return dict(kind="ST 声明及调用",text=f"VAR source : {src}; result : {dst}; END_VAR\nresult := {name}(source);")
    if pins:=entry.get("pins"):
        inputs=[p for p in pins if p["io"] in ("VAR_INPUT","VAR_IN_OUT")]
        outputs=[p["name"] for p in pins if p["io"]=="VAR_OUTPUT"]
        if name.endswith("_FC"):
            return dict(kind="函数接线",text=f"插入 {name}，将 {inputs[0]['name']} 接已声明的 {inputs[0]['type']} 实例。" if inputs else name)
        args=", ".join(f"{p['name']} := arg{i}" for i,p in enumerate(inputs,1))
        decl="\n".join(f"    arg{i} : {p['type']};" for i,p in enumerate(inputs,1))
        return dict(kind="ST 变量声明及实例调用示意",text=f"VAR\n    inst : {name};\n{decl}\nEND_VAR\ninst({args});"+
                    (f"  (* 输出 inst.{outputs[0]} *)" if outputs else ""))
    if template:=entry.get("st_template"):
        return dict(kind="XDPPro ST 工具箱模板",text=template)
    variants=entry.get("lad_signatures",[])
    if variants:
        selected=next((v for v in variants if v["code"]==name),variants[0])
        args=[]
        for i,arg in enumerate(selected["operands"]):
            # Only choose an address family explicitly offered for this slot.
            # Omit invisible/implicit context operands recorded with no forms.
            if not arg["forms"] and not arg["bit"] and not arg["word"] and arg["constant_flag"] in ("0",None):
                continue
            families=arg["word"] or arg["bit"]
            family=next((f for f in ("D","M","Y","X","T","C","HD","SEM","S","P","FD","HSCD","ET") if f in families), None)
            if family:
                args.append(family+(str(i*100) if family in ("D","HD","M") else "0"))
            elif arg["constant_flag"] not in (None,"0"):
                args.append("K1")
            else:
                args.append(f"<操作数{i+1}>")
        return dict(kind="LD 操作数格式示例；参数块须按本条手册配置",text=" ".join([name,*args]),
                    variant=selected["code"])
    if st:=entry.get("st_signatures"):
        return dict(kind="ST 签名接线示意",text=f"{name}("+", ".join(p["name"] for p in st[0])+");")
    if "editor_operands" in entry:
        args=[f"<{p.get('DataTypeModel') or '操作数'}_{i}>" for i,p in enumerate(entry["editor_operands"],1)]
        return dict(kind="编辑器声明形式（占位符需替换）",text=" ".join([name,*args]))
    return None
