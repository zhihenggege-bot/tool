"""Read current production ARM protection recovery; no hardware or source edits."""
import json
from build_lp_reset_v1264_20261203 import DAY,OUT,inventory
from test_lp_reset_v1264_20261203 import fixture
from test_defrost_lifecycle_arm import Firmware
from audit_dx_safety_arm_20261130 import defaults


def main():
    assert inventory()==json.loads((OUT/'PRODUCTION/manifest.json').read_text('utf8'))['source_inventory']
    rows=[]
    for kind in ('both_low_pressure','both_exhaust_probes','ambient_probe'):
        f=fixture();f.p(99,1);f.p(152,0);f.p(153,0)
        if kind=='both_low_pressure':f.p(600,1);f.p(601,1)
        elif kind=='both_exhaust_probes':
            for ch in (9,10):f.var('SensorStatus',1,ch,1)
            for _ in range(50):f.call('SensorErrAction')
        else:
            f.var('SensorStatus',1,6,1)
            for _ in range(50):f.call('SensorErrAction')
        f.call('ErrorProcess')
        before=dict(comp_faults=[f.p(800),f.p(801)],unit_fault=f.var('UnitLevelFault'),
                    faults={str(a):f.p(a) for a in (600,601,612,615,616)})
        assert before['comp_faults']==[1,1] and before['unit_fault']==1,(kind,before)
        for c in (0,1):f.var('CompRunTime',0,c,4)
        for ch in (6,9,10):f.var('SensorStatus',0,ch,1)
        # Do not send a reset. Normal raw input recovery and one protection scan.
        f.call('SensorErrAction');f.call('CompErrAction');f.call('ErrorProcess')
        after=dict(comp_faults=[f.p(800),f.p(801)],unit_fault=f.var('UnitLevelFault'),
                   reset_command=f.p(1402),faults={str(a):f.p(a) for a in (600,601,612,615,616)})
        assert after['comp_faults']==[0,0] and after['unit_fault']==0 and after['reset_command']==0,(kind,after)
        rows.append(dict(case=kind,before=before,after_input_recovery_without_reset=after,
            conclusion='unit-level fault clears automatically; no all-compressors-failed reset latch'))
    # Temperature protection is an existing compressor-protection auto-recovery
    # example, different from the latched compressor overload/mechanicalHP path.
    f=fixture();f.p(28,1100);f.p(29,900);f.p(1433,1200)
    for _ in range(30):f.call('UnitTempErr')
    assert f.p(602)==1
    before=f.p(602);f.p(1433,850);f.call('UnitTempErr')
    assert f.p(602)==0
    rows.append(dict(case='exhaust_high_temperature',before=before,
        after_cooling_without_reset=f.p(602),conclusion='before three-event latch, high exhaust auto-clears below recovery temperature'))
    q=dict(hardware_access=False,firmware_changed=False,current_source_matches_manifest=True,
        image=str(OUT/'PRODUCTION/PSC316_V12.64_PRODUCTION.axf'),rows=rows,
        note='These are observed differences, not all requirements passed. Board evidence separately proves LP raw-terminal trip about8s due to3s DI+5s confirmation. No new board run in this audit.')
    (DAY/'4.6保护符合性补充核对_ARM.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(q,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
