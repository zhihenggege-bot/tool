"""Normal stop then deploy330 only; record all preparation and old parameters."""
import json
import time
import deploy_production_v1064_v1246_20261118 as d
from build_pid_zero_v1086_20261201 import R,OUT,DAY,OLD


def main():
    path=DAY/'烧录前正常停机.json'
    assert not path.exists(),'Keep original stop evidence'
    q=dict(started=d.now(),authorization='既然确定是问题 那就开始吧',samples=[],passed=False)
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    c=d.client()
    try:
        q['original_config']={str(a+i):v for a,n in ((0,125),(125,125),(250,125),(375,125),(1298,1),(1345,1))
                              for i,v in enumerate(c.read_holding_registers(1,a,n))}
        assert c.read_holding_registers(1,1300,1)==[0]
        c.write_single_register(1,398,0);q['stop_requested_at']=d.now();save()
        deadline=time.monotonic()+240;notice=0
        while True:
            z=dict(at=d.now(),registers={str(a):c.read_holding_registers(1,a,n)
                     for a,n in ((398,1),(709,2),(1555,2),(1625,2),(1600,1),(1670,1))})
            q['samples'].append(z);save()
            if z['registers']['709'][0]==0 and not any(z['registers']['1555']+z['registers']['1625']):break
            assert time.monotonic()<deadline,'Normal stop timeout; do not flash'
            if time.monotonic()-notice>25:print('NORMAL STOP WAIT',z,flush=True);notice=time.monotonic()
            time.sleep(1)
        q.update(passed=True,finished=d.now());save()
    finally:c.close()
    # Produce a concrete standalone deployment script from the tested330-only
    # procedure, updating every artifact/version/backup label explicitly.
    source=(R/'tools/deploy_pressure_polarity_v1085_20261201.py').read_text('utf8')
    source=source.replace('pressure_polarity_v1085_20261201','pid_zero_v1086_20261201')
    source=source.replace('压差极性统一_V1085_20261201','PID零需求误加载修复_V1086_20261201')
    source=source.replace("ROOT/'.codex-tmp/s02_s04_v1084_v1260_20261201/PRODUCTION/PSC330_V10.84_PRODUCTION.hex'",
                          "ROOT/'.codex-tmp/pressure_polarity_v1085_20261201/PRODUCTION/PSC330_V10.85_PRODUCTION.hex'")
    source=source.replace('PSC330_V10.85_PRODUCTION.hex\'\nUID', 'PSC330_V10.86_PRODUCTION.hex\'\nUID')
    source=source.replace('330_V1084_before','330_V1085_before')
    source=source.replace('330 V10.85','330 V10.86').replace('[330,10,85,2026','[330,10,86,2026')
    source=source.replace('烧录并验证！手动反转极性验证','既然确定是问题 那就开始吧；330 PID零需求与待启动撤销')
    dest=R/'tools/deploy_pid_zero_v1086_20261201.py'
    assert not dest.exists()
    dest.write_text(source,'utf8')
    print('STOPPED; deployment procedure prepared',flush=True)


if __name__=='__main__':main()
