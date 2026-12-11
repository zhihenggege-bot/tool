"""Offline ARM phase comparison for the observed dual-fixed-fan interruption.

No connected hardware. Executes the exact V12.61 OutdoorBoardFanControl ARM
function with normal request->running transitions. The1-second pulse phase is
the only difference between cases; no source code is changed.
"""
import hashlib
import json
from pathlib import Path
from test_defrost_lifecycle_arm import Firmware

R=Path(__file__).resolve().parents[1]
DAY=R/'测试证据/当前配置冷热全流程_20261202'
IMAGE=R/'.codex-tmp/fan_clock_v1261_20261202/PRODUCTION/PSC316_V12.61_PRODUCTION.axf'


def run(start_ms):
    f=Firmware(IMAGE)
    f.var('BoardAddressSet',1)
    for a,v in {1:0,107:2,165:0,166:1,172:300,173:150,179:30,180:30,
                181:60,1400:1,1422:265,1431:92,1432:96}.items():f.p(a,v)
    for n,v in [('OutdoorFanLastWorkMode',0),('OutdoorFanLastUnitType',0),
                ('OutdoorFanLastType',1),('OutdoorFanLastPressureMode',2)]:f.var(n,v)
    f.var('OutdoorFanTotalRun',1000,1,4)
    rows=[];edges=[];last=None
    for i in range(1101):
        now=i*100
        f.var('Systick_1ms',100000+now);f.var('uc1s',int(i%10==0))
        if now>=start_ms:f.var('Comp',1,0,1);f.var('output',1,0,1)
        f.call('OutdoorBoardFanControl')
        for ch,a in [(2,872),(3,874)]:f.var('output',f.p(a),ch,1)
        z=dict(elapsed_ms=now,first_compressor_running=now>=start_ms,uc1s=int(i%10==0),
               fans=[f.p(872),f.p(874)],stage=f.var('OutdoorTypeIHighStage'),
               env_count=f.var('OutdoorTypeIEnvHighCount'),handover=f.var('OutdoorFanHandoverHold'))
        if z['fans']!=last:edges.append(z);last=z['fans']
        if i%10==0 or start_ms-200<=now<=start_ms+200:rows.append(z)
    reductions=[e for e in edges if e['elapsed_ms']>start_ms and sum(e['fans'])<2]
    return dict(compressor_start_ms=start_ms,first_running_scan_has_uc1s=start_ms%1000==0,
                poststart_fan_reduction=bool(reductions),edges=edges,trace=rows)


def main():
    cases=[run(t) for t in (17000,17100,17500,17700,17900,18000)]
    q=dict(hardware_access=False,image=str(IMAGE.relative_to(R)),
           image_sha256=hashlib.sha256(IMAGE.read_bytes()).hexdigest(),
           case=__doc__,cases=cases,
           phase_dependency_reproduced=all(c['poststart_fan_reduction'] != c['first_running_scan_has_uc1s'] for c in cases),
           source_root='OutdoorFanTypeI requires a positive debounce counter to retain handover; '
                       'first running scan with uc1s=0 leaves that counter0 and cancels the hold. '
                       'The stage reaches two fans after30seconds, but a fan may already have '
                       'stopped and must now wait the normal30-second minimum stop.')
    assert q['phase_dependency_reproduced']
    (DAY/'风机交接ARM六组对照.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps({k:v for k,v in q.items() if k!='cases'},ensure_ascii=False,indent=2))
    for c in cases:print(c['compressor_start_ms'],c['first_running_scan_has_uc1s'],c['poststart_fan_reduction'],c['edges'])


if __name__=='__main__':main()
