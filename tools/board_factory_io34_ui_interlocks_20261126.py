"""Actualmonitor Tk buttons -> live330 -> current316 stations3/4.
Temporarily exercise legal two-speed configurations and restore originals.
"""
import json
import sys
import time
import traceback
import tkinter as tk
import argparse
from contextlib import ExitStack
from tkinter import ttk
import deploy_production_v1064_v1246_20261118 as d
from build_factory_io34_20261126 import R,DAY
from build_factory_io34_20261126 import OUT
from diagnose_manual_do_20261126 import BOARDS,read_params
sys.path.insert(0,str(R/'psc330_monitor_tool/psc330_monitor'))
import app

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--gpio',action='store_true');parser.add_argument('--attempt',default='');args=parser.parse_args()
    suffix=('_GPIO' if args.gpio else '')+('_'+args.attempt if args.attempt else '')
    folder=DAY/'当前3和4号补测';folder.mkdir(exist_ok=True);path=folder/('监控实操及双速互锁'+suffix+'.json');assert not path.exists()
    q=dict(started=d.now(),passed=False,scope='actualTkbuttons/normalCOM6/330/316 IOmirrors;stationconfigunchanged;notGPIOorcontactmeasurement',writes=[],checks=[],events=[])
    def save():path.write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    root=tk.Tk();root.withdraw();a=app.Psc330MonitorApp(root);c=d.client();a.client=c;a.slave_var.set('1');last=None
    stream=(folder/('监控互锁采样'+suffix+'.jsonl')).open('x',encoding='utf8',buffering=1);stack=ExitStack();attached=[]
    def rd(reg,n=1):return c.read_holding_registers(1,reg,n)
    def wr(reg,v):q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=reg,value=v));save();a.write_single(reg,v)
    def block(reg,values):q['writes'].append(dict(at=d.now(),t=time.monotonic(),address=reg,values=values));save();a.write_multiple(reg,values)
    def sample(label):
        nonlocal last
        z=dict(at=d.now(),t=time.monotonic(),label=label,gate=rd(1300)[0],commands=rd(2892,16),io=[rd(1740)[0],rd(1810)[0]],online=[rd(1968)[0],rd(2016)[0]],state=rd(709)[0])
        if attached:
            z['boards']=[]
            for t,sy,name in attached:
                row=dict(board=name,gate=read_params(t,sy,1300,1)[0])
                if name=='330':
                    row.update(unit_comm=[t.read16(sy['UnitCommErr']+2*u) for u in range(5)],IO=[read_params(t,sy,1740,1)[0],read_params(t,sy,1810,1)[0]])
                else:
                    pb=t.read16(0x40010c0c);pd=t.read16(0x4001140c)
                    row.update(station=read_params(t,sy,197,1)[0],GPIO=[(pb>>(12+i))&1 for i in range(4)]+[(pd>>(8+i))&1 for i in range(4)],active=t.read8(sy['FactoryIOActive']),blocked=t.read8(sy['FactoryIOBlocked']),type_fan=read_params(t,sy,165,2),IO1470=read_params(t,sy,1470,1)[0])
                z['boards'].append(row)
        v={1300:z['gate'],1740:z['io'][0],1810:z['io'][1],1968:z['online'][0],2016:z['online'][1]};v.update({2892+i:x for i,x in enumerate(z['commands'])});a.manual_control_panel.update_values(v)
        root.update_idletasks();stream.write(json.dumps(z,ensure_ascii=False,separators=(',',':'))+'\n')
        sig=[z['gate'],z['commands'],z['io'],z['online']]
        if sig!=last:q['events'].append(z);save();last=sig
        assert z['state']==0,z
        return z
    def wait(label,fn,seconds=30,stable=.4):
        deadline=time.monotonic()+seconds;start=None
        while True:
            z=sample(label)
            if fn(z):
                if start is None:start=z['t']
                if z['t']-start>=stable:q['checks'].append(dict(name=label,passed=True,observed=z));save();print('PASS',label,flush=True);return z
            else:start=None
            assert time.monotonic()<deadline,('timeout',label,z);time.sleep(.13)
    def masks(z):
        if attached:return [sum(v<<(8+i) for i,v in enumerate(next(r for r in z['boards'] if r.get('station')==unit)['GPIO'])) for unit in (3,4)]
        return [x&0xff00 for x in z['io']]
    def clear():
        wr(1300,0);wait('gate0 allcommands andDOclear',lambda z:z['gate']==0 and not any(z['commands']) and masks(z)==[0,0] and (not attached or all(r['gate']==0 and r['blocked']==0 for r in z['boards'][1:])));time.sleep(1)
    def walk(w):
        yield w
        for child in w.winfo_children():yield from walk(child)
    boxes=[w for w in walk(a.manual_control_panel) if isinstance(w,ttk.LabelFrame) and '只影响这一台' in str(w.cget('text'))]
    def click(unit,bit,on):
        box=boxes[unit-1]
        button=next(w for w in box.winfo_children() if isinstance(w,ttk.Button) and int(w.grid_info()['row'])==bit and int(w.grid_info()['column'])==(1 if on else 2))
        before=rd(2892+(unit-3)*8+bit)[0];button.invoke()
        after=rd(2892+(unit-3)*8+bit)[0]
        q['writes'].append(dict(at=d.now(),via='actualmonitorbutton',unit=unit,bit=bit,on=on,before=before,after=after));save();assert after==on
    def settings(unit,values):
        if attached:
            t,sy,name=next(item for item in attached[1:] if read_params(item[0],item[1],197,1)[0]==unit)
            assert rd(1300)==[0] and rd(709)==[0]
            # Test fixture config only, never force outputs/faults/timers.
            t.write16(sy['Parameter']+165*2,values[0]);t.write16(sy['Parameter']+166*2,values[1])
            q.setdefault('fixture_writes',[]).append(dict(at=d.now(),station=unit,parameters165_166=values,via='SWD configuration only;gateway path not accepted by this test'));save()
            wait(f'fixture unit{unit} typefan{values}',lambda z:any(r.get('station')==unit and r['type_fan']==values for r in z['boards'][1:]))
            return
        reg=1926+(unit-3)*48;block(reg,values);deadline=time.monotonic()+60
        while True:
            actual=rd(reg,2);diag=rd(reg+42,3)
            if actual==values and diag[1:]==[2,0]:break
            assert time.monotonic()<deadline,('settings timeout',unit,values,actual,diag);time.sleep(.3)
        print('CONFIG',unit,values,'ACK',diag,flush=True)
    original={}
    try:
        original={str(reg):rd(reg,n) for reg,n in ((388,1),(398,1),(1300,19),(2892,16),(1319,1),(1343,2),(1926,42),(1974,42),(819,1))};q['before']=original;save()
        if args.gpio:
            for label,uid,target,_ in BOARDS:
                ss=stack.enter_context(d.ConnectHelper.session_with_chosen_probe(unique_id=uid,target_override=target,options={'connect_mode':'attach','resume_on_disconnect':True,'frequency':1000000}))
                image=OUT/('PRODUCTION/PSC330_V10.79_PRODUCTION.hex' if label=='330' else 'PRODUCTION/PSC316_V12.58_PRODUCTION.hex');sy=d.symbols(image.with_suffix('.axf'))
                d.verify(ss.target,image);attached.append((ss.target,sy,label))
            q['scope']='realmonitorbuttons->330->current3/4;SWDreadGPIO;fanconfigfixture165/166only;notphysicalcontacts';save()
        assert original['388']==[4] and original['398']==[0] and not any(original['1300']+original['2892'])
        wait('both currentstations respond beforecommands',lambda z:z['online']==[1,1],seconds=45,stable=0)
        # Actual Tk widget callbacks, not direct helper calls, for every newDO.
        for unit in (3,4):
            for bit in range(8):
                if bit in (0,4):clear();wr(1300,1)
                click(unit,bit,1);want=[0,0];want[unit-3]=1<<(8+bit)
                wait(f'monitorunit{unit} Y{bit:02} ON andotherunitOFF',lambda z,w=want:masks(z)==w)
                wait(f'monitorunit{unit} Y{bit:02} actualfeedback',lambda z,u=unit,b=bit:a.manual_control_panel._do_feedback_vars[u,b].get()=='316反馈 开')
                q['checks'].append(dict(name=f'actual UI unit{unit} Y{bit:02} feedback label',passed=a.manual_control_panel._do_feedback_vars[unit,bit].get()=='316反馈 开'));assert q['checks'][-1]['passed']
                click(unit,bit,0);wait(f'monitorunit{unit} Y{bit:02} OFF',lambda z:masks(z)==[0,0])
        clear();wr(1319,0)
        for type_,fan,low in ((0,0,2),(1,3,3)):
            settings(3,[type_,fan]);settings(4,[type_,fan]);wr(1300,1)
            for turn in range(3):
                for unit in (3,4):click(unit,low,1)
                wait(f'fan{fan} repeat{turn+1} lowonly',lambda z,l=low:masks(z)==[1<<(8+l)]*2)
                for unit in (3,4):click(unit,7,1)
                wait(f'fan{fan} repeat{turn+1} highpriority excludeslow',lambda z:masks(z)==[0x8000]*2)
                for unit in (3,4):click(unit,7,0)
                wait(f'fan{fan} repeat{turn+1} highoff lowresumes',lambda z,l=low:masks(z)==[1<<(8+l)]*2)
                for unit in (3,4):click(unit,low,0)
                wait(f'fan{fan} repeat{turn+1} bothOFF',lambda z:masks(z)==[0,0])
            clear()
        # After explicitexit, newfactorycommand must be rejected inrealmode.
        for reg in (2892,2899,2900,2907):
            rejected=False
            try:c.write_single_register(1,reg,1)
            except app.ModbusError as exc:rejected=True;detail=str(exc)
            observed=rd(reg)[0];q['checks'].append(dict(name=f'1300=0 rejectsmanualDO {reg}',passed=rejected and observed==0,readback=observed,reply=detail if rejected else 'accepted'))
            assert q['checks'][-1]['passed']
        wait('normalstopped afterfactoryexit noDO',lambda z:z['gate']==0 and masks(z)==[0,0])
        q['sequence_completed']=True
    except BaseException:q['error']=traceback.format_exc();save();raise
    finally:
        try:
            clear()
            if original:
                wr(1319,0);settings(3,original['1926'][:2]);settings(4,original['1974'][:2]);wr(1319,original['1319'][0])
                deadline=time.monotonic()+75
                while rd(1926,2)!=original['1926'][:2] or rd(1974,2)!=original['1974'][:2]:
                    assert time.monotonic()<deadline,'settingmirrorsrestoretimeout';time.sleep(.3)
                q['after']={str(reg):rd(reg,n) for reg,n in ((388,1),(398,1),(1319,1),(1343,2),(1926,42),(1974,42),(1300,19),(2892,16),(819,1))}
                for key in ('388','398','1319','1343','1926','1974'):assert q['after'][key]==original[key],('restore',key)
                assert not any(q['after']['1300']+q['after']['2892']);q['restored']=True
        except BaseException:q['cleanup_error']=traceback.format_exc();save();raise
        finally:stack.close();c.close();root.destroy();stream.close();q.update(finished=d.now(),passed=bool(q.get('sequence_completed') and q.get('restored')));save()
    print('LIVE MONITOR AND INTERLOCKS PASS',len(q['checks']),flush=True)

if __name__=='__main__':main()
