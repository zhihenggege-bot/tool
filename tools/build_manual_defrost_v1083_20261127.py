"""Narrow byte-preserving330 manual defrost interface fix, PRODUCTION only."""
import json,shutil,difflib
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory
from deploy_production_v1064_v1246_20261118 import sha

R=b.ROOT;OLD=R/'.codex-tmp/normal_poll_v1082_20261126/PRODUCTION'
OUT=R/'.codex-tmp/manual_defrost_v1083_20261127';DAY=R/'测试证据/手动化霜命令修复_V1083_20261127'


def prepare():
    assert inventory()==json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    OUT.mkdir();DAY.mkdir(exist_ok=True);updates={}
    def rep(path,a,z):
        raw=updates.get(path,(R/path).read_bytes());nl=b'\r\n' if b'\r\n' in raw else b'\n'
        a=a.encode('ascii').replace(b'\n',nl);z=z.encode('ascii').replace(b'\n',nl)
        assert raw.count(a)==1,(path,a[:140]);updates[path]=raw.replace(a,z)
    h='PSC330RK-V10-内机/User/UserHead/User.h';m='PSC330RK-V10-内机/User/modbus/modbus.c';p='PSC330RK-V10-内机/User/UserSrc/modulecontrol.c'
    rep(h,'#define PSC330_VERSION_MINOR        82','#define PSC330_VERSION_MINOR        83')
    rep(h,'#define PSC330_VERSION_DAY          26','#define PSC330_VERSION_DAY          27')
    rep(h,'#define SharedSyncEnableAddr\t1319', '''/* V10.83: runtime pulse commands, unit1..4, two circuits each.
   0=no operation,1=enter from heating feedback,2=exit active defrost group.
   Command clear/RTU ACK is not proof of actual output; check phase mirrors. */
#define PSC316_MANUAL_DEFROST_BASE 1323
#define PSC316_MANUAL_DEFROST_END  1331
unsigned char PSC316ManualDefrostCanWrite(unsigned short addr,int16_t value);
#define SharedSyncEnableAddr\t1319''')
    rep(m,'    if(addr==1412 || addr==1413)return 0;', '''    if(addr>=PSC316_MANUAL_DEFROST_BASE && addr<PSC316_MANUAL_DEFROST_END)
        return PSC316ManualDefrostCanWrite(addr,value);
    if(addr==1412 || addr==1413)return 0;''')
    rep(p,'static uint8_t PSC316SetValid[PSC316_HMI_UNIT_NUM];', '''static uint8_t PSC316SetValid[PSC316_HMI_UNIT_NUM];
/* New HMI commands use the existing HandDef frame, but retain their own
   bounded pending copy until matching ACK or observed state transition.
   Legacy572/573 behavior and ordinary/automatic traffic stay unchanged. */
static uint8_t PSC316ManualPending[4][2];
static uint64_t PSC316ManualTick[4][2];
static uint16_t PSC316ManualGeneration[4];
static uint16_t PSC316ManualBusGeneration;
static uint8_t PSC316ManualBusValue[2];
static uint64_t PSC316ManualStatusTick[4];
static unsigned char PSC316ManualAllowed(uint8_t unit,uint8_t comp,int16_t value)
{
    uint8_t k=unit-1;
    if(unit<1 || unit>4 || unit>=ModuleNumSet || comp>1 || HandDebug || ModUrgencyStop ||
       UnitCommErr[unit] || !PSC316SetValid[k] || !PSC316StatusValid[k] ||
       !PSC316UnitLastRespTick[k] || Systick_1ms-PSC316UnitLastRespTick[k]>=3000U ||
       !PSC316ManualStatusTick[k] || Systick_1ms-PSC316ManualStatusTick[k]>=5000U ||
       UserWorkModeSetTEMP!=MODE_HEAT)return 0;
    if(value==2)return (UnitReadStatus[unit].CompStatus[0]==4 ||
                       UnitReadStatus[unit].CompStatus[1]==4) ? 1:0;
    if(value!=1 || SysStep!=2 || !Parameter[CompUse+2*k+comp] ||
       PSC316SetMirror[k][2] || PSC316SetMirror[k][3+comp])return 0;
    return UnitReadStatus[unit].CompStatus[comp]==3 ? 1:0;
}
unsigned char PSC316ManualDefrostCanWrite(unsigned short addr,int16_t value)
{
    uint8_t n;
    if(addr<PSC316_MANUAL_DEFROST_BASE || addr>=PSC316_MANUAL_DEFROST_END)return 0;
    if(value==0)return 1;
    n=(uint8_t)(addr-PSC316_MANUAL_DEFROST_BASE);
    return PSC316ManualAllowed(n/2+1,n%2,value);
}
static void PSC316ManualDefrostTask(void)
{
    uint8_t k,c,j;int16_t command;
    for(k=0;k<4;k++)for(c=0;c<2;c++)
    {
        command=Parameter[PSC316_MANUAL_DEFROST_BASE+2*k+c];
        Parameter[PSC316_MANUAL_DEFROST_BASE+2*k+c]=0;
        if(command && PSC316ManualAllowed(k+1,c,command))
        {
            PSC316ManualGeneration[k]++;
            if(command==1)
            {PSC316ManualPending[k][c]=1;PSC316ManualTick[k][c]=Systick_1ms;}
            else for(j=0;j<2;j++)
            {
                /* An exit word means the active GROUP, including both
                   healthy participants. Never manufacture an idle request. */
                if(UnitReadStatus[k+1].CompStatus[j]==4)
                {PSC316ManualPending[k][j]=2;PSC316ManualTick[k][j]=Systick_1ms;}
                else PSC316ManualPending[k][j]=0;
            }
        }
    }
    for(k=0;k<4;k++)for(c=0;c<2;c++)
    {
        command=PSC316ManualPending[k][c];
        if(command && (Systick_1ms-PSC316ManualTick[k][c]>=10000U ||
           !PSC316ManualAllowed(k+1,c,command) ||
           (command==2 && UnitReadStatus[k+1].CompStatus[c]!=4)))
            PSC316ManualPending[k][c]=0;
    }
}''')
    rep(p,'    PSC316BusTick=Systick_1ms;', '''    PSC316ManualBusGeneration=0;
    PSC316ManualBusValue[0]=PSC316ManualBusValue[1]=0;
    if(fn==16 && unit>=1 && unit<=4 && PSC316BusAddress==PLCctrlPara && PSC316BusCount>=12)
    {
        uint8_t c;
        PSC316ManualBusGeneration=PSC316ManualGeneration[unit-1];
        for(c=0;c<2;c++)
            if(PSC316ManualPending[unit-1][c] &&
               (((uint16_t)ucUart5Buff[27+2*c]<<8)|ucUart5Buff[28+2*c])==PSC316ManualPending[unit-1][c])
                PSC316ManualBusValue[c]=PSC316ManualPending[unit-1][c];
    }
    PSC316BusTick=Systick_1ms;''')
    rep(p,'            PSC316LastReadAddr[PSC316BusUnit-1]=PSC316BusAddress;', '''        {
            PSC316LastReadAddr[PSC316BusUnit-1]=PSC316BusAddress;
            if(PSC316BusAddress==1420)PSC316ManualStatusTick[PSC316BusUnit-1]=Systick_1ms;
        }''')
    rep(p,'            PSC316CtrlShadowValid[PSC316BusUnit-1]=1;', '''            uint8_t c;
            PSC316CtrlShadowValid[PSC316BusUnit-1]=1;
            if(PSC316ManualBusGeneration==PSC316ManualGeneration[PSC316BusUnit-1])
                for(c=0;c<2;c++)
                    if(PSC316ManualBusValue[c] && PSC316ManualPending[PSC316BusUnit-1][c]==PSC316ManualBusValue[c])
                        PSC316ManualPending[PSC316BusUnit-1][c]=0;''')
    rep(p,'\tif(BoardAddressSet>0)return;\n    if(!PSC316BusMaySend())return;', '\tif(BoardAddressSet>0)return;\n    PSC316ManualDefrostTask();\n    if(!PSC316BusMaySend())return;')
    rep(p,'\t\t\tModComp2DefrostFlag = UnitWriteStatus[ModuleNum].HandDef[1];', '''\t\t\tModComp2DefrostFlag = UnitWriteStatus[ModuleNum].HandDef[1];
            if(PSC316ManualPending[ModuleNum-1][0])ModComp1DefrostFlag=PSC316ManualPending[ModuleNum-1][0];
            if(PSC316ManualPending[ModuleNum-1][1])ModComp2DefrostFlag=PSC316ManualPending[ModuleNum-1][1];''')
    rep(p,'\t\t\tif(ModeNumDisp == ModuleNum)', '\t\t\tif(ModeNumDisp == ModuleNum || PSC316ManualPending[ModuleNum-1][0] || PSC316ManualPending[ModuleNum-1][1])')
    diffs=[]
    for name,after in updates.items():
        before=(R/name).read_bytes();dest=OUT/'source_backup'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(before);(R/name).write_bytes(after)
        diffs.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.82',tofile=name+' V10.83'))
    (DAY/'source_changes.diff').write_text(''.join(diffs).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT;art=b.build(*b.PROJECTS[0][:-1],'10.83',False,incremental=True)
    for ext in ('hex','axf'):
        name=f'PSC316_V12.58_PRODUCTION.{ext}';shutil.copy2(OLD/name,OUT/'PRODUCTION'/name);art[name]=sha(OUT/'PRODUCTION'/name)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.83','316':'12.58'},source_inventory=inventory(),artifacts=art,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('V10.83 BUILD PASS',flush=True)


if __name__=='__main__':main()
