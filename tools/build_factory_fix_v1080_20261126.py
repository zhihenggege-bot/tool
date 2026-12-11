"""V10.80: bounded factoryservice, latched perstation release, explicitIOvalidity."""
import difflib
import hashlib
import json
import shutil
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory

R=b.ROOT;OUT=R/'.codex-tmp/factory_fix_v1080_20261126';DAY=R/'测试证据/点检通讯及重入修复_V1080_20261126'
OLD=R/'.codex-tmp/factory_io34_v1079_20261126/PRODUCTION'

STATE='''/* V10.80 factory transport state. Never changes automatic control. */
static uint8_t FIOOwned=0,FIOGateSeen=0,FIOCursor=0;
static uint8_t FIOReleaseNeeded[4]={0},FIOReleaseAck[4]={0},FIOReadPending[4]={0};
static uint64_t FIONextAt[4]={0},FIOProbeAt[4]={0};
static uint32_t FIOGeneration=0,FIOTxGeneration=0;
static uint8_t FIOSendingKind=0,FIOTxKind=0;
static uint8_t PSC316IOValid[4]={0};
static uint64_t PSC316IOTick[4]={0};
void PSC316InvalidateIO(uint8_t unit)
{
    if(unit>=1 && unit<=4)PSC316IOValid[unit-1]=0;
}
static void FIORequireRelease(void)
{
    uint8_t i;
    FIOOwned=1;FIOGeneration++;
    for(i=0;i<4;i++)
    {
        FIOReleaseNeeded[i]=1;FIOReleaseAck[i]=0;FIOReadPending[i]=0;
        FIONextAt[i]=0;
    }
}
void PSC316FactoryIOGateWritten(void)
{
    uint8_t enabled=(HandDebug==1 && SysStep==0);
    if(enabled!=FIOGateSeen)
    {
        /* A zero edge must survive an immediate HMI one edge. */
        if(!enabled || !FIOOwned)FIORequireRelease();
        FIOGateSeen=enabled;
    }
}
static void FIOResponse(unsigned char good)
{
    uint8_t i;
    if(!FIOTxKind || PSC316BusUnit<1 || PSC316BusUnit>4)return;
    i=PSC316BusUnit-1;
    if(FIOTxGeneration!=FIOGeneration){FIOTxKind=0;return;}
    if(good)
    {
        if(FIOTxKind==1)FIOReleaseAck[i]=1;
        else if(FIOTxKind==2)
        {
            if(ucUart5Buff[3]==0 && ucUart5Buff[4]==0)
            {FIOReleaseNeeded[i]=0;FIOReleaseAck[i]=0;}
            else FIOReleaseAck[i]=0;
        }
        else if(FIOTxKind==3)FIOReadPending[i]=1;
        else if(FIOTxKind==4)FIOReadPending[i]=0;
        FIONextAt[i]=(FIOTxKind==4) ? Systick_1ms+500U : 0;
    }
    else
    {
        if(FIOTxKind<=2)FIOReleaseAck[i]=0;
        FIOReadPending[i]=0;
        FIONextAt[i]=Systick_1ms+5000U;
        PSC316IOValid[i]=0;
    }
    FIOTxKind=0;
}
'''

