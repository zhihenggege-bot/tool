"""Only gate unused fresh/post-preheat NTC faults; production330 build."""
import difflib
import json
import build_timing_profiles as build
from build_normal_stop_v1070_20261119 import inventory

R = build.ROOT
OLD = R / '.codex-tmp/pid_deadband_v1087_20261202/PRODUCTION'
OUT = R / '.codex-tmp/optional_ntc_v1088_20261202'
DAY = R / '测试证据/可选新风预热探头_V1088_20261202'


def prepare():
    before = json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    from deploy_production_v1064_v1246_20261118 import sha
    assert all(sha(OUT/'source_backup'/n if (OUT/'source_backup'/n).exists() else R/n)==h
               for n,h in before.items())
    changes = {
        'PSC330RK-V10-内机/User/UserSrc/ErrorCheck.c': [
            ('\tfor(i=0;i<17;i++)\n\t{\n        if(i>=5 && i<9 && NtcMaskSet(i-5)',
             '\tfor(i=0;i<17;i++)\n\t{\n'
             '        /* V10.88: optional NTC2/3 follow their configured consumers,\n'
             '           independent of the manual NTC mask. Clear only these unused\n'
             '           latches/timers; preserve raw diagnostics and required-probe\n'
             '           fault confirmation, latching and reset behavior. */\n'
             '        if((i==7 || i==8) && !IndoorNtcRequired((unsigned char)(i-5)))\n'
             '        {SensorErr[i]=0;SensorErrCount[i]=0;continue;}\n'
             '        if(i>=5 && i<9 && NtcMaskSet(i-5)')],
        'PSC330RK-V10-内机/User/UserHead/User.h': [
            ('#define PSC330_VERSION_MINOR        87', '#define PSC330_VERSION_MINOR        88')]
    }
    OUT.mkdir(exist_ok=True); DAY.mkdir(parents=True, exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(before, indent=2), 'utf8')
    diff = []
    for name, pairs in changes.items():
        p = R/name; backup=OUT/'source_backup'/name
        raw = backup.read_bytes() if backup.exists() else p.read_bytes(); after = raw
        nl = b'\r\n' if b'\r\n' in raw else b'\n'
        for a,b in pairs:
            a,b = (s.encode('ascii').replace(b'\n',nl) for s in (a,b))
            assert after.count(a)==1, (name,a)
            after=after.replace(a,b)
        assert p.read_bytes() in (raw,after), name
        backup.parent.mkdir(parents=True,exist_ok=True)
        backup.write_bytes(raw); p.write_bytes(after)
        diff.extend(difflib.unified_diff(raw.decode('gb18030',errors='replace').splitlines(True),
            after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.87',tofile=name+' V10.88'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not (OUT/'source_after.json').exists(): prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT
    artifacts=build.build(*build.PROJECTS[0][:-1],'10.88',False,incremental=True)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',
        versions={'330':'10.88','316_unchanged':'12.60'},source_inventory=inventory(),
        artifacts=artifacts,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('BUILD PASS 330 V10.88 PRODUCTION',flush=True)


if __name__=='__main__': main()
