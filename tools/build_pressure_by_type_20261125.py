"""Narrow type-dependent pressure sensor configuration; production only."""
import difflib
import json
import build_timing_profiles as build
from build_normal_stop_v1070_20261119 import inventory

R=build.ROOT
OUT=R/'.codex-tmp/pressure_by_type_v1077_v1257_20261125'
DAY=R/'测试证据/机型压力传感器配置_V1077_V1257_20261125'


def prepare():
    changes={
        'PSC316RK-V12-外机/WELLTHINKER/User/UserAction.c':[
            ('void System_Real(void)',
             '/* V12.57: installed analog pressure probes follow EACH outdoor type.\n'
             '   TypeI uses fin temperature and low-pressure probes only; typesII/III\n'
             '   require high+low. Apply before scaling and protection every scan,\n'
             '   including retained EEPROM and legacy master writes. HP DI stays active. */\n'
             'void OutdoorPressureModeByType(void)\n{\n'
             '\tPressSensor = (OutdoorUnitTypeSet == 0) ? 2 : 1;\n}\n\nvoid System_Real(void)'),
            ('\t/* Seed/repair the AI configuration block regardless of PressSensor. */',
             '\tOutdoorPressureModeByType();\n'
             '\t/* Seed/repair the AI configuration block regardless of PressSensor. */')],
        'PSC316RK-V12-外机/WELLTHINKER/User/user.c':[
            ('Parameter_max[107]=2; Parameter_min[107]=1; Parameter_def[107]=1;',
             'Parameter_max[107]=2; Parameter_min[107]=1; Parameter_def[107]=2; /* default typeI: low only */')],
        'PSC316RK-V12-外机/WELLTHINKER/User/User.h':[
            ('#define PSC316_VERSION_MINOR 56','#define PSC316_VERSION_MINOR 57'),
            ('#define PSC316_VERSION_DAY 23','#define PSC316_VERSION_DAY 25')],
        'PSC330RK-V10-内机/User/UserSrc/user.c':[
            ('Parameter_max[107]=2; Parameter_min[107]=1; Parameter_def[107]=1;',
             'Parameter_max[107]=2; Parameter_min[107]=1; Parameter_def[107]=2; /* typeI default; unit1 type mirror */')],
        'PSC330RK-V10-内机/User/UserSrc/modulecontrol.c':[
            ('\t/* New RAM sources must be seeded before any shared broadcast.',
             '\t/* V10.77:107 is a unit1 type-derived display, not a global override.\n'
             '\t   Each316 independently selects its own installed probe set. */\n'
             '\tif(PSC316SetValid[0])PressSensor = (PSC316SetMirror[0][0] == 0) ? 2 : 1;\n'
             '\t/* New RAM sources must be seeded before any shared broadcast.'),
            ('Addr = 81;//Broadcast Parameter[81]-[107]\n\t\t\tNum  = 27;',
             'Addr = 81;//Broadcast Parameter[81]-[106];107 is local to each outdoor type\n\t\t\tNum  = 26;')],
        'PSC330RK-V10-内机/User/UserHead/User.h':[
            ('#define PSC330_VERSION_MINOR        76','#define PSC330_VERSION_MINOR        77'),
            ('#define PSC330_VERSION_DAY          24','#define PSC330_VERSION_DAY          25')]
    }
    staged={}
    for name,pairs in changes.items():
        before=(R/name).read_bytes();after=before;nl='\r\n' if b'\r\n' in before else '\n'
        for old,new in pairs:
            a,c=(s.replace('\n',nl).encode('ascii') for s in (old,new))
            assert after.count(a)==1,(name,old,after.count(a))
            after=after.replace(a,c)
        staged[name]=(before,after)
    OUT.mkdir();DAY.mkdir(parents=True,exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    diff=[]
    for name,(before,after) in staged.items():
        backup=OUT/'source_backup'/name;backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(before)
        (R/name).write_bytes(after)
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),
            after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' before',tofile=name+' after'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT;artifacts={}
    for project,version in zip(build.PROJECTS,('10.77','12.57')):
        artifacts.update(build.build(*project[:-1],version,False,incremental=True))
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(
        versions={'330':'10.77','316':'12.57'},profile='PRODUCTION',source_inventory=inventory(),artifacts=artifacts,
        flashed=False,hardware_tested=False,scope='TypeI low-pressure only;II/III high+low;stop global107 broadcast'),indent=2),'utf8')
    print('PRODUCTION BUILD PASS:330 V10.77/316 V12.57',flush=True)


if __name__=='__main__':main()
