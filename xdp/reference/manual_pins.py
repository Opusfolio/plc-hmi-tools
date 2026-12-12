"""Public POU interfaces from XDPPro 3.8.2_20261106 and its handbooks."""
import re


# PDF 64, 4-5-2. Names in the library tree are searchable independently of
# the illustration's selected item, whose full pin declaration is visible.
LIBRARY_TREE = ("BMC_A_BacklashComp BMC_A_CMoveA BMC_A_CMoveR BMC_A_CombineAxis BMC_A_CYCPos "
                "BMC_A_CYCSup BMC_A_CYCTrq BMC_A_CYCVel BMC_A_DRVA BMC_A_DRVI BMC_A_Follow "
                "BMC_A_GearIn BMC_A_GearOut BMC_A_Halt BMC_A_Home BMC_A_ImmediateStop BMC_A_Mode "
                "BMC_A_MoveA BMC_A_MoveFeed BMC_A_MoveR BMC_A_MoveSup BMC_A_PitchComp BMC_A_PLSF "
                "BMC_A_PLSR BMC_A_PositionProfile BMC_A_Power BMC_A_Probe BMC_A_Reset "
                "BMC_A_ResetFollowingErr BMC_A_Stop BMC_A_TorqueCtrl BMC_A_TouchProbe BMC_A_VelMove "
                "BMC_A_Write BMC_A_ZRN BMC_X_FeedPosFilter BMC_X_FErrComp BMC_X_UpdatePara").split()

UNKNOWN = "此图未给类型"

# XDPPro shows the POU's own version on the content tab and the version
# of the containing library separately in the library manager.
LIBRARY_INTERFACES = {
    "BMC_A_PLSR": ("XJBasicMotionControlAxis", "V1.1.2", "BMC_A_PLSR", "2024-06-14"),
    "BMC_A_RESET": ("XJBasicMotionControlAxis", "V1.1.2", "BMC_A_Reset", "2024-06-14"),
    "RC_ROTATINGCUTTER": ("XJFlyingShearAndRotatingCutter", "V1.0.21", "RC_RotatingCutter", "2022-05-10"),
}


def rows(text):
    result=[]
    for line in text.strip().splitlines():
        io,name,typ,meaning=line.strip().split(None,3)
        result.append(dict(io={"I":"VAR_INPUT","B":"VAR_IN_OUT","O":"VAR_OUTPUT"}[io],
                           name=name,type=UNKNOWN if typ=="?" else typ,meaning=meaning))
    return result


