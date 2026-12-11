"""User-assisted real power-cycle control for S07; normal330AI setting only.

Existing valid records are preserved; does not erase/invalidate EEPROM slots.
Prepare closes all connections before user power cut; after requires user reply.
"""
import argparse,json,time,traceback
from pathlib import Path
from online_safety_storage_20261201 import Bench,DAY,d,ROOT
from diagnose_manual_do_20261126 import BOARDS

STATE=DAY/'S07_实际断电待核对.json'

def dump(q):
    p=STATE.with_suffix('.tmp');p.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8');p.replace(STATE)

def words(c):
    return {str(a+i):v for a,n in ((1229,60),(2680,48),(2729,48)) for i,v in enumerate(c.read_holding_registers(1,a,n))}

def outdoor_ticks():
    sy=d.symbols(ROOT/'.codex-tmp/defrost_clock_v1259_20261130/PRODUCTION/PSC316_V12.59_PRODUCTION.axf');rows=[]
    for name,uid,target,_ in BOARDS[1:]:
        try:
            with d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':200000}) as s:
                t=s.target;rows.append(dict(at=d.now(),probe=uid,unit=t.read16(sy['Parameter']+2*197),
                    tick_ms=int.from_bytes(bytes(t.read_memory_block8(sy['Systick_1ms'],8)),'little'),
                    profile=t.read16(sy['Parameter']+2*1299)))
        except Exception as ex:rows.append(dict(probe=uid,error=repr(ex)))
    return rows

def prepare():
    assert not STATE.exists(),'preserve previous power record'
    b=Bench();ready=False
    try:
        b.saved('original before actual power-cycle marker')
        q=dict(started=d.now(),scope=__doc__,original_offset=b.original,original_words=words(b.c),actual_power_confirmed=False,
               limitation='Normal valid-slot retention control; does not reproduce one-invalid-slot precondition')
        q['marker']=(b.original+7)&65535;dump(q)
        b.write(q['marker']);b.saved('actual power-cut marker saved')
        q['expected_words']=words(b.c);assert q['expected_words']['1237']==q['marker'],'marker changed before power cut'
        q['before_power']=b.snap('ready for user actual power cut');q['ready']=True;dump(q);ready=True
        q['outdoor_ticks_before']=outdoor_ticks();dump(q)
        b.q['waiting_user_power_cut']=True;b.save();print('READY_FOR_REAL_POWER_CUT',STATE,flush=True)
    finally:
        if ready:b.ss.close();b.c.close()
        else:b.close()

def after():
    q=json.loads(STATE.read_text('utf8'));assert q.get('actual_power_confirmed'),'user power-cycle confirmation required'
    b=Bench()
    try:
        b.saved('after actual power cut load settled')
        q['after_words']=words(b.c);q['mismatches']={a:[v,q['after_words'][a]] for a,v in q['expected_words'].items() if q['after_words'][a]!=v}
        q['outdoor_ticks_after']=outdoor_ticks()
        q['readback']=b.snap('actual power-cycle readback');q['retention_passed']=not q['mismatches'];dump(q)
        b.write(q['original_offset']);b.saved('restore original offset after actual power cut')
        q['restored_words']=words(b.c);q['restoration_mismatches']={a:[v,q['restored_words'][a]] for a,v in q['original_words'].items() if q['restored_words'][a]!=v}
        q['restored']=not q['restoration_mismatches'];q['finished']=d.now();dump(q)
        # Bench was created after power-up with marker as its local original.
        # Close links directly after explicit restoration; never restore marker.
        print(json.dumps(dict(retention_passed=q['retention_passed'],mismatches=q['mismatches'],restored=q['restored']),ensure_ascii=False),flush=True)
    except BaseException:q['error']=traceback.format_exc();dump(q);raise
    finally:b.ss.close();b.c.close()

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=('prepare','after'));args=p.parse_args()
    prepare() if args.action=='prepare' else after()
