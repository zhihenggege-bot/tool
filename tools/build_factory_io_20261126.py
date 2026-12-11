"""Factory cabinet DO inspection; preserve source encodings and auto behavior."""
import difflib
import json
from pathlib import Path
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory

R=b.ROOT
OUT=R/'.codex-tmp/factory_io_v1078_v1258_20261126'
DAY=R/'测试证据/工厂IO点检_V1078_V1258_20261126'

FACTORY=r'''/* Factory cabinet inspection ONLY: all power loads must be disconnected.
   The master grants a stopped-unit session; no process fault is bypassed
   outside that explicit session. Repeated frames refresh the link lease,
   never the 300s session. Loss/expiry needs an explicit gate0 before rearm. */
static unsigned char FactoryIOActive=0, FactoryIOBlocked=0;
static uint64_t FactoryIOStartedAt=0, FactoryIOFrameAt=0;

static void OutdoorFactoryIOClear(void)
{
    unsigned int i;
    HandDebug=0;
    for(i=0;i<8;i++){Parameter[HandD+2+i]=0;output[i]=0;}
    DA0value=0; DA1value=0;
    DA0ValueDisp=0; DA1ValueDisp=0;
    FactoryIOActive=0;
}

void OutdoorFactoryIOFrameWritten(unsigned short addr,unsigned short count)
{
    unsigned long end=(unsigned long)addr+count;
    if(addr>=HandD+10 || end<=HandD)return;
    if(addr<=HandD && end>HandD)
    {
        if(HandDebug!=1)
        {
            if(FactoryIOActive || FactoryIOBlocked)OutdoorFactoryIOClear();
            FactoryIOBlocked=0;
            return;
        }
        if(!FactoryIOActive)
        {
            if(FactoryIOBlocked || Comp[0] || Comp[1] || Y00 || Y01)
            {
                FactoryIOBlocked=1;OutdoorFactoryIOClear();return;
            }
            FactoryIOActive=1;FactoryIOStartedAt=Systick_1ms;
        }
    }
    if(FactoryIOActive)FactoryIOFrameAt=Systick_1ms;
}

void HandDebugY02Ctrl(void)
{
    unsigned int i;
    if(HandDebug!=1)
    {
        if(FactoryIOActive)OutdoorFactoryIOClear();
        return;
    }
    if(!FactoryIOActive || Systick_1ms-FactoryIOStartedAt>=300000U ||
       Systick_1ms-FactoryIOFrameAt>=10000U)
    {
        FactoryIOBlocked=1;OutdoorFactoryIOClear();return;
    }
    for(i=0;i<8;i++)output[i]=(Parameter[HandD+2+i]==1) ? 1 : 0;
    /* No analog drive or automatic fan-speed command is granted by DO test. */
    DA0value=0; DA1value=0;
    DA0ValueDisp=0; DA1ValueDisp=0;
    /* Preserve electrical low/high contactor exclusion. High wins. All
       other physical relays remain individually inspectable, even unused. */
    if(OutdoorFanTypeSet==0 && Y07)Y02=0;
    if(OutdoorFanTypeSet==3 && Y07)Y03=0;
}
'''