PINS = {
    "BMC_A_POWER": ("高级运动控制篇 PDF 第 65–66 页。第 66 页实例视图把 Axis 显示为 BMC_AXIS_REF*。",
        """I Enable BOOL 使能输入
        B Axis BMC_AXIS_REF 轴引用，连接引用启用的系统轴
        O ErrCode UINT 错误码
        O PwrStat BOOL 使能状态"""),
    "BMC_A_MOVER": ("高级运动控制篇 PDF 第 64 页，4-5-2，厂家库 1.0.0 的引脚定义截图。",
        """I Execute BOOL 边沿触发执行
        B Axis BMC_AXIS_REF 目标轴引用
        I Pos LREAL 相对目标位置
        I Vel LREAL 目标速度，u/s
        I Acc LREAL 加速度，u/s²
        I Deceleration LREAL 减速度，u/s²
        I Jerk LREAL 加加速度，u/s³
        I ContinuousMode UINT 持续更新，0 不更新，1 更新
        I Dir UINT 方向
        I BufferMode UINT 缓存模式，0 中断，1 缓存
        O ErrCode UINT 错误码
        O Done BOOL 完成状态
        O Busy BOOL 忙碌状态
        O Active BOOL 激活状态
        O Abort BOOL 打断状态
        O Err BOOL 错误状态"""),
    "BMC_A_PLSR": ("高级运动控制篇 PDF 第 69、71 页。第 69 页图中 Axis 在左侧最下方，库声明中为第 2 行。",
        """I Execute BOOL 上升沿启动
        B Axis BMC_AXIS_REF 连接已配置的轴
        I SegmentTotal UDINT 总段数（1–500）
        I pPLSRData BMC_AXIS_PLSRDATA* 运动段数据数组的首地址
        I MotionType UDINT 运动模式
        I StartSegment UDINT 起始执行段数
        I AccDecType UINT 加减速类型
        I AccTime UINT 加速时间
        I DecTime UINT 减速时间
        I StartVel LREAL 起始速度
        I EndVel LREAL 终止速度
        I DefaultVel LREAL 默认速度
        I SendMode UINT 发送模式
        O ErrCode UINT 指令错误码
        O CurSegment UINT 当前执行段
        O Done BOOL 本次执行完成
        O Busy BOOL 忙碌
        O Active BOOL 激活状态
        O Abort BOOL 被打断
        O Err BOOL 错误状态"""),
    "BMC_A_RESET": ("高级运动控制篇 PDF 第 65 页工程画面与库声明的名称和次序一致，图中未标明类型。",
        """I Execute BOOL 触发轴清错
        B Axis BMC_AXIS_REF 系统轴引用
        O ErrCode UINT 错误码
        O Done BOOL 完成
        O Busy BOOL 忙碌
        O Err BOOL 错误状态"""),
    "BPC_TEMP_PID": ("基本指令篇 PDF 第 376–377、383–384 页，7-2-2；第 376 页图块引脚顺序。",
        """I Enable BOOL 使能控制器
        I SetValue REAL 目标温度，℃
        I PresentValue REAL 当前测量温度，℃
        I ManualValue REAL 手动输出值，百分比
        I LineValue REAL 线性控制温度斜率，℃/min
        I PIDMode UINT 工作模式，0～6
        I ModeActive BOOL 上升沿激活所选模式
        I WarningCLR BOOL 上升沿清除警告
        I ErrorCLR BOOL 上升沿清除错误与警告
        I Reset BOOL 上升沿重启控制器
        O CurrentSetValue REAL PID 内部实际设定值，℃
        O HeatOutput REAL 加热输出百分比
        O CoolOutput REAL 制冷输出百分比
        O HeatOutput_Analog DINT 加热模拟量输出
        O CoolOutput_Analog DINT 制冷模拟量输出
        O HeatOutput_PWM BOOL 加热 PWM 输出
        O CoolOutput_PWM BOOL 制冷 PWM 输出
        O State UINT 当前控制模式，0～7
        O WarningFlag BOOL 至少存在一项警告
        O WarningCode UDINT 警告位掩码
        O ErrorFlag BOOL 至少存在一项未处理错误
        O ErrorCode UDINT 错误位掩码"""),
    "FS_FLYINGSHEAR": ("工艺库用户手册 PDF 第 6 页引脚定义、第 7 页图块。表序采用第 6 页厂家声明。",
        """I Enable BOOL 内部使能
        B MasterAxis BMC_AXIS_REF 主轴
        B SlaveAxis BMC_AXIS_REF 从轴
        I InData FS_INPARAM 工艺输入参数
        I InBit FS_INBIT 输入标志位
        I InConfig FS_INCONFIG 输入配置
        I InProbe FS_PROBECONFIG 探针配置
        O OutBit FS_OUTBIT 输出状态位
        O Error BOOL 错误标志
        O ErrorID UINT 错误码
        O OutData FS_OUTDATA 输出数据"""),
    "RC_ROTATINGCUTTER": ("工艺库用户手册 PDF 第 22 页图块、第 35 页 3.2 输出参数。图中 MasterAxis、SlaveAxis 在左侧下方，库声明中为第 2、3 行。仅取至 OutData 的公开接口。",
        """I Enable BOOL 使能
        B MasterAxis BMC_AXIS_REF 主轴
        B SlaveAxis BMC_AXIS_REF 从轴
        I InData RC_INPARAM 旋切参数
        I InBit RC_INBIT 旋切控制位
        I InConfig RC_INCONFIG 旋切配置
        I InProbe RC_PROBECONFIG 探针配置
        O OutBit RC_OUTBIT 输出状态位
        O Error BOOL 错误标志位
        O ErrorID UINT 错误码
        O OutData RC_OUTDATA 输出数据"""),
}


