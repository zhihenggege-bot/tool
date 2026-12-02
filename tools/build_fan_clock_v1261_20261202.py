"""Only widen316 fan run/stop/action stamps; production build, no flash."""
import difflib
import json
import build_timing_profiles as build
from build_normal_stop_v1070_20261119 import inventory

R=build.ROOT
OLD=R/'.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION'
OUT=R/'.codex-tmp/fan_clock_v1261_20261202'
DAY=R/'测试证据/风机长期计时_V1261_20261202'


def prepare():
    current=inventory()
    assert current==json.loads((R/'.codex-tmp/optional_ntc_v1088_20261202/PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    names=['PSC316RK-V12-外机/WELLTHINKER/User/UserAction.c','PSC316RK-V12-外机/WELLTHINKER/User/User.h']
    changes={names[0]:[
        ('static unsigned int  OutdoorFanRunTick[2]', 'static uint64_t OutdoorFanRunTick[2]'),
        ('static unsigned int  OutdoorFanStopTick[2]', 'static uint64_t OutdoorFanStopTick[2]'),
        ('static unsigned int  OutdoorFanChangeTick=0;', 'static uint64_t OutdoorFanChangeTick=0;'),
        ('static void OutdoorFanUpdateTimers(void)',
         '/* V12.61: preserve full system-clock width across long unchanged states.\n'
         '   Cortex-M3 reads uint64_t in two words; keep this snapshot atomic\n'
         '   against SysTick and restore the caller\'s interrupt mask exactly. */\n'
         'static uint64_t OutdoorFanNowMs(void)\n{\n'
         '    uint32_t mask = __get_PRIMASK();\n'
         '    uint64_t now;\n'
         '    __disable_irq();\n'
         '    now = Systick_1ms;\n'
         '    __set_PRIMASK(mask);\n'
         '    return now;\n}\n\nstatic void OutdoorFanUpdateTimers(void)')],
        names[1]:[('#define PSC316_VERSION_MINOR 60','#define PSC316_VERSION_MINOR 61'),
                  ('#define PSC316_VERSION_DAY 1','#define PSC316_VERSION_DAY 2')]}
    staged={}
    for name,pairs in changes.items():
        raw=(R/name).read_bytes();after=raw;nl=b'\r\n' if b'\r\n' in raw else b'\n'
        for a,b in pairs:
            a,b=(x.encode('ascii').replace(b'\n',nl) for x in (a,b))
            assert after.count(a)==1,(name,a)
            after=after.replace(a,b)
        if name==names[0]:
            assert after.count(b'(unsigned int)Systick_1ms')==13
            after=after.replace(b'(unsigned int)Systick_1ms',b'OutdoorFanNowMs()')
        staged[name]=(raw,after)
    OUT.mkdir();DAY.mkdir(parents=True,exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(current,indent=2),'utf8')
    diff=[]
    for name,(raw,after) in staged.items():
        p=OUT/'source_backup'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        (R/name).write_bytes(after)
        diff.extend(difflib.unified_diff(raw.decode('gb18030',errors='replace').splitlines(True),
            after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V12.60',tofile=name+' V12.61'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT
    artifacts=build.build(*build.PROJECTS[1][:-1],'12.61',False,incremental=True)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',
        versions={'316':'12.61','330_unchanged':'10.88'},source_inventory=inventory(),
        artifacts=artifacts,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('BUILD PASS316 V12.61 PRODUCTION',flush=True)


if __name__=='__main__':main()
