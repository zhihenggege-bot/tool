"""Byte-preserving316 defrost duration/partner clock correction, formal build."""
import json,shutil,difflib
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory
from deploy_production_v1064_v1246_20261118 import sha

R=b.ROOT;OLD=R/'.codex-tmp/manual_defrost_v1083_20261127/PRODUCTION'
OUT=R/'.codex-tmp/defrost_clock_v1259_20261130'
DAY=R/'测试证据/化霜完整计时修复_V1259_20261130'

def prepare():
    assert inventory()==json.loads((OLD/'manifest.json').read_text('utf8'))['source_inventory']
    OUT.mkdir();DAY.mkdir(exist_ok=True);updates={}
    def rep(path,a,z,count=1):
        raw=updates.get(path,(R/path).read_bytes());nl=b'\r\n' if b'\r\n' in raw else b'\n'
        a=a.encode('ascii').replace(b'\n',nl);z=z.encode('ascii').replace(b'\n',nl)
        assert raw.count(a)==count,(path,raw.count(a),a[:90]);updates[path]=raw.replace(a,z)
    h='PSC316RK-V12-外机/WELLTHINKER/User/User.h';p='PSC316RK-V12-外机/WELLTHINKER/User/DefAction.c'
    rep(h,'#define PSC316_VERSION_MINOR 58','#define PSC316_VERSION_MINOR 59')
    rep(h,'#define PSC316_VERSION_DAY 26','#define PSC316_VERSION_DAY 30')
    rep(p,'static unsigned int PSC316DefrostFirstStartAt=0xffff;', '''static unsigned int PSC316DefrostFirstStartAt=0xffff;
/* V12.59: complete elapsed milliseconds, independent of global uc1s phase.
   Accumulate only each participant's observed physical compressor output ON.
   A paused/stopped output cannot consume its defrost duration. */
static uint64_t PSC316DefrostActiveTick=0;
static uint64_t PSC316DefrostFirstStartTick=0;
static uint64_t PSC316DefrostRunTick[2]={0,0};
static uint32_t PSC316DefrostRunMs[2]={0,0};
static unsigned char PSC316DefrostRunTiming[2]={0,0};''')
    rep(p,'PSC316DefrostFirstStartAt=0xffff;', 'PSC316DefrostFirstStartAt=0xffff;PSC316DefrostFirstStartTick=0;',count=5)
    # First replacement includes the declaration too; valid initialized scalar declarations remain separate.
    raw=updates[p]
    raw=raw.replace(b'static unsigned int PSC316DefrostFirstStartAt=0xffff;PSC316DefrostFirstStartTick=0;',b'static unsigned int PSC316DefrostFirstStartAt=0xffff;')
    updates[p]=raw
    rep(p,'PSC316DefrostRunTime[i]=0;', '''PSC316DefrostRunTime[i]=0;
            PSC316DefrostRunTick[i]=0;PSC316DefrostRunMs[i]=0;PSC316DefrostRunTiming[i]=0;''',count=4)
    rep(p,'\t\tPSC316DefrostState=1;\n\t\tPSC316DefrostStateTime=0;', '\t\tPSC316DefrostState=1;\n        PSC316DefrostActiveTick=Systick_1ms;\n\t\tPSC316DefrostStateTime=0;')
    rep(p,'if(PSC316DefrostStarted[i]) PSC316DefrostFirstStartAt=0;', '''if(PSC316DefrostStarted[i])
                {
                    PSC316DefrostFirstStartAt=0;
                    PSC316DefrostFirstStartTick=Systick_1ms;
                    PSC316DefrostRunTick[i]=Systick_1ms;
                    PSC316DefrostRunTiming[i]=1;
                }''')
    rep(p,'PSC316DefrostStateTime+=uc1s;', 'PSC316DefrostStateTime=(unsigned int)((Systick_1ms-PSC316DefrostActiveTick)/1000U);')
    rep(p,'''\t\t\t\tif(ActualRun[i])
\t\t\t\t{
\t\t\t\t\tPSC316DefrostStarted[i]=1;
\t\t\t\t\tPSC316DefrostRunTime[i]+=uc1s;
\t\t\t\t\tif(PSC316DefrostRunTime[i]>20000) PSC316DefrostRunTime[i]=20000;
\t\t\t\t\tAnyStarted=1;
\t\t\t\t\tif(PSC316DefrostFirstStartAt==0xffff)
\t\t\t\t\t\tPSC316DefrostFirstStartAt=PSC316DefrostStateTime;
\t\t\t\t}''', '''                if(ActualRun[i] && !PSC316DefrostEnded[i])
                {
                    PSC316DefrostStarted[i]=1;
                    if(PSC316DefrostRunTiming[i])
                    {
                        uint64_t delta=Systick_1ms-PSC316DefrostRunTick[i];
                        if(delta > 20000000U-PSC316DefrostRunMs[i])PSC316DefrostRunMs[i]=20000000U;
                        else PSC316DefrostRunMs[i]+=(uint32_t)delta;
                    }
                    PSC316DefrostRunTick[i]=Systick_1ms;
                    PSC316DefrostRunTiming[i]=1;
                    PSC316DefrostRunTime[i]=PSC316DefrostRunMs[i]/1000U;
                    AnyStarted=1;
                    if(PSC316DefrostFirstStartAt==0xffff)
                    {
                        PSC316DefrostFirstStartAt=PSC316DefrostStateTime;
                        PSC316DefrostFirstStartTick=Systick_1ms;
                    }
                }
                else PSC316DefrostRunTiming[i]=0;''')
    rep(p,'(PSC316DefrostStateTime>=PSC316DefrostFirstStartAt+30)', '(Systick_1ms-PSC316DefrostFirstStartTick>=30000U)')
    diffs=[]
    for name,after in updates.items():
        before=(R/name).read_bytes();dest=OUT/'source_backup'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(before);(R/name).write_bytes(after)
        diffs.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V12.58',tofile=name+' V12.59'))
    (DAY/'source_changes.diff').write_text(''.join(diffs).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')

def patch_condition_holds():
    path=R/'PSC316RK-V12-外机/WELLTHINKER/User/DefAction.c';raw=path.read_bytes()
    if b'NormalEnvLowTick' in raw:return
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    def rep(a,z):
        nonlocal raw
        a=a.encode('ascii').replace(b'\n',b'\r\n');z=z.encode('ascii').replace(b'\n',b'\r\n')
        assert raw.count(a)==1,(raw.count(a),a);raw=raw.replace(a,z)
    rep('static unsigned int FinLowCount[5]={0};', '''static unsigned int FinLowCount[5]={0};
    /* Full condition holds; first global second pulse is not a full second. */
    static uint64_t NormalEnvLowTick=0,FinLowTick[2]={0,0};
    static unsigned char NormalEnvLowTiming=0,FinLowTiming[2]={0,0};''')
    rep('''\t\tNormalEnvLowCount=0;
\t\tfor(i=0;i<2;i++) FinLowCount[i]=0;''','''        NormalEnvLowCount=0;NormalEnvLowTiming=0;
        for(i=0;i<2;i++){FinLowCount[i]=0;FinLowTiming[i]=0;}''')
    rep('''\t\tNormalEnvLowCount += uc1s;
\t\tif(NormalEnvLowCount >= 60) NormalEnvLowCount = 60;
\t}
\telse NormalEnvLowCount = 0;''','''        if(!NormalEnvLowTiming){NormalEnvLowTick=Systick_1ms;NormalEnvLowTiming=1;}
        if(Systick_1ms-NormalEnvLowTick>=60000U)NormalEnvLowCount=60;
        else NormalEnvLowCount=(unsigned int)((Systick_1ms-NormalEnvLowTick)/1000U);
    }
    else {NormalEnvLowCount=0;NormalEnvLowTiming=0;}''')
    rep('''\t\t\tFinLowCount[i] += uc1s;
\t\t\tif(FinLowCount[i] >= 30) FinLowCount[i] = 30;
\t\t}
\t\telse FinLowCount[i] = 0;''','''            if(!FinLowTiming[i]){FinLowTick[i]=Systick_1ms;FinLowTiming[i]=1;}
            if(Systick_1ms-FinLowTick[i]>=30000U)FinLowCount[i]=30;
            else FinLowCount[i]=(unsigned int)((Systick_1ms-FinLowTick[i])/1000U);
        }
        else {FinLowCount[i]=0;FinLowTiming[i]=0;}''')
    path.write_bytes(raw)
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    diff=[]
    for rel in ('PSC316RK-V12-外机/WELLTHINKER/User/User.h','PSC316RK-V12-外机/WELLTHINKER/User/DefAction.c'):
        before=(OUT/'source_backup'/rel).read_bytes();after=(R/rel).read_bytes()
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=rel+' V12.58',tofile=rel+' V12.59'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')

def main():
    if not OUT.exists():prepare()
    patch_condition_holds()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT;art=b.build(*b.PROJECTS[1][:-1],'12.59',False,incremental=True)
    for ext in ('hex','axf'):
        name=f'PSC330_V10.83_PRODUCTION.{ext}';shutil.copy2(OLD/name,OUT/'PRODUCTION'/name);art[name]=sha(OUT/'PRODUCTION'/name)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.83','316':'12.59'},source_inventory=inventory(),artifacts=art,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('V12.59 BUILD PASS',flush=True)

if __name__=='__main__':main()
