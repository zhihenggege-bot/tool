"""Narrow three-finding repair; production build only, no hardware access."""
import difflib
import json
import build_timing_profiles as build
from build_normal_stop_v1070_20261119 import inventory

R=build.ROOT
OUT=R/'.codex-tmp/three_findings_v1089_v1262_20261202'
DAY=R/'测试证据/三项异常修复_V1089_V1262_20261202'


def prepare():
    before=inventory()
    previous=R/'.codex-tmp/fan_clock_v1261_20261202/PRODUCTION/manifest.json'
    assert before==json.loads(previous.read_text('utf8'))['source_inventory']
    changes={
        'PSC316RK-V12-外机/WELLTHINKER/User/UserAction.c':[
            ('\t   Both up paths are covered: each counter is 0 whenever its condition is\n'
             '\t   false, so >0 means "condition still true, debounce not finished yet".\n',
             '\t   V12.62: inspect the live up-condition, not its counter. The first\n'
             '\t   running scan can precede uc1s, when a true condition still has a\n'
             '\t   zero counter. Do not drop an already-started fan in that scan.\n'),
            ('\t\t\t&& ((OutdoorTypeIEnvHighCount > 0) || (OutdoorTypeICondHighCount > 0))\n',
             '\t\t\t&& ((EnviTempAI0Disp > 250)\n'
             '\t\t\t\t|| (CondTemp > (CondFanTLSet + CondFanTLDSet)))\n')],
        'PSC316RK-V12-外机/WELLTHINKER/User/moduleAction.c':[
            ('void ModuleCompAction(void)\n{\n',
             '/* V12.62: actual-output four-way delay uses complete milliseconds.\n'
             '   SysTick owns the64-bit clock; snapshot it atomically in main. */\n'
             'static uint64_t ModuleFourWayNowMs(void)\n{\n'
             '    uint32_t mask=__get_PRIMASK();\n'
             '    uint64_t now;\n'
             '    __disable_irq();\n'
             '    now=Systick_1ms;\n'
             '    __set_PRIMASK(mask);\n'
             '    return now;\n}\n\n'
             'void ModuleCompAction(void)\n{\n'),
            ('\tstatic unsigned int FourDelayTime[5]={0};',
             '\tstatic uint64_t FourActualStartTick[2]={0,0};\n'
             '\tstatic unsigned char FourActualStartValid[2]={0,0};'),
            ('\tunsigned char ActualRun[2];\n\n\tif(UserWorkModeSet==0)',
             '\tunsigned char ActualRun[2];\n'
             '\tuint64_t fourNow=ModuleFourWayNowMs();\n\n\tif(UserWorkModeSet==0)'),
            ('\t\t\t\t\tFourDelayTime[i]=0;',
             '\t\t\t\t\tFourActualStartValid[i]=0;'),
            ('\t\t\t\tFourDelayTime[i]+=uc1s;\n'
             '\t\t\t\tif(FourDelayTime[i]>=FourWayValveDelaySet)\n'
             '\t\t\t\t{\n'
             '\t\t\t\t\tFourDelayTime[i]=FourWayValveDelaySet;\n',
             '\t\t\t\tif(!FourActualStartValid[i])\n'
             '\t\t\t\t{\n'
             '\t\t\t\t\tFourActualStartTick[i]=fourNow;\n'
             '\t\t\t\t\tFourActualStartValid[i]=1;\n'
             '\t\t\t\t}\n'
             '\t\t\t\tif(fourNow-FourActualStartTick[i]>=\n'
             '\t\t\t\t   (uint64_t)FourWayValveDelaySet*1000U)\n'
             '\t\t\t\t{\n'),
            ('\t\t\t\tFourDelayTime[i]=0;', '\t\t\t\tFourActualStartValid[i]=0;'),
            ('\t\t\tFourDelayTime[i]=0;', '\t\t\tFourActualStartValid[i]=0;')],
        'PSC316RK-V12-外机/WELLTHINKER/User/User.h':[
            ('#define PSC316_VERSION_MINOR 61','#define PSC316_VERSION_MINOR 62')],
        'PSC330RK-V10-内机/User/UserHead/User.h':[
            ('#define PSC330_VERSION_MINOR        88','#define PSC330_VERSION_MINOR        89')]
    }
    changes['PSC330RK-V10-内机/User/wellthinker/src/sys.c']=[
        ('    if(IndoorAiStorageBusy())return;\n    switch(IndoorParameterSaveState)',
         '    if(IndoorAiStorageBusy())return;\n'
         '    /* V10.89:119 is live actual compressor count, never a setting.\n'
         '       Keep its EEPROM slot reserved; never validate, write or roll\n'
         '       it back. Also retire any stale in-flight job for that slot. */\n'
         '    if(IndoorParameterSaveState && IndoorParameterSaveIndex==119U)\n'
         '    {IndoorParameterSaveState=0;return;}\n'
         '    switch(IndoorParameterSaveState)'),
        ('        for(i=1;i<ParameterSaveSize;i++)\n        {\n'
         '            if(Old_Parameter[i] != Parameter[i])',
         '        for(i=1;i<ParameterSaveSize;i++)\n        {\n'
         '            if(i==119U)continue;\n'
         '            if(Old_Parameter[i] != Parameter[i])')]
    staged={}
    for name,pairs in changes.items():
        raw=(R/name).read_bytes();after=raw;nl=b'\r\n' if b'\r\n' in raw else b'\n'
        for a,b in pairs:
            a,b=(s.encode('ascii').replace(b'\n',nl) for s in (a,b))
            assert after.count(a)==1,(name,a,after.count(a))
            after=after.replace(a,b)
        staged[name]=(raw,after)
    OUT.mkdir();DAY.mkdir(exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(before,indent=2),'utf8')
    diff=[]
    for name,(raw,after) in staged.items():
        p=OUT/'source_backup'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        (R/name).write_bytes(after)
        diff.extend(difflib.unified_diff(raw.decode('gb18030',errors='replace').splitlines(True),
            after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' baseline',tofile=name+' fixed'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    build.OUT=OUT
    artifacts={}
    for p,version in zip(build.PROJECTS,('10.89','12.62')):
        artifacts.update(build.build(*p[:-1],version,False,incremental=True))
    manifest=dict(profile='PRODUCTION',versions={'330':'10.89','316':'12.62'},
                  source_inventory=inventory(),artifacts=artifacts,flashed=False,hardware_tested=False,
                  previous_board_versions={'330':'10.88','316':'12.61'})
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),'utf8')
    print('PRODUCTION BUILD PASS330 V10.89 /316 V12.62; NOT FLASHED',flush=True)


if __name__=='__main__':main()
