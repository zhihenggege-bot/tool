"""Only316 LP reset/recovery validity fix; keep330 V10.90 byte-identical."""
import difflib
import json
import re
import shutil
import build_timing_profiles as build
from build_s01_ntc_20261203 import inventory,OUT as OLD_ROOT
from deploy_production_v1064_v1246_20261118 import sha

R=build.ROOT
OLD=OLD_ROOT/'PRODUCTION'
OUT=R/'.codex-tmp/lp_reset_v1264_20261203'
DAY=R/'测试证据/低压复位保持修复_V1264_20261203'

HELPER='''/* V12.64: use one recovery predicate before and after a normal reset.
   A valid pressure recovery is required only when pressure sensors are fitted.
   In particular, the invalid9999 sentinel must not release an existing LP trip. */
static unsigned char OutdoorLowPressRecovered(unsigned char SysNo)
{
    unsigned char channel;
    signed int pressure;
    if(SysNo >= 2)return 0;
    channel = (unsigned char)(SysNo + 2);
    if((SysNo == 0 ? Comp1LowX01 : Comp2LowX03) != 0)return 0;
    if(SensorErr[channel] != 0)return 0;
    pressure = (SysNo == 0) ? LowPressDisp1 : LowPressDisp2;
    if((PressSensor == 1) || (PressSensor == 2))
    {
        if(!AiCfgEnable(channel) || OutdoorAiChannelFault(channel) || (pressure == 9999))return 0;
    }
    return (pressure >= LowPressWarn) ? 1 : 0;
}
'''


def prepare():
    before=inventory();assert before==json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    OUT.mkdir();DAY.mkdir(exist_ok=True)
    changes={}
    name='PSC316RK-V12-外机/WELLTHINKER/User/ErrorCheck.c'
    raw=(R/name).read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n'
    helper=HELPER.encode('ascii').replace(b'\n',nl)
    new=raw.replace(b'static void OutdoorLowPressCheck(',helper+b'static void OutdoorLowPressCheck(',1)
    assert new!=raw
    old=b'\tunsigned char KeepComp2High=0;'
    assert new.count(old)==1
    new=new.replace(old,old+nl+b'\tunsigned char KeepComp1Low=0;'+nl+b'\tunsigned char KeepComp2Low=0;',1)
    anchor=b'\t\tfor(i=0;i<30;i++)'
    at=new.index(anchor,new.index(b'void ErrorReset(void)'))
    keep=b'\t\tKeepComp1Low = (CompLowPress1Err && !OutdoorLowPressRecovered(0)) ? 1 : 0;'+nl+b'\t\tKeepComp2Low = (CompLowPress2Err && !OutdoorLowPressRecovered(1)) ? 1 : 0;'+nl
    new=new[:at]+keep+new[at:]
    old=b'\t\tif(KeepComp2High) Comp2HightPressErr=1;'
    assert new.count(old)==1
    new=new.replace(old,old+nl+b'\t\tif(KeepComp1Low) CompLowPress1Err=1;'+nl+b'\t\tif(KeepComp2Low) CompLowPress2Err=1;',1)
    for c in (0,1):
        old=f'((Comp{c+1}LowX0{1+2*c}==0)&&(SensorErr[{2+c}]==0)&&(LowPressDisp{c+1}>=LowPressWarn))'.encode()
        assert new.count(old)==1,old
        new=new.replace(old,f'OutdoorLowPressRecovered({c})'.encode(),1)
    changes[name]=(raw,new)
    name='PSC316RK-V12-外机/WELLTHINKER/User/User.h'
    raw=(R/name).read_bytes()
    new,n=re.subn(rb'(#define PSC316_VERSION_MINOR\s+)63(?=\r?\n)',rb'\g<1>64',raw)
    assert n==1
    changes[name]=(raw,new)
    (OUT/'source_before.json').write_text(json.dumps(before,indent=2),'utf8')
    diff=[]
    for name,(old,new) in changes.items():
        p=OUT/'source_backup'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(old)
        (R/name).write_bytes(new)
        diff.extend(difflib.unified_diff(old.decode('gb18030',errors='replace').splitlines(True),new.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' before',tofile=name+' after'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    after=inventory();changed=[n for n in before if before[n]!=after[n]]
    assert set(changed)==set(changes),changed
    (OUT/'source_after.json').write_text(json.dumps(after,indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT
    p=next(p for p in build.PROJECTS if p[0]=='316')
    artifacts=build.build(*p[:-1],'12.64',False,incremental=False)
    for suffix in ('.axf','.hex'):
        name='PSC330_V10.90_PRODUCTION'+suffix
        shutil.copy2(OLD/name,OUT/'PRODUCTION'/name);artifacts[name]=sha(OUT/'PRODUCTION'/name)
        assert artifacts[name]==sha(OLD/name)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.90','316':'12.64'},source_inventory=inventory(),artifacts=artifacts,flashed=False,hardware_tested=False,indoor_rebuilt=False),ensure_ascii=False,indent=2),'utf8')
    print('316 V12.64 PRODUCTION BUILD PASS;330 V10.90 UNCHANGED;NOT FLASHED',flush=True)


if __name__=='__main__':main()
