"""Execute compiled ARM handlers, command task and real CRC/transaction logic."""
import json
import traceback
from build_manual_defrost_v1083_20261127 import OUT, OLD, DAY
from test_factory_fix_v1080_20261126 import Bus

checks=[]
IMAGE=OUT/'PRODUCTION/PSC330_V10.83_PRODUCTION.axf'
def ck(name,actual,expected=True):
    checks.append(dict(name=name,actual=actual,expected=expected,passed=actual==expected))
    assert actual==expected,checks[-1]

def ready(b,status=3):
    f=b.f;f.p(214,5);f.p(388,4);f.p(236,1)
    f.p(709,2);f.p(1300,0);f.p(1406,0)
    for k in range(4):
        f.var('UnitCommErr',0,k+1,2);f.var('PSC316SetValid',1,k,1);f.var('PSC316StatusValid',1,k,1)
        f.var('PSC316UnitLastRespTick',b.now,k,8);f.var('PSC316ManualStatusTick',b.now,k,8)
        for c in range(2):
            f.p(250+2*k+c,1);f.field(False,k+1,'CompStatus',c,status)
    return f

def pending(f):return [f.var('PSC316ManualPending',index=i,width=1) for i in range(8)]
def task(f):f.call('PSC316ManualDefrostTask')

def context(b,u,words):
    f=b.f
    raw=bytes([u,16,5,120,0,14,28])+b''.join(v.to_bytes(2,'big') for v in [0]*10+words+[0,0])+b'\0\0'
    f.uc.mem_write(f.symbols['ucUart5Buff'][0],raw);f.var('ucUart5SendLen',len(raw),width=2)
    f.call('PSC316Gateway_NoteTransmit')
    return raw

