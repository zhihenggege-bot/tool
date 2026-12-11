"""V10.81: address21 is required only by configured condenser reheat."""
import json
import shutil
import difflib
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory
from deploy_production_v1064_v1246_20261118 import sha

R=b.ROOT;OUT=R/'.codex-tmp/valveboard_gate_v1081_20261126';DAY=R/'测试证据/扩展板启用条件修复_V1081_20261126'
OLD=R/'.codex-tmp/factory_fix_v1080_20261126/PRODUCTION'

def prepare():
    old=json.loads((OLD/'manifest.json').read_text('utf8'));assert old['source_inventory']==inventory()
    OUT.mkdir();DAY.mkdir(parents=True,exist_ok=True);(OUT/'source_before.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    updates={}
    def rep(path,a,z):
        raw=updates.get(path,(R/path).read_bytes());nl=b'\r\n' if b'\r\n' in raw else b'\n';a=a.encode('ascii').replace(b'\n',nl);z=z.encode('ascii').replace(b'\n',nl)
        assert raw.count(a)==1,(path,a);updates[path]=raw.replace(a,z)
    h='PSC330RK-V10-内机/User/UserHead/User.h';p='PSC330RK-V10-内机/User/UserSrc/modulecontrol.c'
    rep(h,'#define PSC330_VERSION_MINOR        80','#define PSC330_VERSION_MINOR        81')
    rep(p,'    /* No valve controller is installed in this configuration. Do not create\n       transactions to absent address 21: their timeout/drain starves 316 polls. */\n    if(ModuleNum==ModuleNumSet+1 && !CondReheat && ModuleNumSet<=3)',
        '    /* V10.81: all eight indoor EEVs use local MT1..MT8 outputs.\n       Address21 is needed only for configured condenser-reheat valves;\n       outdoor station count alone must not require an expansion board. */\n    if(ModuleNum==ModuleNumSet+1 && !CondReheat)')
    rep(p,'if((Valvecount[0]>=10)&&(CondReheat||(ModuleNumSet>=4)))','if((Valvecount[0]>=10)&&CondReheat)')
    rep(p,'if((CondReheat==0)&&(ModuleNumSet<=3))','if(CondReheat==0)')
    diff=[]
    for name,after in updates.items():
        before=(R/name).read_bytes();dest=OUT/'source_backup'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(before);(R/name).write_bytes(after)
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.80',tofile=name+' V10.81'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8');(OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')

def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT;art=b.build(*b.PROJECTS[0][:-1],'10.81',False,incremental=True)
    for ext in ('hex','axf'):
        name=f'PSC316_V12.58_PRODUCTION.{ext}';shutil.copy2(OLD/name,OUT/'PRODUCTION'/name);art[name]=sha(OUT/'PRODUCTION'/name)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.81','316':'12.58'},source_inventory=inventory(),artifacts=art,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('V10.81 BUILD PASS',flush=True)

if __name__=='__main__':main()