def prepare():
    OUT.mkdir();DAY.mkdir(parents=True,exist_ok=True)
    before=inventory();(OUT/'source_before.json').write_text(json.dumps(before,indent=2),'utf8')
    updates={}
    def load(name):
        raw=(R/name).read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n'
        return raw,nl
    def replace(name,old,new):
        raw,nl=load(name) if name not in updates else (updates[name],b'\r\n' if b'\r\n' in updates[name] else b'\n')
        a=old.encode('ascii').replace(b'\n',nl);c=new.encode('ascii').replace(b'\n',nl)
        assert raw.count(a)==1,(name,old);updates[name]=raw.replace(a,c)
    outact='PSC316RK-V12-外机/WELLTHINKER/User/UserAction.c'
    raw,nl=load(outact);start=raw.index(b'void HandDebugY02Ctrl(void)');end=raw.index(b'//**************************************************************************',start)
    updates[outact]=raw[:start]+FACTORY.encode('ascii').replace(b'\n',nl)+nl+raw[end:]
    replace(outact,'\tunsigned char FanReady=0;\n\n\tif(OutdoorDisableSet',
        '\tunsigned char FanReady=0;\n\n    /* V12.58: explicit factory DO session owns final outputs only. */\n    if(HandDebug==1)\n    {\n        OutdoorFourWayHoldReset();\n        HandDebugY02Ctrl();\n        return;\n    }\n\n\tif(OutdoorDisableSet')
    oh='PSC316RK-V12-外机/WELLTHINKER/User/User.h'
    replace(oh,'#define PSC316_VERSION_MINOR 57','#define PSC316_VERSION_MINOR 58')
    replace(oh,'#define PSC316_VERSION_DAY 25','#define PSC316_VERSION_DAY 26')
    replace(oh,'void OutdoorProtectOutputLimit(void);','void OutdoorProtectOutputLimit(void);\nvoid OutdoorFactoryIOFrameWritten(unsigned short addr,unsigned short count);')
    om='PSC316RK-V12-外机/WELLTHINKER/modbus/modbus.c'
    replace(om,'\tOutdoorCompPrepareFrameWritten(Addr,Num);','\tOutdoorCompPrepareFrameWritten(Addr,Num);\n\tOutdoorFactoryIOFrameWritten(Addr,Num);')
    replace(om,'        if(a==1412 && (v<0 || v>3))return 0;',
        '        if(a>=1300 && a<=1309 && v!=0 && v!=1)return 0;\n        if(a==1412 && (v<0 || v>3))return 0;')
    ia='PSC330RK-V10-内机/User/UserSrc/UserAction.c'
    replace(ia,'\tif((HandDebug==1)&&(SysStep==0)&&(SysErrStatus==0)&&(SystemComunicateErr==0)&&(COMP1ComunicateErr==0)&&(COMP2ComunicateErr==0)&&(COMP3ComunicateErr==0)&&(COMP4ComunicateErr==0))',
        '\t/* Factory cabinet DO inspection: faults remain reported but are not\n\t   process interlocks here. Power loads MUST be disconnected. */\n\tif((HandDebug==1)&&(SysStep==0))')
    # Clear on loss of stopped-unit entry as well as after300s.
    pos=(R/ia).read_bytes().index(b'void HandDebugY02Ctrl(void)')
    raw=updates[ia];start=raw.index(b'void HandDebugY02Ctrl(void)');marker=b'\t\thandCount = 0;\r\n\t\tIndoorClearHandDebugOutputs();'
    if b'\r\n' not in raw:marker=marker.replace(b'\r\n',b'\n')
    tail=raw[start:];assert tail.count(marker)==1
    updates[ia]=raw[:start]+tail.replace(marker,marker.replace(b'\t\tIndoorClear',b'\t\tHandDebug = 0;'+(b'\r\n' if b'\r\n' in raw else b'\n')+b'\t\tIndoorClear'))
    iu='PSC330RK-V10-内机/User/UserSrc/user.c'
    raw,nl=load(iu);start=raw.index(b'void User(void)');chunk=raw[start:]
    # Give cabinet supply-fan relay the same final ownership as outdoorDOs.
    import re
    chunk,n=re.subn(rb'(\tHandDebugY02Ctrl\(\);[^\r\n]*)(\r?\n)(\tIndoorEnforceConfiguredOutputDisable\(\);)',rb'\3\2\1',chunk,count=1)
    assert n==1;updates[iu]=raw[:start]+chunk
    ih='PSC330RK-V10-内机/User/UserHead/User.h'
    replace(ih,'#define PSC330_VERSION_MINOR        77','#define PSC330_VERSION_MINOR        78')
    replace(ih,'#define PSC330_VERSION_DAY          25','#define PSC330_VERSION_DAY          26')
    diffs=[]
    for name,after in updates.items():
        raw=(R/name).read_bytes();backup=OUT/'source_backup'/name;backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(raw)
        (R/name).write_bytes(after)
        diffs.extend(difflib.unified_diff(raw.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' before',tofile=name+' after'))
    (DAY/'source_changes.diff').write_text(''.join(diffs).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')

def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT;artifacts={}
    for project,version in zip(b.PROJECTS,('10.78','12.58')):
        artifacts.update(b.build(*project[:-1],version,False,incremental=True))
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(versions={'330':'10.78','316':'12.58'},profile='PRODUCTION',source_inventory=inventory(),artifacts=artifacts,flashed=False,hardware_tested=False,scope='1300 factory cabinet DO inspection; disconnected power loads only; automatic control unchanged'),indent=2),'utf8')
    print('FACTORY IO PRODUCTION BUILD PASS',flush=True)

if __name__=='__main__':main()
