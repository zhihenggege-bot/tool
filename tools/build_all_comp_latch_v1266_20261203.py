"""Add only the outdoor all-configured-compressors-failed reset interlock."""
import difflib
import json
import re
import shutil
import build_timing_profiles as build
from build_exhaust_reset_v1265_20261203 import OUT as OLD_ROOT, inventory
from deploy_production_v1064_v1246_20261118 import sha

R = build.ROOT
OLD = OLD_ROOT / 'PRODUCTION'
OUT = R / '.codex-tmp/all_comp_latch_v1266_20261203'
DAY = R / '测试证据/全部压机故障整机锁定_V1266_20261203'

HELPER = '''/* V12.66: ErrorReset clears the generic probe history. Inspect the live
   installed probes first, so a reset cannot hide an unrepaired sensor for its
   confirmation interval. Single-EEV systems share pressure/suction group 0. */
static unsigned char OutdoorAllCompProbesHealthy(void)
{
    unsigned char c, group;
    if(SensorStatus[6])return 0;
    for(c=0;c<2;c++)
    {
        if(c == 0 ? Comp1Enable : Comp2Enable)continue;
        group = (EveNumSet == 0) ? 0 : c;
        if(SensorStatus[7+c] || SensorStatus[9+c] || SensorStatus[11+group])return 0;
        if((PressSensor == 1) &&
           (!AiCfgEnable(group) || OutdoorAiChannelFault(group) ||
            ((group == 0 ? HighPressDisp1 : HighPressDisp2) == 9999)))return 0;
        if(((PressSensor == 1) || (PressSensor == 2)) &&
           (!AiCfgEnable(2+group) || OutdoorAiChannelFault(2+group) ||
            ((group == 0 ? LowPressDisp1 : LowPressDisp2) == 9999)))return 0;
    }
    return 1;
}
'''


def prepare():
    before = inventory()
    assert before == json.loads((OLD / 'manifest.json').read_text('utf8'))['source_inventory']
    OUT.mkdir()
    DAY.mkdir(exist_ok=True)
    name = 'PSC316RK-V12-外机/WELLTHINKER/User/ErrorCheck.c'
    raw = (R / name).read_bytes()
    nl = b'\r\n' if b'\r\n' in raw else b'\n'
    new = raw

    def replace(old, replacement):
        nonlocal new
        a = old.encode('ascii').replace(b'\n', nl)
        b = replacement.encode('ascii').replace(b'\n', nl)
        assert new.count(a) == 1, old
        new = new.replace(a, b, 1)

    replace('unsigned char UnitLevelFault=0;', '''unsigned char UnitLevelFault=0;
/* V12.66: independent of per-scan fault layers and individual auto-clear alarms.
   A reset is consumed in the same protection scan; it is never queued. */
static unsigned char OutdoorAllCompFaultLatched=0;
static unsigned char OutdoorAllCompResetRequested=0;''')
    replace('void ErrorReset(void)', HELPER + 'void ErrorReset(void)')
    replace('\tif(SysErrorReset)\n\t{\n\t\tSysErrorReset = 0;', '''\tOutdoorAllCompResetRequested=0;
\tif(SysErrorReset)
\t{
        OutdoorAllCompResetRequested = (OutdoorAllCompFaultLatched &&
            (SysErrorReset != 99) && OutdoorAllCompProbesHealthy()) ? 1 : 0;
\t\tSysErrorReset = 0;''')
    replace('\tif((EnabledCount>0)&&(FaultedEnabledCount>=EnabledCount)) ApplyOutdoorUnitFault();', '''\tif((EnabledCount>0)&&(FaultedEnabledCount>=EnabledCount))
        OutdoorAllCompFaultLatched=1;
    else if(OutdoorAllCompResetRequested && (EnabledCount>0) &&
            (FaultedEnabledCount==0) && !UnitFault && !UrgencyStop)
        OutdoorAllCompFaultLatched=0;
    OutdoorAllCompResetRequested=0;
    if(OutdoorAllCompFaultLatched) ApplyOutdoorUnitFault();''')
    changes = {name: (raw, new)}
    name = 'PSC316RK-V12-外机/WELLTHINKER/User/User.h'
    raw = (R / name).read_bytes()
    new, count = re.subn(rb'(#define PSC316_VERSION_MINOR\s+)65(?=\r?\n)', rb'\g<1>66', raw)
    assert count == 1
    changes[name] = (raw, new)
    diff = []
    (OUT / 'source_before.json').write_text(json.dumps(before, indent=2), 'utf8')
    for name, (old, new) in changes.items():
        p = OUT / 'source_backup' / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(old)
        (R / name).write_bytes(new)
        diff.extend(difflib.unified_diff(old.decode('gb18030', errors='replace').splitlines(True),
                    new.decode('gb18030', errors='replace').splitlines(True),
                    fromfile=name+' before', tofile=name+' after'))
    after = inventory()
    assert {n for n in before if before[n] != after[n]} == set(changes)
    (DAY / 'source_changes.diff').write_text(''.join(diff).replace('\r\n', '\n'), 'utf8')
    (OUT / 'source_after.json').write_text(json.dumps(after, indent=2), 'utf8')


def main():
    if not OUT.exists():
        prepare()
    assert inventory() == json.loads((OUT / 'source_after.json').read_text('utf8'))
    build.OUT = OUT
    project = next(p for p in build.PROJECTS if p[0] == '316')
    artifacts = build.build(*project[:-1], '12.66', False, incremental=False)
    for suffix in ('.axf', '.hex'):
        name = 'PSC330_V10.90_PRODUCTION' + suffix
        shutil.copy2(OLD / name, OUT / 'PRODUCTION' / name)
        artifacts[name] = sha(OUT / 'PRODUCTION' / name)
        assert artifacts[name] == sha(OLD / name)
    (OUT / 'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',
        versions={'330': '10.90', '316': '12.66'}, source_inventory=inventory(),
        artifacts=artifacts, indoor_rebuilt=False, flashed=False), ensure_ascii=False, indent=2), 'utf8')
    print('ALL COMPRESSOR FAULT LATCH V12.66 BUILD PASS;330 UNCHANGED', flush=True)


if __name__ == '__main__':
    main()
