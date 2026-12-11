"""Preserve first failed pressure case; bound priority and refresh prerequisites."""
import difflib
import json
import shutil
from build_normal_poll_v1082_20261126 import R,OUT,DAY,inventory

def main():
    src=R/'PSC330RK-V10-内机/User/UserSrc/modulecontrol.c'
    raw=src.read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n'
    def rep(a,z):
        nonlocal raw
        a=a.encode('ascii').replace(b'\n',nl);z=z.encode('ascii').replace(b'\n',nl)
        assert raw.count(a)==1,(a,raw.count(a));raw=raw.replace(a,z)
    shutil.copy2(DAY/'ARM_regression.json',DAY/'ARM_regression_attempt1_failed.json')
    shutil.copy2(DAY/'source_changes.diff',DAY/'source_changes_attempt1.diff')
    (OUT/'modulecontrol_attempt1.c').write_bytes(raw)
    rep('static uint32_t PSC316TxSerial=0;',
'''static uint32_t PSC316TxSerial=0;
static uint64_t PSC316NormalControlAt[4]={0},PSC316NormalStatusAt[4]={0};
static uint64_t PSC316NormalAmbientAt[4]={0},PSC316NormalWaitAt[4]={0};''')
    rep('uint64_t age,best=499U;','uint64_t age,best=999U;')
    rep('        if(!HandDebug && !FIOTxKind)PSC316NormalProbeAt[unit-1]=Systick_1ms;',
'''        if(!HandDebug && !FIOTxKind)
        {
            uint16_t addr=((uint16_t)ucUart5Buff[2]<<8)|ucUart5Buff[3];
            PSC316NormalProbeAt[unit-1]=Systick_1ms;
            if(fn==3 && addr==1420)PSC316NormalStatusAt[unit-1]=Systick_1ms;
            if(fn==3 && addr==PSC_TIMING_RECOVERY_ADDR)PSC316NormalAmbientAt[unit-1]=Systick_1ms;
            if(fn==3 && addr==207)PSC316NormalWaitAt[unit-1]=Systick_1ms;
        }''')
    rep('    uint8_t normalResume=0,normalPriority,pollSteps=0;',
'''    static uint8_t normalPreempted=0;
    uint8_t normalResume=0,normalPriority,pollSteps=0,normalPhase=255;''')
    rep('    normalPriority=PSC316NormalPriorityUnit();\n    if(normalPriority && normalPriority!=ModuleNum)\n    {normalResume=ModuleNum;ModuleNum=normalPriority;}',
'''    /* At most one online preemption per ordinary turn: broadcasts, jobs and
       missing-unit discovery must keep progressing even with slow replies. */
    if(normalPreempted){normalPriority=0;normalPreempted=0;}
    else normalPriority=PSC316NormalPriorityUnit();
    if(normalPriority && normalPriority!=ModuleNum)
    {normalResume=ModuleNum;ModuleNum=normalPriority;normalPreempted=1;}''')
    rep('    if(ModuleNum>=1 && ModuleNum<=PSC316_HMI_UNIT_NUM &&\n       !PSC316NormalProbeDue(ModuleNum))',
'''    if(ModuleNum>=1 && ModuleNum<ModuleNumSet && ModuleNum<=PSC316_HMI_UNIT_NUM &&
       !PSC316NormalProbeDue(ModuleNum))''')
    rep('PSC316NormalPollStep:\n        serialBefore=PSC316TxSerial;',
'''        if(!HandDebug && ModuleNum>=1 && ModuleNum<=4 &&
           PSC316SetValid[ModuleNum-1] && !PSC316ResetPending(ModuleNum) &&
           PSC316UnitLastRespTick[ModuleNum-1] &&
           Systick_1ms-PSC316UnitLastRespTick[ModuleNum-1]<3000U)
        {
            /* Keep real status and startup setting readbacks fresh without
               restarting the auxiliary state machine or discarding its job. */
            if(Systick_1ms-PSC316NormalStatusAt[ModuleNum-1]>=1500U)
            {PSC316Gateway_BuildReadFrame(ModuleNum,PSC316_STATUS_BASE,40);goto PSC316ModulePollDone;}
            if(Systick_1ms-PSC316NormalAmbientAt[ModuleNum-1]>=5000U)
            {PSC316Gateway_BuildReadFrame(ModuleNum,PSC_TIMING_RECOVERY_ADDR,1);goto PSC316ModulePollDone;}
            if(Systick_1ms-PSC316NormalWaitAt[ModuleNum-1]>=5000U)
            {PSC316Gateway_BuildReadFrame(ModuleNum,207,1);goto PSC316ModulePollDone;}
            if(Systick_1ms-PSC316NormalControlAt[ModuleNum-1]>=1500U && SendParaAddr3[ModuleNum]!=0)
            {normalPhase=SendParaAddr3[ModuleNum];SendParaAddr3[ModuleNum]=0;}
        }
PSC316NormalPollStep:
        serialBefore=PSC316TxSerial;''')
    rep('\t\t\tuint8_t changed;\n\t\t\tif((UnitWriteStatus',
'''\t\t\tuint8_t changed;
            if(!HandDebug)PSC316NormalControlAt[ModuleNum-1]=Systick_1ms;
\t\t\tif((UnitWriteStatus''')
    rep('        if(!HandDebug && ModuleNum>=1 && ModuleNum<=PSC316_HMI_UNIT_NUM &&\n           serialBefore==PSC316TxSerial',
'''        if(!HandDebug && ModuleNum>=1 && ModuleNum<ModuleNumSet && ModuleNum<=PSC316_HMI_UNIT_NUM &&
           serialBefore==PSC316TxSerial''')
    rep('PSC316ModulePollDone:\n\tif(ModuleNum < ModuleNumSet)',
'''PSC316ModulePollDone:
    if(normalPhase!=255)SendParaAddr3[ModuleNum]=normalPhase;
\tif(ModuleNum < ModuleNumSet)''')
    src.write_bytes(raw)
    diff=[]
    for name in ('PSC330RK-V10-内机/User/UserHead/User.h','PSC330RK-V10-内机/User/UserSrc/modulecontrol.c'):
        before=(OUT/'source_backup'/name).read_bytes();after=(R/name).read_bytes()
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.81',tofile=name+' V10.82'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')

if __name__=='__main__':main()
