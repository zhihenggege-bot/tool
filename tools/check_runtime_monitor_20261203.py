"""Read cumulative seconds through real Modbus and execute monitor rendering."""
import json
from types import SimpleNamespace
from deploy_three_findings_20261203 import DAY
import deploy_production_v1064_v1246_20261118 as d
from app import OutdoorUnitFrame, POLL_BLOCKS


class Value:
    def __init__(self): self.value=None
    def set(self,value):self.value=value


class Panel:
    def update_values(self,values):pass


def render(values,u):
    obj=SimpleNamespace(unit_index=u,version_var=Value(),board_runtime_var=Value(),
                        comp_runtime_vars=[Value(),Value()],fan_runtime_vars=[Value(),Value()],
                        update_fault_summary=lambda v:None,_format_runtime=OutdoorUnitFrame._format_runtime)
    for n in ('cond_fan_panel','ai_table','ao_table','di_table','do_table','eev_summary',
              'status_table','fault_status_table','fault_latch_table','raw_fault_table','gateway_table'):
        setattr(obj,n,Panel())
    OutdoorUnitFrame.update_values(obj,values)
    return dict(board=obj.board_runtime_var.value,compressors=[v.value for v in obj.comp_runtime_vars],
                fans=[v.value for v in obj.fan_runtime_vars])


def main():
    c=d.client()
    try:
        values={a+i:v for a,n in [(2602,8),(2670,4),(2876,8),(2622,18)]
                for i,v in enumerate(c.read_holding_registers(1,a,n))}
    finally:c.close()
    rows=[]
    for u in (1,2):
        shown=render(values,u)
        raw={kind:[((values[b+i*2]&65535)<<16)|(values[b+i*2+1]&65535) for i in (0,1)]
             for kind,b in [('compressors',2602+(u-1)*4),('fans',2876+(u-1)*4)]}
        for kind in ('compressors','fans'):
            for i,seconds in enumerate(raw[kind]):
                expected=f'{seconds//3600}h {(seconds%3600)//60:02d}m {seconds%60:02d}s'
                assert shown[kind][i]==expected
        covered=all(any(p.start<=a<p.start+p.count for p in POLL_BLOCKS)
                    for b in (2602+(u-1)*4,2876+(u-1)*4) for a in range(b,b+4))
        assert covered
        rows.append(dict(unit=u,seconds=raw,monitor_rendered=shown,poll_blocks_cover_all_words=covered))
    q=dict(at=d.now(),passed=True,live_modbus=True,method='Execute current monitor OutdoorUnitFrame.update_values using live words and stand-in text variables; no GUI window or packaged EXE screenshot',
           values=values,units=rows)
    p=DAY/('监控累计时长显示_'+str(__import__('time').time_ns())+'.json')
    p.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(q,ensure_ascii=False,indent=2))


if __name__=='__main__':main()
