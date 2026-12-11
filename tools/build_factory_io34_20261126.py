"""Extend the existing cabinet inspection bridge to four outdoor stations."""
import difflib
import json
import shutil
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory

R=b.ROOT
OUT=R/'.codex-tmp/factory_io34_v1079_20261126'
DAY=R/'测试证据/外机34点检_V1079_20261126'
BASE=R/'.codex-tmp/factory_io_v1078_v1258_20261126/PRODUCTION'

def prepare():
    OUT.mkdir();DAY.mkdir(parents=True,exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    changes={}
    def rep(path,old,new):
        raw=changes.get(path,(R/path).read_bytes());nl=b'\r\n' if b'\r\n' in raw else b'\n'
        a=old.encode('ascii').replace(b'\n',nl);z=new.encode('ascii').replace(b'\n',nl)
        assert raw.count(a)==1,(path,old)
        changes[path]=raw.replace(a,z)
    h='PSC330RK-V10-内机/User/UserHead/User.h'
    rep(h,'ParameterSize         2892','ParameterSize         2908')
    rep(h,'#define PSC330_VERSION_MINOR        78','#define PSC330_VERSION_MINOR        79')
    rep(h,'#define PSC316_DEBUG_UNIT2_END\t1317',
        '#define PSC316_DEBUG_UNIT2_END\t1317\n'
        '/* Four-unit factory DO commands; volatile RAM, never saved. */\n'
        '#define PSC316_DEBUG_UNIT3_BASE 2892\n'
        '#define PSC316_DEBUG_UNIT4_BASE 2900\n'
        '#define PSC316_DEBUG_EXT_END    2908 /* exclusive */')
    a='PSC330RK-V10-内机/User/UserSrc/UserAction.c'
    rep(a,'\tfor(i=0;i<8;i++)Parameter[1310+i] = 0;',
        '\tfor(i=0;i<8;i++)Parameter[1310+i] = 0;\n'
        '\tfor(i=PSC316_DEBUG_UNIT3_BASE;i<PSC316_DEBUG_EXT_END;i++)Parameter[i] = 0;')
    m='PSC330RK-V10-内机/User/modbus/modbus.c'
    rep(m,'\tif((addr >= HandD) && (addr <= (HandD + 18)))return HMIWriteEngineeringAreaOK(addr, value);',
        '\tif((addr >= HandD) && (addr <= (HandD + 18)))return HMIWriteEngineeringAreaOK(addr, value);\n'
        '    if(addr>=PSC316_DEBUG_UNIT3_BASE && addr<PSC316_DEBUG_EXT_END)\n'
        '        return SysStep==0 && HandDebug==1 && (value==0 || value==1);')
    c='PSC330RK-V10-内机/User/UserSrc/modulecontrol.c'
    rep(c,'/* Per-unit manual block: [1302..1309] -> unit1, [1310..1317] -> unit2. */',
        '/* Per-unit cabinet DO: units1/2 legacy, units3/4 extended RAM. */')
    rep(c,'\t\t\t\telse if(DebugTarget == 2)BroadcastValue = Parameter[1310+(j-2)];',
        '\t\t\t\telse if(DebugTarget == 2)BroadcastValue = Parameter[1310+(j-2)];\n'
        '\t\t\t\telse if(DebugTarget == 3)BroadcastValue = Parameter[PSC316_DEBUG_UNIT3_BASE+(j-2)];\n'
        '\t\t\t\telse if(DebugTarget == 4)BroadcastValue = Parameter[PSC316_DEBUG_UNIT4_BASE+(j-2)];')
    diff=[]
    for path,after in changes.items():
        before=(R/path).read_bytes();p=OUT/'source_backup'/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(before)
        (R/path).write_bytes(after)
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=path+' before',tofile=path+' after'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')

def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT
    artifacts=b.build(*b.PROJECTS[0][:-1],'10.79',False,incremental=True)
    for ext in ('hex','axf'):
        n=f'PSC316_V12.58_PRODUCTION.{ext}';shutil.copy2(BASE/n,OUT/'PRODUCTION'/n)
        artifacts[n]=b.hashlib.sha256((OUT/'PRODUCTION'/n).read_bytes()).hexdigest()
    q=dict(versions={'330':'10.79','316':'12.58'},profile='PRODUCTION',source_inventory=inventory(),artifacts=artifacts,flashed=False,hardware_tested=False)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(q,indent=2),'utf8')
    print('FOUR UNIT FACTORY BUILD PASS',flush=True)

if __name__=='__main__':main()