def main():
    q=dict(passed=False,hardware=False,checks=checks,image=str(IMAGE))
    try:
        b=Bus(live=(1,2,3,4),firmware_path=IMAGE);f=ready(b)
        for port in range(1,7):
            for fn in (6,16):
                for u in range(1,5):
                    for c in range(2):
                        a=1323+2*(u-1)+c
                        for value in (1,2):
                            ready(b,3 if value==1 else 4)
                            f.uc.mem_write(f.symbols['PSC316ManualPending'][0],bytes(8))
                            b.write(port,fn,a,value)
                            ck(f'port{port}/FC{fn}/{a}={value} admitted',f.p(a),value)
                            task(f);exp=[0]*8
                            if value==1:exp[a-1323]=1
                            else:exp[2*(u-1):2*u]=[2,2]
                            ck(f'port{port}/FC{fn}/{a}={value} exact routing/group',pending(f),exp)
                            ck(f'{a} pulse consumed',f.p(a),0)
        gates=[('not configured',lambda:f.p(214,2),1329,1),
               ('factory IO',lambda:f.p(1300,1),1323,1),
               ('emergency',lambda:f.p(1406,1),1323,1),
               ('comm lost',lambda:f.var('UnitCommErr',1,1,2),1323,1),
               ('settings invalid',lambda:f.var('PSC316SetValid',0,0,1),1323,1),
               ('status invalid',lambda:f.var('PSC316StatusValid',0,0,1),1323,1),
               ('stale response',lambda:f.var('PSC316UnitLastRespTick',b.now-3000,0,8),1323,1),
               ('stale status',lambda:f.var('PSC316ManualStatusTick',b.now-5000,0,8),1323,1),
               ('cooling',lambda:f.p(236,0),1323,1),
               ('stopped',lambda:f.p(709,0),1323,1),
               ('unused circuit',lambda:f.p(250,0),1323,1),
               ('idle circuit',lambda:f.field(False,1,'CompStatus',0,0),1323,1)]
        for name,mut,a,v in gates:
            ready(b);mut();ck(name,f.call('ParamCanWriteFromHMI',a,v),0)
            ck(name+' zero still allowed',f.call('ParamCanWriteFromHMI',a,0),1)
        for value in (3,65535,100):
            ready(b);ck('invalid value '+str(value),f.call('ParamCanWriteFromHMI',1323,value),0)
        for idx in (2,3):
            ready(b);f.var('PSC316SetMirror',1,index=idx,width=2)
            ck('outdoor/circuit disabled '+str(idx),f.call('ParamCanWriteFromHMI',1323,1),0)
            f.var('PSC316SetMirror',0,index=idx,width=2)
        # Block validation is atomic: one bad element cannot publish earlier words.
        ready(b);f.p(1323,0);f.p(1324,0)
        raw=bytes([1,16,5,43,0,2,4,0,1,0,3,0,0])
        f.uc.mem_write(f.symbols['ucUart1Buff'][0],raw);f.var('ucUart1ReceLen',len(raw),width=2)
        f.call('ModbusUart1Fun16');ck('FC16 invalid pair atomic',[f.p(1323),f.p(1324)],[0,0])
        # Keep the request until the exact serial transaction is acknowledged.
        for u in range(1,5):
            ready(b);f.uc.mem_write(f.symbols['PSC316ManualPending'][0],bytes(8))
            a=1323+2*(u-1);b.write(1,6,a,1);task(f);raw=context(b,u,[1,0])
            b.receive(bytes([u%4+1])+raw[1:6]);ck(f'unit{u} wrong station ACK ignored',pending(f)[a-1323],1)
            b.receive(raw[:6],False);ck(f'unit{u} bad CRC ignored',pending(f)[a-1323],1)
            b.receive(raw[:6]);ck(f'unit{u} matching ACK clears',pending(f)[a-1323],0)
        ready(b);b.write(1,6,1323,1);task(f);raw=context(b,1,[1,0])
        f.field(False,1,'CompStatus',0,4);f.field(False,1,'CompStatus',1,4)
        b.write(1,6,1324,2);task(f);b.receive(raw[:6])
        ck('stale-generation entry ACK cannot clear new exit',pending(f)[:2],[2,2])
        b.advance(10000);ready(b,4);task(f);ck('10s lease prevents stale command replay',pending(f),[0]*8)
        ready(b);b.write(1,6,1323,1);task(f);f.var('UnitCommErr',1,1,2);task(f)
        ck('offline clears pending',pending(f),[0]*8)
        ready(b);b.write(1,6,1323,1);task(f);f.field(False,1,'CompStatus',0,4);task(f)
        ck('observed defrost clears entry despite lost ACK',pending(f),[0]*8)
        # A real ModuleSendData cycle must carry the command even for a different HMI-selected unit.
        for u in range(1,5):
            z=Bus(live=(1,2,3,4),firmware_path=IMAGE);g=ready(z);g.p(540,u%4+1)
            g.p(1323+2*(u-1)+1,1)
            found=None
            for _ in range(110):
                ready(z);g.call('ModuleSendData')
                if z.sent:
                    t,r=z.sent[-1]
                    if r[0]==u and r[1]==16 and r[2:4]==bytes([5,120]) and len(r)>=31 and r[29:31]==b'\0\1':found=r;break
                if z.pending:r=z.pending;z.pending=None;z.advance(50);z.reply(r)
                z.advance(80)
            ck(f'unit{u} actual sender carries circuit2 without540 selection',found is not None)
        # No manual request: pre-existing normal bus sequence stays byte-identical.
        for live in ((1,4),(1,2,3,4)):
            old=Bus(live=live,firmware_path=OLD/'PSC330_V10.82_PRODUCTION.axf')
            new=Bus(live=live,firmware_path=IMAGE)
            for v in (old,new):v.run(35000)
            ck(f'normal traffic unchanged {live}',[(t,r.hex()) for t,r in new.sent],[(t,r.hex()) for t,r in old.sent])
        q['passed']=True
    except BaseException:q['error']=traceback.format_exc();raise
    finally:(DAY/'ARM_regression.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('V10.83 ACTUAL ARM PASS',len(checks),flush=True)

if __name__=='__main__':main()
