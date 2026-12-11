"""Public POU interfaces in the handbooks supplied with XDPPro 3.8.2_20261106."""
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
    "BMC_A_PLSR": ("高级运动控制篇 PDF 第 69、71 页。按第 69 页梯形图左右引脚自上而下排列。类型只填例程表确认的值。",
        """I Execute BOOL 上升沿启动
        I SegmentTotal UDINT 总段数
        I pPLSRData BMC_AXIS_PLSRDATA* 运动段数据数组的首地址
        I MotionType ? 运动类型
        I StartSegment ? 起始段
        I AccDecType ? 加减速方式
        I AccTime ? 加速时间
        I DecTime ? 减速时间
        I StartVel ? 起始速度
        I EndVel ? 结束速度
        I DefaultVel ? 默认速度
        I SendMode ? 发送模式
        B Axis BMC_AXIS_REF 连接已配置的轴
        O ErrCode ? 错误码
        O CurSegment ? 当前段
        O Done BOOL 本次执行完成
        O Busy ? 忙碌
        O Active ? 激活状态
        O Abort ? 被打断
        O Err ? 错误状态"""),
    "BMC_A_RESET": ("高级运动控制篇 PDF 第 65 页工程画面。显示的引脚顺序可核对，未显示数据类型。",
        """I Execute ? 触发轴清错
        B Axis BMC_AXIS_REF 系统轴引用
        O ErrCode ? 错误码
        O Done ? 完成
        O Busy ? 忙碌
        O Err ? 错误状态"""),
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
    "RC_ROTATINGCUTTER": ("工艺库用户手册 PDF 第 22 页图块。按图块左右引脚自上而下排列。未显示的库结构名称和数值类型保留待核。",
        """I Enable BOOL 使能
        I InData ? 飞剪输入参数
        I InBit ? 输入标志位
        I InConfig ? 配置
        I InProbe ? 探针参数
        B MasterAxis BMC_AXIS_REF 主轴，图中连接系统轴
        B SlaveAxis BMC_AXIS_REF 从轴，图中连接系统轴
        O OutBit ? 输出状态位
        O Error BOOL 错误标志，图示 FALSE
        O ErrorID ? 错误码
        O OutData ? 输出数据"""),
}


def add_pins(name, entry, sections):
    if name in PINS:
        source,decl = PINS[name]
        entry["pins"]=rows(decl)
        entry["pin_source"]=source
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
