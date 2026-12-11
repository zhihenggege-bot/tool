"""Narrow330 zero-demand/pending-start fix; preserve byte encoding and316."""
import difflib
import json
import build_timing_profiles as b
from build_normal_stop_v1070_20261119 import inventory
from deploy_production_v1064_v1246_20261118 import sha

R=b.ROOT
OUT=R/'.codex-tmp/pid_zero_v1086_20261201'
DAY=R/'测试证据/PID零需求误加载修复_V1086_20261201'
OLD=R/'.codex-tmp/pressure_polarity_v1085_20261201/PRODUCTION'


def prepare():
    manifest=json.loads((OLD/'manifest.json').read_text('utf8'))
    # Prior inline build recorded UTF8 paths decoded as GBK; normalize only
    # the in-memory lookup, retain the original manifest as evidence.
    for name,digest in manifest['source_inventory'].items():
        actual=R/name
        if not actual.exists():actual=R/name.encode('gbk').decode('utf8')
        assert sha(actual)==digest,actual
    OUT.mkdir();DAY.mkdir(parents=True,exist_ok=True)
    (OUT/'source_before.json').write_text(json.dumps(inventory(),indent=2),'utf8')
    updates={}
    def replace(path,old,new):
        raw=updates.get(path,(R/path).read_bytes())
        nl=b'\r\n' if b'\r\n' in raw else b'\n'
        old,new=(s.encode('ascii').replace(b'\n',nl) for s in (old,new))
        assert raw.count(old)==1,(path,old)
        updates[path]=raw.replace(old,new)
    header='PSC330RK-V10-内机/User/UserHead/User.h'
    energy='PSC330RK-V10-内机/User/UserSrc/NergryAdjust.c'
    comp='PSC330RK-V10-内机/User/UserSrc/CompAction.c'
    replace(header,'#define PSC330_VERSION_MINOR        85','#define PSC330_VERSION_MINOR        86')
    replace(header,'void CompCancelPendingStarts(void);',
            'void CompCancelPendingStarts(void);\nvoid CompCancelExcessPendingStarts(unsigned int target);')
    replace(energy,
        '\t\tif((n1000 <= 0) && (maxComp > 0))target = 1;\n\t\telse target = IndoorCompTargetFromN(n1000, maxComp, keepOne);',
        '\t\t/* V10.86: a positive fractional delta must not manufacture one\n'
        '\t\t   compressor at N=0. Only configured reheat retains its minimum. */\n'
        '\t\ttarget = IndoorCompTargetFromN(n1000, maxComp, keepOne);')
    replace(energy,
        '\telse target = IndoorRunningCompNum(); /* Z=0 holds actual count, including N=0 with reheat. */\n\tCompNumSet = target;',
        '\telse target = IndoorRunningCompNum(); /* Z=0 holds actual count, including N=0 with reheat. */\n'
        '\t/* A new PID decision can withdraw unused startup capacity before\n'
        '\t   CompRequestPending() blocks normal load/unload scheduling.\n'
        '\t   Z=0 keeps an existing preparation; it is not a new unload order. */\n'
        '\tif(zsign != 0)CompCancelExcessPendingStarts(target);\n'
        '\tCompNumSet = target;')
    replace(comp,'static unsigned char CompCanUnload(unsigned int module, unsigned int comp)\n{',
        '''/* V10.86: reconcile only not-yet-running normal PID starts. Running
   and defrost circuits retain their requests and original minimum-run logic.
   Keep the existing candidate order when only part of the pending capacity
   is still needed. Do not turn Z=0 into a withdrawal (caller filters it). */
void CompCancelExcessPendingStarts(unsigned int target)
{
    unsigned int module, comp, running = 0, remaining;
    if(SysStep != 2)return;
    for(module=1;(module<ModuleNumSet)&&(module<=4);module++)
    {
        if(UnitCommErr[module])continue;
        for(comp=0;comp<2;comp++)
        {
            if(CompIsRunningStatus(module,comp) ||
               UnitReadStatus[module].CompStatus[comp]==4)running++;
        }
    }
    remaining = (target > running) ? target - running : 0;
    for(module=1;(module<ModuleNumSet)&&(module<=4);module++)
    {
        /* A missing peer is not evidence that its compressor is stopped. */
        if(UnitCommErr[module] || OutdoorIsDefrosting(module))continue;
        for(comp=0;comp<2;comp++)
        {
            if(CompIsRunningStatus(module,comp) ||
               UnitReadStatus[module].CompStatus[comp]==4)continue;
            if(!UnitWriteStatus[module].CompControl[comp])continue;
            if(remaining){remaining--;continue;}
            UnitWriteStatus[module].CompControl[comp]=0;
            UnitWriteStatus[module].CompVVFfre[comp]=0;
            CompPrepareMask[module] &= (unsigned char)~(1U<<comp);
            CompStartTracked[module][comp]=0;
            CompStartConfirmed[module][comp]=0;
        }
    }
}

static unsigned char CompCanUnload(unsigned int module, unsigned int comp)
{''')
    diff=[]
    for name,after in updates.items():
        before=(R/name).read_bytes()
        dest=OUT/'source_backup'/name;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(before)
        (R/name).write_bytes(after)
        diff.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),
                    after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' V10.85',tofile=name+' V10.86'))
    (DAY/'source_changes.diff').write_text(''.join(diff).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


def main():
    if not OUT.exists():prepare()
    assert inventory()==json.loads((OUT/'source_after.json').read_text('utf8'))
    b.OUT=OUT
    artifacts=b.build(*b.PROJECTS[0][:-1],'10.86',False,incremental=True)
    (OUT/'PRODUCTION/manifest.json').write_text(json.dumps(dict(profile='PRODUCTION',versions={'330':'10.86','316_unchanged':'12.60'},
        source_inventory=inventory(),artifacts=artifacts,flashed=False,hardware_tested=False),indent=2),'utf8')
    print('330 V10.86 BUILD PASS;316 unchanged',flush=True)


if __name__=='__main__':main()
