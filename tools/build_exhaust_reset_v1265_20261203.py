"""Only316 exhaust-temperature manual-reset latch;330 remains byte-identical."""
import difflib
import json
import re
import shutil
import build_timing_profiles as build
from build_lp_reset_v1264_20261203 import OUT as OLD_ROOT,inventory
from deploy_production_v1064_v1246_20261118 import sha

R=build.ROOT;OLD=OLD_ROOT/'PRODUCTION'
OUT=R/'.codex-tmp/exhaust_reset_v1265_20261203'
DAY=R/'测试证据/排气高温人工复位修复_V1265_20261203'
HELPER='''/* V12.65: an exhaust-temperature trip is manually reset only after a
   valid matching probe confirms recovery. Invalid9999 is never recovery. */
static unsigned char OutdoorExhaustRecovered(unsigned char SysNo)
{
    signed int temperature;
    if(SysNo >= 2)return 0;
    if(SensorStatus[9+SysNo] || SensorErr[9+SysNo])return 0;
    temperature = (SysNo == 0) ? CompExhaustAI12Disp : CompExhaustAI13Disp;
    return ((temperature != 9999) && (temperature <= ExhaustReturnTempSet)) ? 1 : 0;
}
'''


def prepare():
    before=inventory();assert before==json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    OUT.mkdir();DAY.mkdir(exist_ok=True)
    name='PSC316RK-V12-外机/WELLTHINKER/User/ErrorCheck.c'
    raw=(R/name).read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n'
    new=raw.replace(b'void ErrorReset(void)',HELPER.encode('ascii').replace(b'\n',nl)+b'void ErrorReset(void)',1)
    anchor=b'\tunsigned char KeepComp2Low=0;';assert new.count(anchor)==1
    new=new.replace(anchor,anchor+nl+b'\tunsigned char KeepExhaust1High=0;'+nl+b'\tunsigned char KeepExhaust2High=0;',1)
    anchor=b'\t\tKeepComp2Low = (CompLowPress2Err && !OutdoorLowPressRecovered(1)) ? 1 : 0;'
    assert new.count(anchor)==1
    new=new.replace(anchor,anchor+nl+b'\t\tKeepExhaust1High = (Unit1HTempErr && !OutdoorExhaustRecovered(0)) ? 1 : 0;'+nl+b'\t\tKeepExhaust2High = (Unit2HTempErr && !OutdoorExhaustRecovered(1)) ? 1 : 0;',1)
    anchor=b'\t\tif(KeepComp2Low) CompLowPress2Err=1;';assert new.count(anchor)==1
    new=new.replace(anchor,anchor+nl+b'\t\tif(KeepExhaust1High) Unit1HTempErr=1;'+nl+b'\t\tif(KeepExhaust2High) Unit2HTempErr=1;',1)
    for c in (0,1):
        old=f'\t\tif((CompExhaustAI{12+c}Disp <= ExhaustReturnTempSet)&&(ErrFlag[{2+c}]==0))Unit{1+c}HTempErr=0;'.encode()
        assert new.count(old)==1
        new=new.replace(old,b'\t\t/* V12.65: cooling below recovery does not clear the manual-reset trip. */',1)
    changes={name:(raw,new)}
    name='PSC316RK-V12-外机/WELLTHINKER/User/User.h';raw=(R/name).read_bytes()
    new,n=re.subn(rb'(#define PSC316_VERSION_MINOR\s+)64(?=\r?\n)',rb'\g<1>65',raw);assert n==1
    changes[name]=(raw,new)
    (OUT/'source_before.json').write_text(json.dumps(before,indent=2),'utf8');diff=[]
    for name,(old,new) in changes.items():
        p=OUT/'source_backup'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(old)
        (R/name).write_bytes(new)
        diff.extend(difflib.unified_diff(old.decode('gb18030',errors='replace').splitlines(True),new.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' before',tofile=name+' after'))
    after=inventory();assert {n for n in before if before[n]!=after[n]}==set(changes)
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(after,indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT;p=next(p for p in build.PROJECTS if p[0]=='316')
    artifacts=build.build(*p[:-1],'12.65',False,incremental=False)
    for suffix in ('.axf','.hex'):
        name='PSC330_V10.90_PRODUCTION'+suffix
        shutil.copy2(OLD/name,OUT/'PRODUCTION'/name);artifacts[name]=sha(OUT/'PRODUCTION'/name)
        assert artifacts[name]==sha(OLD/name)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.90','316':'12.65'},source_inventory=inventory(),artifacts=artifacts,indoor_rebuilt=False,flashed=False),ensure_ascii=False,indent=2),'utf8')
    print('EXHAUST MANUAL RESET V12.65 PRODUCTION BUILD PASS;330 UNCHANGED',flush=True)


if __name__=='__main__':main()
