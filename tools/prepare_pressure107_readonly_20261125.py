"""Follow-up107 read-only requirement; preserve byte encodings and old evidence."""
import difflib
import json
from build_pressure_by_type_20261125 import OUT,DAY,R,inventory


def main():
    assert not (DAY/'readonly_source_changes.diff').exists()
    changes={
        'PSC330RK-V10-内机/User/modbus/modbus.c':[
            ('\tif((num == 1) && (addr == PSC316_VERSION_COMMAND_ADDR))return 0;',
             '\tif((uint32_t)addr <= 107U && endAddr > 107U)return 1; /* type-derived read-only */\n'
             '\tif((num == 1) && (addr == PSC316_VERSION_COMMAND_ADDR))return 0;')],
        'PSC316RK-V12-外机/WELLTHINKER/modbus/modbus.c':[
            ('\treturn ModbusRangesOverlap(Addr, Num, PSC_TIMING_PROFILE_ADDR, 1)',
             '\treturn ModbusRangesOverlap(Addr, Num, 107, 1) /* type-derived read-only */\n'
             '\t\t|| ModbusRangesOverlap(Addr, Num, PSC_TIMING_PROFILE_ADDR, 1)')]
    }
    diffs=[]
    for name,pairs in changes.items():
        before=(R/name).read_bytes();after=before;nl='\r\n' if b'\r\n' in before else '\n'
        for old,new in pairs:
            a,b=(s.replace('\n',nl).encode('ascii') for s in (old,new))
            assert after.count(a)==1,(name,old);after=after.replace(a,b)
        backup=OUT/'readonly_source_backup'/name;backup.parent.mkdir(parents=True,exist_ok=True);backup.write_bytes(before)
        (R/name).write_bytes(after)
        diffs.extend(difflib.unified_diff(before.decode('gb18030',errors='replace').splitlines(True),after.decode('gb18030',errors='replace').splitlines(True),fromfile=name+' before RO',tofile=name+' after RO'))
    (DAY/'readonly_source_changes.diff').write_text(''.join(diffs).replace('\r\n','\n'),'utf8')
    (OUT/'source_after.json').write_text(json.dumps(inventory(),indent=2),'utf8')


if __name__=='__main__':main()
