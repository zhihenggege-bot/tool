"""S01-only NTC conversion fix; preserve GB18030/CRLF and bind all NTC sources."""
import difflib
import json
import build_timing_profiles as build
from build_normal_stop_v1070_20261119 import inventory as base_inventory
from deploy_production_v1064_v1246_20261118 import sha

R=build.ROOT
OUT=R/'.codex-tmp/s01_ntc_v1090_v1263_20261203'
DAY=R/'测试证据/S01高温换算修复_V1090_V1263_20261203'
OLD=R/'.codex-tmp/three_findings_v1089_v1262_20261202/PRODUCTION'


def inventory():
    result=base_inventory()
    for p in (R/'PSC316RK-V12-外机/WELLTHINKER/NTC16bit').rglob('*'):
        if p.suffix.lower() in ('.c','.h'):result[p.relative_to(R).as_posix()]=sha(p)
    return result


HELPER='''/* S01: preserve -50..150C and bound both interpolation table indices.
   Invalid resistance (including NaN) remains the existing9999 sentinel.
   Calibration is applied by the caller, in the original0.1C units. */
static int16_t NtcResistanceToTenths(float resistance)
{
    uint16_t j;
    int16_t degree;
    float fraction;
    float span;
    if(!(resistance >= NTCtable[200] && resistance <= NTCtable[0]))
        return 9999;
    if(resistance == NTCtable[200])return 1500;
    for(j=0;j<200U;j++)
    {
        if(resistance <= NTCtable[j] && resistance > NTCtable[j+1U])
        {
            span=NTCtable[j]-NTCtable[j+1U];
            if(!(span > 0.0f))return 9999;
            degree=(int16_t)j-50;
            fraction=(NTCtable[j]-resistance)/span;
            return (int16_t)round(((float)degree+fraction)*10);
        }
    }
    return 9999;
}

'''


def prepare():
    assert base_inventory()==json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    DAY.mkdir(exist_ok=True);OUT.mkdir()
    before=inventory();changes={}
    for board,name,count,offset,cal in [
        ('316','PSC316RK-V12-外机/WELLTHINKER/NTC16bit/NTC16bit.c','8','6','ParameterSaveSize-7-i'),
        ('330','PSC330RK-V10-内机/User/NTC16bit/NTC16bit.c','NTCNum','5','ParameterSaveSize-5-i')]:
        p=R/name;raw=p.read_bytes();nl=b'\r\n' if b'\r\n' in raw else b'\n'
        start=raw.index(b'void Get_temp16(void)');end=raw.index(b'void NTCchange(void)',start)
        old=raw[start:end]
        domain='raw == 0U || raw >= 32768U' if board=='316' else 'IsNtcAdInvalid(raw)'
        mask='''        if(NtcMaskSet(i) && !IndoorNtcRequired(i))
        {NTC[i]=250;SensorStatus[5+i]=0;continue;}
''' if board=='330' else ''
        vol='(float)raw * 62.5 / 1000000.0' if board=='316' else '(float)raw * 62.5f / 1000000.0f'
        res='(5.1 * vol) / (2.048 - vol)' if board=='316' else '(5.1f * vol) / (2.048f - vol)'
        body='''void Get_temp16(void)
{
    float vol,res;
    int16_t temperature;
    uint16_t raw;
'''+f'    for(uint8_t i=0;i<{count};i++)\n    {{\n'+mask+f'''        raw=NTC_AD[i];
        if({domain})
        {{NTC[i]=9999;SensorStatus[i+{offset}]=1;continue;}}
        vol={vol};
        res={res};
        temperature=NtcResistanceToTenths(res);
        if(temperature != 9999)
        {{
            NTC[i]=temperature+Parameter[{cal}];
            SensorStatus[i+{offset}]=0;
        }}
        else
        {{NTC[i]=9999;SensorStatus[i+{offset}]=1;}}
    }}
'''
        # Keep existing publication/diagnostic assignments byte-for-byte.
        anchor=b'\tUpdateNtcRawDiag();' if board=='330' else b'\tAI[6]=NTC[0];'
        tail=old[old.index(anchor):]
        replacement=(HELPER+body).encode('ascii').replace(b'\n',nl)+tail
        changes[name]=(raw,raw[:start]+replacement+raw[end:])
    for name,prefix,oldv,newv in [
        ('PSC316RK-V12-外机/WELLTHINKER/User/User.h','PSC316',62,63),
        ('PSC330RK-V10-内机/User/UserHead/User.h','PSC330',89,90)]:
        raw=(R/name).read_bytes();lines=raw.splitlines(keepends=True);changed=[]
        for line in lines:
            if line.startswith(('#define '+prefix+'_VERSION_MINOR').encode()):
                assert line.rstrip().endswith(str(oldv).encode());line=line.replace(str(oldv).encode(),str(newv).encode())
            if line.startswith(('#define '+prefix+'_VERSION_DAY ').encode()):
                assert line.rstrip().endswith(b'2');line=line.rstrip(b'\r\n')[:-1]+b'3'+(b'\r\n' if line.endswith(b'\r\n') else b'\n')
            changed.append(line)
        changes[name]=(raw,b''.join(changed))
    (OUT/'source_before.json').write_text(json.dumps(before,indent=2),'utf8');diff=[]
    for name,(old,new) in changes.items():
        backup=OUT/'source_backup'/name;backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(old)
        (R/name).write_bytes(new)
        diff.extend(difflib.unified_diff(old.decode('gb18030',errors='replace').splitlines(True),new.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' before',tofile=name+' after'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT;artifacts={}
    for project,version in zip(build.PROJECTS,('10.90','12.63')):
        artifacts.update(build.build(*project[:-1],version,False,incremental=False))
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.90','316':'12.63'},source_inventory=inventory(),artifacts=artifacts,flashed=False,hardware_tested=False),ensure_ascii=False,indent=2),'utf8')
    print('S01 PRODUCTION BUILD PASS;330 V10.90 /316 V12.63;NOT FLASHED',flush=True)


if __name__=='__main__':main()
