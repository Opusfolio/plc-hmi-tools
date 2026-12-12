"""Resource-free V3/FmtVer 20401 records. No project data or serialized objects as inputs."""


def null_var():
    return dict(VarID=dict(VID=2147483647,IsNull=True),VarInfo=None,UsedWindowNumber=-1,UsedCtrlName='')


def empty_key():
    return dict(KeyVal='',Item=None,Addr='0')


def style():
    return dict(MutiStyles=None,Alpha=255,Align=0,RowGap=0,Colors=0,
                Fonts=dict(Name='微软雅黑',Size=12.0,MaxSize=12.0,AutoSize=False,IsFontFixed=False))


def permissions():
    return dict(IsOperatecfm=False,WaitTime=1,IsKeydelay=False,DelayTime=1,IsShowVerity=False,DisPlayMode=1,
                ShowVID=null_var(),ShowVIDState=0,IsEnableVerity=False,EnableVID=null_var(),EnableVIDState=0,
                UseDisableIcon=False,DisableIconRef=empty_key(),Align=0,QuitLimit=False,IsPopwin=False,
                IsHideElement=False,LimitRegion=0,Mode=1)


def condition(index):
    def operand():
        return dict(ManualUsed=0,Num=0.0,Txt='0',VarIdRef=null_var())
    return dict(Decimals=-1,ReadVarRef=null_var(),Id=index,Type=0,ConditionA=4,ConditionB=4,LogicCondition=0,
                MovA=operand(),MovB=operand(),Offset=0,Trigger=0,Flash=False,Speed=-1.0,IsError=index==3,
                Key=empty_key(),Css=style())


def primitive(spec, page, context):
    from xjp_compose import MODELS, SWITCH, local_text, text, check, keys, integer
    check(context.get('Ver')==3 and context['Info']['FmtVer']==20401 and context['$type']==
          'Hmi.Project.VerConvert.ProjectLoader.Project_Loader_V3+ContextGroup, Hmi.Project',
          '无模板原生创建仅支持 V3 / FmtVer 20401')
    typ=spec['type']
    required={'GRectangleControl':'type','StaticStringControl':'type text','FunctionKeyControl':'type text target_page'}
    check(typ in required,'未支持无模板创建此类型')
    keys(spec,required[typ])
    model=MODELS[typ]
    shape={'$type':model['shape'],'FillColor':'WhiteSmoke','IsVisible':False,'Order':0,'SupportResType':1,
           'CtrlIdx':0,'IsInDeepCopy':False,'IsFix':False,'IsHide':False,'IsNeedCompile':True,'IsPublic':False,
           'PublicId':-1,'CallShapeName':None,'DrawAction':None}
    p={'$type':model['property'],'Position':'0, 0','Size':'1, 1','SupportOPMethod':3,'RotateAngle':0.0,
       'MirrorState':0,'RotateCenter':None,'MinSize':'1, 1','MaxSize':'0, 0','IsOnlySquare':0,
       'AttachPointList':None,'ApCalculatorList':None,'OffX':null_var(),'OffY':null_var(),'Perm':permissions(),
       'IsFix':False,'Width':1,'Height':1,'WinNo':page,'CtrlName':model['prefix']+'0','CtrlDescription':'',
       'CtrlTxtDesc':local_text(['']),'X':0,'Y':0,'IsEnable':False,'IsRecord':False,
       'OutRectX':0,'OutRectY':0,'OutRectW':1,'OutRectH':1}
    shape['Property']=p
    if typ=='GRectangleControl':
        shape.update(SupportResType=0,isUpdateProperty=False)
        p.update(SupportOPMethod=7,Line=dict(Color=0,Weight=1,Type=0,Alpha=255),UseLine=False,CirDiameter=0,
                 Fill=dict(UseFillin=True,BackColor=16777215,EndColor=16777215,Gradient=0,FillStyle=0,
                           FadeoutPercent=100,FillinStyle=0,ColorFillinStyle=0))
    elif typ=='StaticStringControl':
        shape.update(ShapeType=2)
        p.update(Txt=local_text([text(spec['text'])]),Css=style(),IsFillColor=False,FillColor=16777215,
                 Border=dict(IsBorder=False,Size=0,Style=0,Colors=0,Alpha=0))
    else:
        shape.update(ShapeType=3)
        check(integer(spec['target_page'],1,19999),'无效的切页编号')
        action={'$type':SWITCH,'PromptNoPerm':False,'PermRange':0,'Action':2,'WinNo':spec['target_page'],
                'PswUsed':False,'Func':4,'Name':'SwitchScreen'}
        p.update(Txt=local_text([text(spec['text'])]*2),Csses=[style(),style()],Keys=[empty_key(),empty_key()],
                 PressStates=[action],ReleaseStates=[],OperationMode=0,IsShow=False,IsMultiShow=False,
                 ShowInfo=dict(CtrlName=None,WinNo=0,StatusVar=null_var(),Logic=1,Flash=0,Speed=-1.0),
                 KeyRes=dict(BindingKey=-1,CombineUsed=False,CombineKey=-1),SoundRes=empty_key(),SoundPath='',
                 MultiShowInfo=dict(CtrlName=None,WinNo=0,DataVarType=0,BitNum=3,Decimals=-1,
                                    ReadVarRefs=[null_var() for _ in range(4)],WordType=13,StatusCnt=3,
                                    StateConds=[condition(i) for i in range(3)],ErrState=condition(3),
                                    InputErr=0,ErrNoticeVarRef=null_var()))
    return shape