SERVICE='''/* At most one RTU request is outstanding. Refresh live units before
   spending another timeout on absent ones. A missing unit retries at5s.
   Release write+ACK+zero readback is perunit and cannot be cancelled by1. */
static unsigned char PSC316FactoryIOSend(void)
{
    uint8_t enabled=(HandDebug==1 && SysStep==0),count,i,k,pick=255,live;
    uint8_t pending=0;
    uint64_t best=0,age;
    uint16_t base;
    int16_t values[10]={0};
    PSC316FactoryIOGateWritten();
    if(!FIOOwned)return 0;
    count=(ModuleNumSet>1) ? ModuleNumSet-1 : 0;
    if(count>4)count=4;
    for(i=0;i<4;i++)
        if(FIOReleaseNeeded[i] && PSC316UnitLastRespTick[i] &&
           Systick_1ms-PSC316UnitLastRespTick[i]<3000U)pending=1;
    /* Offline exits stay latched, but must not own normal scheduling forever. */
    if(!enabled && !pending){FIOOwned=0;return 0;}
    /* Live unit overdue for500ms service gets priority over any missingprobe. */
    for(k=0;k<4;k++)
    {
        i=(FIOCursor+k)&3;
        if(!(FIOReleaseNeeded[i] || (enabled && i<count)))continue;
        live=PSC316UnitLastRespTick[i] && Systick_1ms-PSC316UnitLastRespTick[i]<3000U;
        age=Systick_1ms-PSC316UnitLastRespTick[i];
        if(live && Systick_1ms>=FIONextAt[i] && (pick==255 || age>best))
        {pick=i;best=age;}
    }
    if(pick==255 && enabled)
    {
        for(k=0;k<4;k++)
        {
            i=(FIOCursor+k)&3;
            if(!(FIOReleaseNeeded[i] || (enabled && i<count)))continue;
            if(Systick_1ms>=FIONextAt[i] &&
               (!FIOProbeAt[i] || Systick_1ms-FIOProbeAt[i]>=5000U))
            {pick=i;break;}
        }
    }
    if(pick==255)return 0;
    i=pick;FIOCursor=(i+1)&3;
    UART5Init(PSC316_BUS_BAUD);ucUart5ReceLen=0;ucUart5ReceTimeOut=0;
    if(FIOReleaseNeeded[i])
    {
        if(FIOReleaseAck[i])
        {FIOSendingKind=2;PSC316Gateway_BuildReadFrame(i+1,HandD,1);}
        else
        {FIOSendingKind=1;PSC316Gateway_BuildWriteBlockFrame(i+1,HandD,10,values);}
    }
    else if(FIOReadPending[i])
    {FIOSendingKind=4;PSC316Gateway_BuildReadFrame(i+1,1470,1);}
    else
    {
        base=(i==0) ? HandD+2 : (i==1) ? 1310 :
            (i==2) ? PSC316_DEBUG_UNIT3_BASE : PSC316_DEBUG_UNIT4_BASE;
        values[0]=enabled;
        for(k=0;k<8;k++)values[2+k]=enabled ? Parameter[base+k] : 0;
        FIOSendingKind=3;PSC316Gateway_BuildWriteBlockFrame(i+1,HandD,10,values);
    }
    return 1;
}
'''

