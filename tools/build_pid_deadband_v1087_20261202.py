"""Complete pending-start reconciliation for specification Z=0 hold actual count."""
import difflib
import json
import build_timing_profiles as build
from build_normal_stop_v1070_20261119 import inventory

R=build.ROOT
OLD=R/'.codex-tmp/pid_zero_v1086_20261201/PRODUCTION'
OUT=R/'.codex-tmp/pid_deadband_v1087_20261202'
DAY=R/'测试证据/PID死区待启动修复_V1087_20261202'


def prepare():
    before=inventory()
    assert before==json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    OUT.mkdir();DAY.mkdir(exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(before,indent=2),'utf8')
    pairs={
        'PSC330RK-V10-内机/User/UserSrc/NergryAdjust.c':[
            ('\t/* A new PID decision can withdraw unused startup capacity before\n'
             '\t   CompRequestPending() blocks normal load/unload scheduling.\n'
             '\t   Z=0 keeps an existing preparation; it is not a new unload order. */\n'
             '\tif(zsign != 0)CompCancelExcessPendingStarts(target);',
             '\t/* V10.87: Z=0 holds ACTUALLY running capacity. It must also\n'
             '\t   withdraw an idle preparation above that target, rather than\n'
             '\t   letting a previous loading decision start a new compressor.\n'
             '\t   The helper never unloads running or defrosting circuits. */\n'
             '\tCompCancelExcessPendingStarts(target);')],
        'PSC330RK-V10-内机/User/UserSrc/CompAction.c':[
            ('   is still needed. Do not turn Z=0 into a withdrawal (caller filters it). */',
             '   is still needed. Z=0 preserves running outputs, not surplus idle starts. */')],
        'PSC330RK-V10-内机/User/UserHead/User.h':[
            ('#define PSC330_VERSION_MINOR        86','#define PSC330_VERSION_MINOR        87'),
            ('#define PSC330_VERSION_DAY          1','#define PSC330_VERSION_DAY          2')]
    }
    diff=[]
    for name,changes in pairs.items():
        p=R/name;raw=p.read_bytes();after=raw;nl=b'\r\n' if b'\r\n' in raw else b'\n'
        for a,b in changes:
            a,b=(x.encode('ascii').replace(b'\n',nl) for x in (a,b))
            assert after.count(a)==1,(name,a)
            after=after.replace(a,b)
        dest=OUT/'source_backup'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
        p.write_bytes(after)
        diff.extend(difflib.unified_diff(raw.decode('gb18030',errors='replace').splitlines(True),
            after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.86',tofile=name+' V10.87'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT
    artifacts=build.build(*build.PROJECTS[0][:-1],'10.87',False,incremental=True)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.87','316_unchanged':'12.60'},
        source_inventory=inventory(),artifacts=artifacts,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('330 V10.87 PRODUCTION BUILD PASS',flush=True)


if __name__=='__main__':main()
