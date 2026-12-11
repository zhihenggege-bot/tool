"""Offline current ARM diagnosis; never connects, resets or writes hardware."""
import json
from board_defrost_supplement_20261127 import OUT,ROOT,d,inventory
from test_defrost_lifecycle_arm import Firmware


def main():
    image=OUT/'PRODUCTION/PSC330_V10.82_PRODUCTION.axf'
    f=Firmware(image)
    # W5070Disp writes the peripheral SRAM bit-band alias Pcoil; explicitly map
    # that emulation region. It is unrelated to board command permissions.
    f.uc.mem_map(0x22000000,0x100000)
    f.p(214,5);f.p(388,4);f.p(1300,0);f.p(709,2);f.p(236,1)
    records=[]
    for unit in range(1,5):
        for comp in range(2):
            addr=1323+2*(unit-1)+comp
            for value,status,legacy in ((1,3,572),(2,4,573)):
                for u in range(1,5):
                    for c in range(2):f.field(True,u,'HandDef',c,0)
                for a in range(1323,1331):f.p(a,0)
                f.p(540,unit);f.p(570,comp+1);f.p(572,0);f.p(573,0)
                f.field(False,unit,'CompStatus',comp,status)
                # Diagnostic input injection bypasses transport only inside the
                # emulator; it proves whether a downstream consumer exists.
                allowed=f.call('ParamCanWriteFromHMI',addr,value)
                f.p(addr,value);f.call('W5070Disp')
                r=dict(unit=unit,comp=comp+1,address=addr,value=value,status=status,
                    permission=allowed,new_input_after_scan=f.p(addr),
                    new_pending=f.field(True,unit,'HandDef',comp))
                f.p(addr,0);f.p(legacy,1);f.call('W5070Disp')
                r.update(legacy_input=legacy,legacy_input_after_scan=f.p(legacy),legacy_pending=f.field(True,unit,'HandDef',comp))
                r['root_cause_confirmed']=(r['permission']==0 and r['new_input_after_scan']==value and
                    r['new_pending']==0 and r['legacy_input_after_scan']==0 and r['legacy_pending']==value)
                records.append(r)
    result=dict(at=d.now(),scope='Current actual330ARM permission and W5070Disp comparison; no hardware changes',
        image_sha256=d.sha(image),source_inventory=inventory(),cases=records,
        confirmed=all(r['root_cause_confirmed'] for r in records),
        root_causes=['No allow branch for1323..1330 in ParamCanWriteFromHMI, falls through return0',
            'No consumer maps1323..1330 into UnitWriteStatus[u].HandDef[c]; W5070Disp supports only old572/573 selection path'],
        hardware_cross_reference='四组手动化霜命令入口补测_20261127/结果.json:24 actualFC6/FC16 requests rejected with normal reads; connected boards unchanged')
    folder=ROOT/'测试证据/四组手动化霜命令入口补测_20261127'
    path=folder/'当前ARM双重缺失根因核对.json';assert not path.exists()
    path.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    print('ROOT CONFIRMED',result['confirmed'],'actualARM comparisons',len(records))


if __name__=='__main__':main()