def prepare():
    OUT.mkdir();DAY.mkdir(parents=True,exist_ok=True)
    original=inventory();(OUT/'source_before.json').write_text(json.dumps(original,indent=2),'utf8')
    updates={}
    def rep(path,a,z,count=1):
        raw=updates.get(path,(R/path).read_bytes());nl=b'\r\n' if b'\r\n' in raw else b'\n'
        aa=a.encode('ascii').replace(b'\n',nl);zz=z.encode('ascii').replace(b'\n',nl)
        assert raw.count(aa)==count,(path,a,raw.count(aa));updates[path]=raw.replace(aa,zz)
    h='PSC330RK-V10-内机/User/UserHead/User.h'
    rep(h,'ParameterSize         2908','ParameterSize         2912')
    rep(h,'#define PSC330_VERSION_MINOR        79','#define PSC330_VERSION_MINOR        80')
    rep(h,'void PSC316Gateway_NoteTransmit(void);','void PSC316Gateway_NoteTransmit(void);\nvoid PSC316FactoryIOGateWritten(void);\nvoid PSC316InvalidateIO(uint8_t unit);')
    rep(h,'#define PSC316_DEBUG_EXT_END    2908 /* exclusive */','#define PSC316_DEBUG_EXT_END    2908 /* exclusive */\n#define PSC316_IO_VALID_BASE 2908 /* four RO valid flags;1=fresh verified IO */')
    p='PSC330RK-V10-内机/User/UserSrc/modulecontrol.c'
    rep(p,'static void PSC316Gateway_NoteResponse(uint8_t unitNo)\n{',STATE+'\nstatic void PSC316Gateway_NoteResponse(uint8_t unitNo)\n{')
    rep(p,'        PSC316UnitLastRespTick[unitNo-1]=Systick_1ms;', '        PSC316UnitLastRespTick[unitNo-1]=Systick_1ms;\n        /* A returning station must finish its retained exit before reentry. */\n        if(FIOReleaseNeeded[unitNo-1])FIOOwned=1;')
    rep(p,'    PSC316BusUnit=unit;','    FIOTxKind=FIOSendingKind;FIOSendingKind=0;FIOTxGeneration=FIOGeneration;\n    if(unit>=1 && unit<=4)FIOProbeAt[unit-1]=Systick_1ms;\n    PSC316BusUnit=unit;')
    rep(p,'        PSC316BusActive=0;\n        PSC316BusDrainUntil=', '        FIOResponse(0);\n        PSC316BusActive=0;\n        PSC316BusDrainUntil=')
    rep(p,'    {if(len==5)PSC316BusActive=0;return 0;}','    {if(len==5){FIOResponse(0);PSC316BusActive=0;}return 0;}')
    rep(p,'    PSC316BusActive=0;\n    return 1;','    FIOResponse(1);\n    PSC316BusActive=0;\n    return 1;')
    raw=updates[p];nl=b'\r\n' if b'\r\n' in raw else b'\n';start=raw.index(b'/* Cabinet-only round:');end=raw.index(b'void ModuleSendData(void)',start)
    updates[p]=raw[:start]+SERVICE.encode('ascii').replace(b'\n',nl)+nl+raw[end:]
    # Legacy pointframes cannot bypass pending zero confirmation.
    rep(p,'if(j == 0)BroadcastValue = HandDebug;','if(j == 0)BroadcastValue = (HandDebug==1 &&\n                    (!FIOOwned || !FIOReleaseNeeded[DebugTarget-1])) ? 1 : 0;')
    rep(p,'\t\t\t\telse if(j == 1)BroadcastValue = 0;','\t\t\t\telse if(j == 1)BroadcastValue = 0;\n                else if(FIOOwned && FIOReleaseNeeded[DebugTarget-1])BroadcastValue=0;')
    # Do not spend repeated normalpoll timeouts on missing units duringfactory.
    rep(p,'\telse //', '\telse //',count=0) if False else None
    marker='\t\t//'+''
    rep(p,'\t\tif((ModuleNum>=1)&&(ModuleNum<=4)\n\t\t\t&&(SendParaAddr3[ModuleNum]!=7)',
        '        if(FIOOwned && HandDebug==1 && SysStep==0 && ModuleNum>=1 && ModuleNum<=4 &&\n'
        '           (!PSC316UnitLastRespTick[ModuleNum-1] ||\n'
        '            Systick_1ms-PSC316UnitLastRespTick[ModuleNum-1]>=3000U))\n'
        '        {goto PSC316ModulePollDone;}\n'
        '\t\tif((ModuleNum>=1)&&(ModuleNum<=4)\n\t\t\t&&(SendParaAddr3[ModuleNum]!=7)')
    rep(p,'\tif(ModuleNum < ModuleNumSet)', 'PSC316ModulePollDone:\n\tif(ModuleNum < ModuleNumSet)')
    rep(p,'\t\tParameter[base+46] =',
        '        Parameter[PSC316_IO_VALID_BASE+u]=((u+2)<=ModuleNumSet &&\n'
        '            !UnitCommErr[u+1] && PSC316IOValid[u] &&\n'
        '            Systick_1ms-PSC316IOTick[u]<3000U) ? 1 : 0;\n'
        '\t\tParameter[base+46] =')
    rep(p,'        if(PSC316LastReadAddr[ucUart5Buff[0]-1]==1470)\n            UnitReadStatus[ucUart5Buff[0]].InStatus1=(ucUart5Buff[3]<<8)|ucUart5Buff[4];',
        '        if(PSC316LastReadAddr[ucUart5Buff[0]-1]==1470)\n        {\n'
        '            UnitReadStatus[ucUart5Buff[0]].InStatus1=(ucUart5Buff[3]<<8)|ucUart5Buff[4];\n'
        '            PSC316IOValid[ucUart5Buff[0]-1]=1;PSC316IOTick[ucUart5Buff[0]-1]=Systick_1ms;\n        }')
    rep(p,'\t\tUnitReadStatus[ucUart5Buff[0]].InStatus1 =(ucUart5Buff[23]<<8)+ucUart5Buff[24];',
        '\t\tUnitReadStatus[ucUart5Buff[0]].InStatus1 =(ucUart5Buff[23]<<8)+ucUart5Buff[24];\n'
        '        PSC316IOValid[ucUart5Buff[0]-1]=1;PSC316IOTick[ucUart5Buff[0]-1]=Systick_1ms;')
    err='PSC330RK-V10-内机/User/UserSrc/ErrorCheck.c'
    rep(err,'\t\t\t\tUnitReadStatus[i].InStatus1=0;','                PSC316InvalidateIO(i);\n\t\t\t\tUnitReadStatus[i].InStatus1=0;')
    mod='PSC330RK-V10-内机/User/modbus/modbus.c'
    rep(mod,'\t\tParameter[Addr] = ModDat;','\t\tParameter[Addr] = ModDat;\n        if(Addr==HandD)PSC316FactoryIOGateWritten();',count=6)
    rep(mod,'\t\t\tParameter[Addr+i] = ModDat;','\t\t\tParameter[Addr+i] = ModDat;\n            if(Addr+i==HandD)PSC316FactoryIOGateWritten();',count=6)
    diff=[]
    for name,after in updates.items():
        before=(R/name).read_bytes();dest=OUT/'source_backup'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(before);(R/name).write_bytes(after)
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.79',tofile=name+' V10.80'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')

def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT;art=b.build(*b.PROJECTS[0][:-1],'10.80',False,incremental=True)
    for ext in ('hex','axf'):
        name=f'PSC316_V12.58_PRODUCTION.{ext}';shutil.copy2(OLD/name,OUT/'PRODUCTION'/name);art[name]=hashlib.sha256((OUT/'PRODUCTION'/name).read_bytes()).hexdigest()
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.80','316':'12.58'},source_inventory=inventory(),artifacts=art,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('V10.80 BUILD PASS',flush=True)

if __name__=='__main__':main()
