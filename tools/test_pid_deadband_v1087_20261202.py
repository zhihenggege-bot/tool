"""Old/new actual ARM regressions for zero demand and pending PID starts."""
import json
import traceback
from test_defrost_lifecycle_arm import Firmware
from build_pid_deadband_v1087_20261202 import R,OUT,DAY
OLD=R/'.codex-tmp/pressure_polarity_v1085_20261201/PRODUCTION'
from deploy_production_v1064_v1246_20261118 import sha

IMAGE=OUT/'PRODUCTION/PSC330_V10.87_PRODUCTION.axf'
PREVIOUS=OLD/'PSC330_V10.85_PRODUCTION.axf'
CAPTURE=R/'测试证据/外机风机反复启停捕捉_20261201/连续捕捉_1796117845731658100.jsonl'
Q=dict(hardware_access=False,checks=[],passed=False)


def ck(label,actual,expected):
    q=dict(label=label,actual=actual,expected=expected,passed=actual==expected)
    Q['checks'].append(q)
    assert q['passed'],q


def fixture(image=IMAGE,mode=0,reheat=False):
    f=Firmware(image)
    with CAPTURE.open(encoding='utf8') as stream:
        base=next(json.loads(l) for l in stream if json.loads(l)['kind']=='330')
    for a,v in base['parameters'].items():f.p(int(a),v)
    for a,v in {1:mode,236:mode,709:2,214:5,127:int(reheat),332:int(reheat),738:123,739:160}.items():f.p(a,v)
    for a in range(250,258):f.p(a,1)
    f.var('uc100ms',1)
    for m in range(1,5):
        f.var('PSC316SetValid',1,m-1,1)
        f.field(False,m,'Version',0,316)
        f.field(False,m,'Version',1,12)
        f.field(False,m,'Version',2,60)
        f.field(False,m,'CompRuntimeValid',value=1,width=1)
    return f


def step(f,error,mode=0):
    f.p(738,160+error if mode==0 else 160-error);f.p(739,160)
    for _ in range(50):f.call('SysNergryAction_PID')
    return [f.p(880),f.p(881)]


def requests(f):return [f.field(True,m,'CompControl',c) for m in range(1,5) for c in (0,1)]


def numerical():
    f=fixture(PREVIOUS)
    values=[step(f,e) for e in (-37,-37,-35,-36,-37,-35,-36)]
    ck('old ARM reproduces N0 target1 twice',[values[i] for i in (2,5)],[[0,1],[0,1]])
    for mode in (0,1):
        f=fixture(mode=mode)
        # Same production gains in both directions for symmetric arithmetic.
        for a in (426,427,428):f.p(a,f.p(a-10))
        values=[step(f,e,mode) for e in (-37,-37,-35,-36,-37,-35,-36)]
        ck(f'mode{mode} zero-demand capture sequence stays zero',values,[[0,0]]*7)
        for e in [-36,-37,-35,-36]*30:
            ck(f'mode{mode} repeated no-demand jitter',step(f,e,mode),[0,0])
        f=fixture(mode=mode)
        ck(f'mode{mode} true positive demand retains startup',step(f,25,mode),[300,3])
    for keep in (0,1):
        f=fixture(reheat=bool(keep))
        for fn in ('IndoorCompTargetFromN','IndoorCompTargetDn'):
            ck(f'{fn} N0 reheat{keep}',f.call(fn,0,8,keep),keep)
        if keep:
            ck('valid reheat positive fractional delta preserves one',
               [step(f,e) for e in (-37,-37,-35)][-1],[0,1])
    for n in (1,100,125,126,500,1000):
        f=fixture()
        ck(f'positive N{n} roundup',f.call('IndoorCompTargetFromN',n,8,0),(n*8+999)//1000)
        ck(f'negative delta N{n} floor',f.call('IndoorCompTargetDn',n,8,0),n*8//1000)


def pending():
    for target in range(9):
        f=fixture()
        for m in range(1,5):
            for c in (0,1):
                f.field(True,m,'CompControl',c,1);f.field(True,m,'CompVVFfre',c,50)
        f.call('CompCancelExcessPendingStarts',target)
        ck(f'four units pending capacity target{target}',requests(f),[1]*target+[0]*(8-target))
        ck(f'cancelled frequencies target{target}',[f.field(True,m,'CompVVFfre',c) for m in range(1,5) for c in (0,1)][target:],[0]*(8-target))
    f=fixture()
    for m in range(1,5):
        for c in (0,1):f.field(True,m,'CompControl',c,1)
    f.field(False,1,'CompStatus',0,2);f.field(False,1,'CompStatus',1,3)
    f.field(False,2,'CompStatus',0,4)
    f.call('CompCancelExcessPendingStarts',0)
    ck('running/capacity/defrost states retain requests',requests(f)[:3],[1,1,1])
    for phase in (8,7):
        f=fixture()
        f.field(False,1,'CanDefrost',0,phase)
        f.field(True,1,'CompControl',0,1)
        f.call('CompCancelExcessPendingStarts',0)
        ck(f'defrost phase{phase} eligibility uses existing lifecycle',requests(f)[0],1)
    f=fixture();f.var('UnitCommErr',1,1,2);f.field(True,1,'CompControl',0,1)
    f.call('CompCancelExcessPendingStarts',0)
    ck('missing feedback does not prove stopped',requests(f)[0],1)
    f=fixture()
    for e in (-37,-37):step(f,e)
    f.field(True,1,'CompControl',0,1);f.field(True,1,'CompVVFfre',0,50)
    ck('negative PID decision remains target0',step(f,-38),[0,0])
    ck('negative PID decision cancels pending before scheduler',requests(f),[0]*8)
    f=fixture()
    for e in (0,0):step(f,e)
    f.field(True,1,'CompControl',0,1)
    step(f,0)
    ck('Z0 holds actual0 and cancels surplus idle preparation',requests(f)[0],0)
    old=fixture(PREVIOUS)
    for e in (-37,-37):step(old,e)
    old.field(True,1,'CompControl',0,1)
    step(old,-38);old.call('CompMainAction')
    ck('old pending return retains withdrawn demand request',requests(old)[0],1)


def guards():
    for mode in (0,1):
        f=fixture(mode=mode)
        f.field(False,1,'CompStatus',0,2);f.field(True,1,'CompControl',0,1)
        for secs,want in ((0,0),(179,0),(180,1)):
            f.var('CompMinRunCount',secs,2,4)
            f.call('CompCancelExcessPendingStarts',0)
            ck(f'mode{mode} running request not cancelled at{secs}s',requests(f)[0],1)
            ck(f'mode{mode} unload minimum run at{secs}s',f.call('CompCanUnload',1,0),want)
    # Compare unchanged candidate gates to the exact deployed old machine code.
    for mode in (0,1):
        for seconds in (0,119,120,121):
            ans=[]
            for image in (PREVIOUS,IMAGE):
                f=fixture(image,mode)
                f.var('CompMinStopCount',seconds,2,4)
                ans.append(f.call('CompCanLoad',1,0))
            ck(f'mode{mode} min-stop gate{seconds}s old/new',ans[1],ans[0])


def main():
    try:
        Q.update(old_sha256=sha(PREVIOUS),new_sha256=sha(IMAGE))
        numerical();pending();guards()
        Q.update(passed=True,count=len(Q['checks']))
    except BaseException:Q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM验证.json').write_text(json.dumps(Q,ensure_ascii=False,indent=2),'utf8')
    print('ARM PASS',Q['count'],flush=True)


if __name__=='__main__':main()