# The A_PLSR register layout is a separate interface. Never promote its
# register types to POU declarations, even where the parameter names match.
PLSR_REGISTERS = {
    "MotionType":   (172, "S1", "MotionType", "INT32U"),
    "StartSegment": (172, "S1+2", "StartSegment", "INT32U"),
    "AccDecType":   (172, "S1+4", "AccDecType", "INT16U"),
    "AccTime":      (172, "S1+5", "AccT", "INT16U"),
    "DecTime":      (173, "S1+6", "DecT", "INT16U"),
    "StartVel":     (173, "S1+8", "Vs", "FP64"),
    "EndVel":       (173, "S1+12", "Ve", "FP64"),
    "DefaultVel":   (173, "S1+16", "DefaultV", "FP64"),
    "SendMode":     (173, "S1+20", "SendMode", "INT16U"),
    "ErrCode":      (173, "S2", "ErrCode", "INT16U"),
    "CurSegment":   (173, "S2+1", "cursegment", "INT16U"),
    "Busy":         (173, "S3+1", "Busy", "BOOL"),
    "Active":       (173, "S3+2", "Active", "BOOL"),
    "Abort":        (173, "S3+3", "Abort", "BOOL"),
    "Err":          (173, "S3+4", "Error", "BOOL"),
}


def pin_evidence(name, pin):
    key = pin["name"]
    if name == "BMC_A_PLSR":
        pin["source"] = "高级运动控制篇 PDF 69、71 页，4-5-5、4-5-6"
        if key in PLSR_REGISTERS:
            page, address, label, typ = PLSR_REGISTERS[key]
            pin["related_lad_parameter"] = dict(
                mnemonic="A_PLSR", pdf_page=page, address=address, name=label,
                register_type=typ, scope="传统 A_PLSR 寄存器参数。POU 类型和方向取自原厂库声明。")
    elif name == "BMC_A_RESET":
        pin["source"] = "高级运动控制篇 PDF 65 页图，轴引用见第 66、69 页"
    elif name == "RC_ROTATINGCUTTER":
        pin["source"] = "工艺库用户手册 PDF 22 页"
        if key in ("Error", "ErrorID"):
            pin["source"] += "图块及第 35 页 3.2 输出参数表"
        elif key in ("InData", "InBit", "InConfig", "InProbe"):
            pin["source"] += "图块。第 28、31、33、34 页示例中结构类型列被截断。"
        elif key in ("OutBit", "OutData"):
            pin["source"] += "图块。第 35 页列出了成员类型，输出结构全名见原厂库声明。"


def add_pins(name, entry, sections):
    if name in PINS:
        source,decl = PINS[name]
        entry["pins"]=rows(decl)
        entry["pin_source"]=source
        if name in LIBRARY_INTERFACES:
            library, version, pou, date = LIBRARY_INTERFACES[name]
            entry["pin_declaration"] = dict(
                library=library, library_version=version, pou_name=pou, pou_version="1.0.0",
                pou_date=date, screenshot=f"原厂声明-{pou}.jpeg", version_screenshot="原厂系统库版本.jpeg")
            entry["pin_source"] = f"{library} {version} → {pou} 内容信息，按公开声明行序。{source}"
        for index, pin in enumerate(entry["pins"], 1):
            pin_evidence(name, pin)
            if name in LIBRARY_INTERFACES:
                pin["declaration_row"] = index
                pin["source"] = f"{library} {version} → {pou} 第 {index} 行。{pin['source']}"
    elif name in ("BMC_A_JOG","BMC_A_INCH","BMC_G_SETOVERRIDEIMD","BMC_G_READPATHSEL"):
        sid=next(s for s in entry["sections"] if "variable_table" in sections[s])
        table=sections[sid]["variable_table"]
        for old,new in (("BMC_AXIS _REF","BMC_AXIS_REF"),("BMC_GROU\nP _REF","BMC_GROUP_REF"),
                        ("BMC_GROUP _REF","BMC_GROUP_REF"),("BMC_GROUP_REA\nDPATHSELDATA","BMC_GROUP_READPATHSELDATA")):
            table=table.replace(old,new)
        markers=list(re.finditer(r"^(VAR_(?:IN_OUT|INPUT|OUTPUT))\b|^([A-Za-z][A-Za-z0-9_]*) (BOOL|UINT|UDINT|LREAL|BMC_[A-Z0-9_]+) ",table,re.M))
        entry["pins"]=[]
        for i,match in enumerate(markers):
            if match[1]:
                io=match[1]
                continue
            end=markers[i+1].start() if i+1<len(markers) else len(table)
            entry["pins"].append(dict(io=io,name=match[2],type=match[3],meaning=" ".join(table[match.end():end].split())))
        entry["pin_source"]=sid
    if "pin_source" in entry:
        entry["unconfirmed_pin_types"]=[p["name"] for p in entry["pins"] if p["type"]==UNKNOWN]
