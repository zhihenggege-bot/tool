"""Cabinet-only command/readback/normal-poll service; keep automatic traffic."""
import difflib
import json
import shutil
import build_timing_profiles as b
from build_factory_io34_20261126 import R,OUT,DAY,inventory

HELPER='''/* Cabinet-only round: write command, read actual IO, then one normal
   scheduler turn. Normal operation never enters this path. The316 10s
   link lease and300s session stay unchanged. Readback is not command echo. */
static unsigned char PSC316FactoryIOSend(void)
{
    static uint8_t wasEnabled=0, unit=1, phase=0, releaseLeft=0;
    uint8_t enabled=(HandDebug==1 && SysStep==0), count, i;
    uint16_t base;
    int16_t values[10]={0};
    count=(ModuleNumSet>1) ? ModuleNumSet-1 : 0;
    if(count>PSC316_HMI_UNIT_NUM)count=PSC316_HMI_UNIT_NUM;
    if(enabled && !wasEnabled){unit=1;phase=0;releaseLeft=0;}
    if(!enabled && wasEnabled){unit=1;phase=0;releaseLeft=PSC316_HMI_UNIT_NUM;}
    wasEnabled=enabled;
    if(!enabled && !releaseLeft)return 0;
    if(enabled && !count)return 0;
    if(enabled && unit>count)unit=1;
    if(phase==2)
    {
        phase=0;unit++;
        if(enabled){if(unit>count)unit=1;}
        else releaseLeft--;
        return 0;
    }
    UART5Init(PSC316_BUS_BAUD);
    ucUart5ReceLen=0; ucUart5ReceTimeOut=0;
    if(phase==1)
    {
        PSC316Gateway_BuildReadFrame(unit,1470,1);
        phase=2;return 1;
    }
    base=(unit==1) ? HandD+2 : (unit==2) ? 1310 :
        (unit==3) ? PSC316_DEBUG_UNIT3_BASE : PSC316_DEBUG_UNIT4_BASE;
    values[0]=enabled;
    for(i=0;i<8;i++)values[2+i]=enabled ? Parameter[base+i] : 0;
    PSC316Gateway_BuildWriteBlockFrame(unit,HandD,10,values);
    phase=enabled ? 1 : 2;
    return 1;
}
'''

def main():
    backup=OUT/'refresh2_build';assert not backup.exists();backup.mkdir()
    shutil.copytree(OUT/'PRODUCTION',backup/'PRODUCTION');shutil.copy2(OUT/'source_after.json',backup/'source_after.json')
    shutil.copy2(DAY/'ARM_regression.json',DAY/'ARM_refresh2_build.json')
    p=R/'PSC330RK-V10-内机/User/UserSrc/modulecontrol.c';raw=p.read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n'
    start=raw.index(b'/* Cabinet-only priority refresh:');end=raw.index(b'void ModuleSendData(void)',start)
    after=raw[:start]+HELPER.encode('ascii').replace(b'\n',nl)+nl+raw[end:]
    marker=b'\t\tPSC316Gateway_StoreBlock(ucUart5Buff[0], PSC316LastReadAddr[ucUart5Buff[0]-1], 1);'
    assert after.count(marker)==1
    after=after.replace(marker,marker+nl+b'        if(PSC316LastReadAddr[ucUart5Buff[0]-1]==1470)'+nl+b'            UnitReadStatus[ucUart5Buff[0]].InStatus1=(ucUart5Buff[3]<<8)|ucUart5Buff[4];')
    p.write_bytes(after)
    (DAY/'fast_readback_fix.diff').write_text(''.join(difflib.unified_diff(raw.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile='before fast IO readback',tofile='after fast IO readback')).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    b.OUT=OUT;art=b.build(*b.PROJECTS[0][:-1],'10.79',False,incremental=True)
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));m['artifacts'].update(art);m.update(source_inventory=inventory(),flashed=False,hardware_tested=False,revision='factory-readback3')
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
    print('FAST IO READBACK BUILD PASS',flush=True)

if __name__=='__main__':main()
