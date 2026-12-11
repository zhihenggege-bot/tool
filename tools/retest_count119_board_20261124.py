"""Read-only save-state trace during normal PID compressor loading.

The only stimulus is room NTC0 raw acquisition and the scoped normal settings
used by the preceding room PID test. Never writes 119, save state, limits,
feedback, timers, faults or actuator state on hardware.
"""
import json
import struct
import threading
import time
import traceback
from test_defrost_lifecycle_arm import Firmware
import board_room_PID_v1076_20261124 as b


def main():
    b.DAY=b.DAY/'119回退专项复测'
    assert not (b.DAY/'board.json').exists()
    bench=b.Bench();stop=threading.Event();trace_error=[];thread=None
    image=b.dep.NEW.with_suffix('.axf');firmware=Firmware(image)
    stride,fields=firmware.structs['UNIT_STATUS_STRU_Read'];offset=fields['CompStatus']
    evidence=dict(started=b.d.now(),firmware_changed=False,hardware_forced_state=False,
        structure_stride=stride,comp_status_offset=offset,
        observation='Asynchronous SWD reads;only stable feedback/GPIO windows support count defect classification.')
    trace=(b.DAY/'119_save_trace.jsonl').open('x',encoding='utf8',buffering=1)
    stat=dict(rows=0,rollback_samples=0,matched_counts={},rollback_counts={},save_index119_samples=0)

    def capture():
        try:
            t=bench.t;sy=bench.sym
            while not stop.is_set():
                with bench.lock:
                    began=time.monotonic()
                    pre=bytes(t.read_memory_block8(sy['IndoorParameterSaveState'],4))
                    params=bench.words(t,sy['Parameter']+118*2,2)
                    feedback=bytes(t.read_memory_block8(sy['UnitReadStatus']+stride,2*stride))
                    shadow=t.read16(sy['Old_Parameter']+119*2)
                    after=t.read16(sy['Parameter']+119*2)
                    post=bytes(t.read_memory_block8(sy['IndoorParameterSaveState'],4))
                statuses=[[struct.unpack_from('<H',feedback,m*stride+offset+c*2)[0]
                    for c in range(2)] for m in range(2)]
                count=sum(v in (2,3,4) for pair in statuses for v in pair)
                row=dict(at=b.d.now(),t=began,ended=time.monotonic(),
                    save_pre=dict(state=pre[0],index=int.from_bytes(pre[2:4],'little')),
                    target118=params[0],actual119=params[1],actual119_after=after,
                    feedback_comp_status=statuses,feedback_running_count=count,save_shadow119=shadow,
                    save_post=dict(state=post[0],index=int.from_bytes(post[2:4],'little')))
                trace.write(json.dumps(row,ensure_ascii=False,separators=(',',':'))+'\n')
                stat['rows']+=1
                if params[1]==count:stat['matched_counts'][str(count)]=stat['matched_counts'].get(str(count),0)+1
                if count>2 and params[1]!=count:
                    stat['rollback_samples']+=1
                    stat['rollback_counts'][str(count)]=stat['rollback_counts'].get(str(count),0)+1
                if row['save_pre']['index']==119 or row['save_post']['index']==119:
                    stat['save_index119_samples']+=1
                stop.wait(.003)
        except BaseException:trace_error.append(traceback.format_exc())

    try:
        with bench.lock:
            evidence['max119']=bench.t.read16(bench.sym['Parameter_max']+119*2)
            evidence['max118']=bench.t.read16(bench.sym['Parameter_max']+118*2)
        assert evidence['max119']==2 and evidence['max118']==8
        thread=threading.Thread(target=capture,daemon=True);thread.start()
        began=time.monotonic()
        while time.monotonic()-began<12:bench.sample('physical room baseline');time.sleep(.15)
        for a,v in {125:0,127:0,248:0,332:0,333:0,334:0,160:240}.items():
            if bench.rd(a)!=[v]:bench.wr(a,v)
        bench.temperature(320)
        bench.wait('room32 set24 naturally load four compressors',lambda z:z['target']==4
            and all(o['gpio'][:2]==[1,1] for o in z['outdoor']),timeout=650,hold=60)
        assert not trace_error,trace_error
        evidence['four_compressor_hold_completed']=True
    except BaseException:
        evidence['error']=traceback.format_exc();raise
    finally:
        stop.set()
        if thread is not None:thread.join(10)
        trace.close()
        evidence.update(stat=stat,trace_error=trace_error,trace_thread_ended=not(thread and thread.is_alive()))
        try:bench.finish()
        finally:
            evidence.update(finished=b.d.now(),restored=bench.log.get('restored',False))
            b.dep.dump(b.DAY/'trace_summary.json',evidence)
    assert evidence['restored'] and not trace_error
    print('COUNT119 RETEST COMPLETE',json.dumps(evidence,ensure_ascii=False),flush=True)


if __name__=='__main__':main()
