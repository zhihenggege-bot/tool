"""V10.82: online-first normal polls, bounded absent probes and no empty turns."""
import difflib
import json
import shutil
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory
from deploy_production_v1064_v1246_20261118 import sha

R=b.ROOT
OUT=R/'.codex-tmp/normal_poll_v1082_20261126'
OLD=R/'.codex-tmp/valveboard_gate_v1081_20261126/PRODUCTION'
DAY=R/'测试证据/正常轮询修复_V1082_20261126'

def prepare():
    old=json.loads((OLD/'manifest.json').read_text('utf8'))
    assert old['source_inventory']==inventory()
    OUT.mkdir(exist_ok=True);DAY.mkdir(parents=True,exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    updates={}
    def rep(path,a,z):
        raw=updates.get(path,(R/path).read_bytes())
        nl=b'\r\n' if b'\r\n' in raw else b'\n'
        a=a.encode('ascii').replace(b'\n',nl);z=z.encode('ascii').replace(b'\n',nl)
        assert raw.count(a)==1,(path,a)
        updates[path]=raw.replace(a,z)
    h='PSC330RK-V10-内机/User/UserHead/User.h'
    p='PSC330RK-V10-内机/User/UserSrc/modulecontrol.c'
    rep(h,'#define PSC330_VERSION_MINOR        81','#define PSC330_VERSION_MINOR        82')
    rep(p,'static void PSC316Gateway_NoteResponse(uint8_t unitNo);',
'''static void PSC316Gateway_NoteResponse(uint8_t unitNo);
/* V10.82: only normal transport scheduling changes. Actual communication
   loss still invalidates settings and resets the minimum-stop observation. */
static uint64_t PSC316NormalProbeAt[PSC316_HMI_UNIT_NUM]={0,0,0,0};
static uint32_t PSC316TxSerial=0;
static unsigned char PSC316NormalProbeDue(uint8_t unit)
{
    uint8_t i=unit-1;
    if(HandDebug || unit<1 || unit>PSC316_HMI_UNIT_NUM)return 1;
    if(PSC316UnitLastRespTick[i] && Systick_1ms-PSC316UnitLastRespTick[i]<3000U)return 1;
    return (!PSC316NormalProbeAt[i] || Systick_1ms-PSC316NormalProbeAt[i]>=5000U) ? 1:0;
}
static uint8_t PSC316NormalPriorityUnit(void)
{
    uint8_t u,pick=0;
    uint64_t age,best=499U;
    if(HandDebug)return 0;
    for(u=1;u<=PSC316_HMI_UNIT_NUM && u<ModuleNumSet;u++)
    {
        if(!PSC316UnitLastRespTick[u-1])continue;
        age=Systick_1ms-PSC316UnitLastRespTick[u-1];
        if(age<3000U && age>best){pick=u;best=age;}
    }
    return pick;
}''')
    rep(p,'    if(unit==0 || unit>=254 || (fn!=3 && fn!=6 && fn!=16))return;',
'''    PSC316TxSerial++;
    if(unit==0 || unit>=254 || (fn!=3 && fn!=6 && fn!=16))return;''')
    rep(p,'    if(unit>=1 && unit<=4)FIOProbeAt[unit-1]=Systick_1ms;',
'''    if(unit>=1 && unit<=4)
    {
        FIOProbeAt[unit-1]=Systick_1ms;
        if(!HandDebug && !FIOTxKind)PSC316NormalProbeAt[unit-1]=Systick_1ms;
    }''')
    rep(p,'\tunsigned char SyncEEVParameters=0;',
'''\tunsigned char SyncEEVParameters=0;
    uint8_t normalResume=0,normalPriority,pollSteps=0;
    uint32_t serialBefore;''')
    rep(p,'    if(PSC316FactoryIOSend())return;',
'''    if(PSC316FactoryIOSend())return;
    normalPriority=PSC316NormalPriorityUnit();
    if(normalPriority && normalPriority!=ModuleNum)
    {normalResume=ModuleNum;ModuleNum=normalPriority;}''')
    rep(p,'        ModuleNum=1;\n        return;\n    }\n\t/************************************************/',
'''        ModuleNum=1;
        return;
    }
    if(ModuleNum>=1 && ModuleNum<=PSC316_HMI_UNIT_NUM &&
       !PSC316NormalProbeDue(ModuleNum))goto PSC316ModulePollDone;
\t/************************************************/''')
    rep(p,'\t\tucUart5Buff[0]   = DebugTarget ? DebugTarget : 254;',
'''        if(DebugTarget && !PSC316NormalProbeDue(DebugTarget))goto PSC316ModulePollDone;
\t\tucUart5Buff[0]   = DebugTarget ? DebugTarget : 254;''')
    rep(p,'\t\tif((ModuleNum>=1)&&(ModuleNum<=4)\n\t\t\t&&(SendParaAddr3[ModuleNum]!=7)',
'''PSC316NormalPollStep:
        serialBefore=PSC316TxSerial;
\t\tif((ModuleNum>=1)&&(ModuleNum<=4)
\t\t\t&&(SendParaAddr3[ModuleNum]!=7)''')
    rep(p,'\t\tif((ModuleNum>=1)&&(ModuleNum<=PSC316_HMI_UNIT_NUM)\n            &&!PSC316ResetPending(ModuleNum)\n\t\t\t&&PSC316VersionRequestPending[ModuleNum-1])',
'''        if(!HandDebug && ModuleNum>=1 && ModuleNum<=PSC316_HMI_UNIT_NUM &&
           !PSC316ResetPending(ModuleNum) && !PSC316SetValid[ModuleNum-1] &&
           PSC316UnitLastRespTick[ModuleNum-1] &&
           Systick_1ms-PSC316UnitLastRespTick[ModuleNum-1]<3000U)
        {
            /* Returning units need fresh settings before optional version reads. */
            PSC316Gateway_BuildReadFrame(ModuleNum,PSC316_SET_BASE,PSC316_SET_NUM);
        }
\t\telse if((ModuleNum>=1)&&(ModuleNum<=PSC316_HMI_UNIT_NUM)
            &&!PSC316ResetPending(ModuleNum)
\t\t\t&&PSC316VersionRequestPending[ModuleNum-1])''')
    rep(p,'\nPSC316ModulePollDone:',
'''
        /* A skipped auxiliary phase or an unchanged control is not a bus turn.
           Continue this unit's state machine until one actual frame is sent. */
        if(!HandDebug && ModuleNum>=1 && ModuleNum<=PSC316_HMI_UNIT_NUM &&
           serialBefore==PSC316TxSerial && ++pollSteps<24U)goto PSC316NormalPollStep;

PSC316ModulePollDone:''')
    rep(p,'\tif(ModuleNum >= ModuleNumSet+1){ModuleNum=1;}',
'''    if(normalResume){ModuleNum=normalResume;return;}
\tif(ModuleNum >= ModuleNumSet+1){ModuleNum=1;}''')
    diff=[]
    for name,after in updates.items():
        before=(R/name).read_bytes();dest=OUT/'source_backup'/name
        dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(before)
        (R/name).write_bytes(after)
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.81',tofile=name+' V10.82'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')

def main():
    if not (OUT/'source_after.json').exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT;art=b.build(*b.PROJECTS[0][:-1],'10.82',False,incremental=True)
    for ext in ('hex','axf'):
        name=f'PSC316_V12.58_PRODUCTION.{ext}'
        shutil.copy2(OLD/name,OUT/'PRODUCTION'/name);art[name]=sha(OUT/'PRODUCTION'/name)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.82','316':'12.58'},source_inventory=inventory(),artifacts=art,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('V10.82 BUILD PASS',flush=True)

if __name__=='__main__':main()
