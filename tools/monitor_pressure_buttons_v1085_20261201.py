"""Live Tk polarity buttons on stopped330: normal Modbus only, restore settings."""
import json
import sys
import time
import traceback
import tkinter as tk
from tkinter import messagebox
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'psc330_monitor_tool/psc330_monitor'))
import app

DAY=ROOT/'测试证据/压差极性统一_V1085_20261201'


def main():
    root=tk.Tk();root.withdraw()
    q=dict(started=time.time(),scope=__doc__,writes=[],cases=[],dialogs=[],passed=False)
    for name in ('showwarning','showerror','showinfo'):
        setattr(messagebox,name,lambda *args,kind=name,**kwargs:q['dialogs'].append(dict(kind=kind,args=args)))
    ui=app.Psc330MonitorApp(root)
    original={};errors=[]
    root.report_callback_exception=lambda *args:errors.append(str(args))
    write=ui.client.write_single_register
    def observed(slave,address,value):
        assert address in (396,397),('unexpected GUI write',address,value)
        q['writes'].append(dict(at=time.time(),slave=slave,address=address,value=value))
        return write(slave,address,value)
    ui.client.write_single_register=observed
    def forbidden(*args,**kwargs):raise AssertionError('GUI multiwrite forbidden in this test')
    ui.client.write_multiple_registers=forbidden
    actions=[(397,1),(397,2),(396,1),(396,2)]
    state={'ready':False,'index':0,'pending':None,'deadline':time.monotonic()+35}
    def finish():
        try:
            if ui.client.is_open:
                for a,v in original.items():
                    if ui.read_now(a,1)[0]!=v:write(1,a,v)
            ui.disconnect()
        finally:
            end=time.monotonic()+8
            def closed():
                if ui.poll_thread and ui.poll_thread.is_alive() and time.monotonic()<end:
                    root.after(100,closed);return
                q['finished']=time.time();q['tk_errors']=errors
                (DAY/'监控实际按钮在线验证.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),encoding='utf-8')
                root.destroy()
            root.after(100,closed)
    def tick():
        try:
            assert not q['dialogs'] and not errors,(q['dialogs'],errors)
            assert time.monotonic()<state['deadline'],('GUI confirmation timeout',ui.status_var.get())
            if not state['ready']:
                if not (ui.values.get(2624)==85 and ui.polarity_invert_panel.connected and
                        all(a in ui.values for a in (396,397,1362,1363,709,1300))):
                    root.after(100,tick);return
                assert ui.values[709]==ui.values[1300]==0
                original.update({a:ui.read_now(a,1)[0] for a in (396,397)})
                state['ready']=True
            if state['pending']:
                address,repeat,before,target=state['pending'];input_address=1363 if address==397 else 1362
                if ui.polarity_invert_panel.busy or ui.values.get(address)!=target or ui.values.get(input_address)!=target:
                    root.after(100,tick);return
                text=ui.polarity_invert_panel.state_labels[address].cget('text')
                actual=ui.read_now(address,1)[0];pressure=ui.read_now(912,2)
                assert actual==target and app.POLARITY_MAP[target] in text
                assert pressure==[0,0] and ui.read_now(709,1)==[0]
                q['cases'].append(dict(address=address,repeat=repeat,before=before,after=actual,
                    input_address=input_address,input_value=ui.values[input_address],
                    displayed_polarity=text,confirmed_faults=pressure,passed=True))
                print('LIVE GUI BUTTON PASS',address,before,'->',actual,text,flush=True)
                state['index']+=1;state['pending']=None
            if state['index']==len(actions):
                assert all(ui.read_now(a,1)[0]==v for a,v in original.items())
                q['restored']=True;q['passed']=True;finish();return
            address,repeat=actions[state['index']];before=ui.read_now(address,1)[0]
            state['pending']=(address,repeat,before,1-before);state['deadline']=time.monotonic()+30
            ui.polarity_invert_panel.buttons[address].invoke();root.after(100,tick)
        except BaseException:
            q['error']=traceback.format_exc();finish()
    ui.port_var.set('COM6');ui.interval_var.set('0.5');ui.connect()
    root.after(100,tick);root.mainloop()
    assert q['passed'],q.get('error')
    print('LIVE GUI PRESSURE POLARITY4 BUTTON ACTIONS PASS',flush=True)


if __name__=='__main__':main()
