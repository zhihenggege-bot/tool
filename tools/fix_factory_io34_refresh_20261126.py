"""Keep four-unit factory sessions within the existing10s link lease."""
import difflib
import json
import shutil
import build_timing_profiles as b
from build_factory_io34_20261126 import R,OUT,DAY,inventory

HELPER='''/* Cabinet-only priority refresh: alternate with the existing scheduler so
   fault/status polls continue. Automatic operation never enters this path.
   The local316 10s link watchdog and 300s session are not extended. */
static unsigned char PSC316FactoryIOSend(void)
{
    static uint8_t wasEnabled=0, unit=1, normalTurn=0, releaseLeft=0;
    uint8_t enabled=(HandDebug==1 && SysStep==0), count, i;
    uint16_t base;
    int16_t values[10]={0};
    count=(ModuleNumSet>1) ? ModuleNumSet-1 : 0;
    if(count>PSC316_HMI_UNIT_NUM)count=PSC316_HMI_UNIT_NUM;
    if(enabled && !wasEnabled){unit=1;normalTurn=0;releaseLeft=0;}
    if(!enabled && wasEnabled){unit=1;normalTurn=0;releaseLeft=PSC316_HMI_UNIT_NUM;}
    wasEnabled=enabled;
    if(!enabled && !releaseLeft)return 0;
    if(normalTurn){normalTurn=0;return 0;}
    if(enabled && !count)return 0;
    if(enabled && unit>count)unit=1;
    base=(unit==1) ? HandD+2 : (unit==2) ? 1310 :
        (unit==3) ? PSC316_DEBUG_UNIT3_BASE : PSC316_DEBUG_UNIT4_BASE;
    values[0]=enabled;
    for(i=0;i<8;i++)values[2+i]=enabled ? Parameter[base+i] : 0;
    UART5Init(PSC316_BUS_BAUD);
    ucUart5ReceLen=0; ucUart5ReceTimeOut=0;
    PSC316Gateway_BuildWriteBlockFrame(unit,HandD,10,values);
    unit++;normalTurn=1;
    if(enabled){if(unit>count)unit=1;}
    else releaseLeft--;
    return 1;
}
'''

def main():
    backup=OUT/'initial_build';assert not backup.exists();backup.mkdir()
    shutil.copytree(OUT/'PRODUCTION',backup/'PRODUCTION');shutil.copy2(OUT/'source_after.json',backup/'source_after.json')
    p=R/'PSC330RK-V10-内机/User/UserSrc/modulecontrol.c';raw=p.read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n'
    start=b'void ModuleSendData(void)';assert raw.count(start)==1
    after=raw.replace(start,HELPER.encode('ascii').replace(b'\n',nl)+nl+start)
    marker=b'    if(!PSC316BusMaySend())return;';assert after.count(marker)==1
    after=after.replace(marker,marker+nl+b'    if(PSC316FactoryIOSend())return;')
    p.write_bytes(after)
    (DAY/'refresh_fix.diff').write_text(''.join(difflib.unified_diff(raw.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile='before priority refresh',tofile='after priority refresh')).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    # Initialfailed trace remains associated with the archived initial image.
    shutil.copy2(DAY/'ARM_regression.json',DAY/'ARM_initial_build.json')
    b.OUT=OUT;art=b.build(*b.PROJECTS[0][:-1],'10.79',False,incremental=True)
    m=json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'));m['artifacts'].update(art);m.update(source_inventory=inventory(),flashed=False,hardware_tested=False,revision='factory-refresh2')
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(m,indent=2),'utf8')
    print('FACTORY REFRESH BUILD PASS',flush=True)

if __name__=='__main__':main()
