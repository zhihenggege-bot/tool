"""Complete330 alarm indication for316's existing live unit-level fault bit."""
import difflib
import json
import re
import shutil
import build_timing_profiles as build
from build_all_comp_latch_v1266_20261203 import OUT as PREVIOUS_ROOT, DAY as PREVIOUS_DAY, inventory
from deploy_production_v1064_v1246_20261118 import sha

R = build.ROOT
OLD = PREVIOUS_ROOT/'PRODUCTION'
OUT = R/'.codex-tmp/all_comp_alarm_v1091_v1266_20261203'
DAY = PREVIOUS_DAY/'报警汇总补齐_V1091'


def prepare():
    before = inventory()
    assert before == json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    OUT.mkdir()
    DAY.mkdir(exist_ok=True)
    name = 'PSC330RK-V10-内机/User/UserSrc/DispAction.c'
    raw = (R/name).read_bytes()
    nl = b'\r\n' if b'\r\n' in raw else b'\n'
    anchor = b'\tif(OutdoorAmbientAlarmActive())\tErrTotal++;'
    assert raw.count(anchor) == 1
    addition = '''
    /* V10.91: individual alarms may auto-clear while316 still requires a
       manual unit reset. Count its live unit-fault bit, not alarm history or
       ordinary ambient qualification (bits5/7). No control/timing changes. */
    for(i=1;(i<ModuleNumSet)&&(i<=PSC316_HMI_UNIT_NUM);i++)
    {
        if(!UnitCommErr[i] &&
           ((uint16_t)Parameter[PSC316_FAULT_STATUS_HMI_BASE+i-1] & 0x0010U))
            ErrTotal++;
    }
'''.encode('ascii').replace(b'\n', nl)
    changes = {name: (raw, raw.replace(anchor, anchor+addition, 1))}
    name = 'PSC330RK-V10-内机/User/UserHead/User.h'
    raw = (R/name).read_bytes()
    new, count = re.subn(rb'(#define PSC330_VERSION_MINOR\s+)90(?=\r?\n)', rb'\g<1>91', raw)
    assert count == 1
    changes[name] = (raw, new)
    (OUT/'source_before.json').write_text(json.dumps(before, indent=2), 'utf8')
    diff = []
    for name, (old, new) in changes.items():
        p = OUT/'source_backup'/name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(old)
        (R/name).write_bytes(new)
        diff.extend(difflib.unified_diff(old.decode('gb18030', errors='replace').splitlines(True),
            new.decode('gb18030', errors='replace').splitlines(True), fromfile=name+' before', tofile=name+' after'))
    after = inventory()
    assert {n for n in before if before[n] != after[n]} == set(changes)
    (OUT/'source_after.json').write_text(json.dumps(after, indent=2), 'utf8')
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n', '\n'), 'utf8')


def main():
    if not OUT.exists(): prepare()
    assert inventory() == json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT = OUT
    p = next(p for p in build.PROJECTS if p[0] == '330')
    artifacts = build.build(*p[:-1], '10.91', False, incremental=False)
    for suffix in ('.axf', '.hex'):
        name = 'PSC316_V12.66_PRODUCTION'+suffix
        shutil.copy2(OLD/name, OUT/'PRODUCTION'/name)
        artifacts[name] = sha(OUT/'PRODUCTION'/name)
        assert artifacts[name] == sha(OLD/name)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',
        versions={'330': '10.91', '316': '12.66'}, source_inventory=inventory(), artifacts=artifacts,
        outdoor_rebuilt=False, flashed=False), ensure_ascii=False, indent=2), 'utf8')
    print('330 V10.91 ALARM BUILD PASS;316 V12.66 BYTE-IDENTICAL', flush=True)


if __name__ == '__main__': main()
