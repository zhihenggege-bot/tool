"""Exercise the real Tk buttons and feedback without opening a serial port."""
import json
import sys
import tkinter as tk
from tkinter import ttk
from build_factory_io34_20261126 import R,OUT,DAY
sys.path.insert(0,str(R/'psc330_monitor_tool/psc330_monitor'))
import app

class Sink:
    def __init__(self):self.writes=[]
    def write_single(self,a,v):self.writes.append((a,v))

def main():
    root=tk.Tk();root.withdraw();sink=Sink();panel=app.ManualControlPanel(root,sink)
    checks=[]
    def ck(name,v):checks.append(dict(name=name,passed=bool(v)));assert v,name
    def walk(w):
        yield w
        for c in w.winfo_children():yield from walk(c)
    boxes=[w for w in walk(panel) if isinstance(w,ttk.LabelFrame) and '只影响这一台' in str(w.cget('text'))]
    ck('four unit output sections reachable',len(boxes)==4)
    for unit,box in enumerate(boxes,1):
        base=(1302,1310,2892,2900)[unit-1]
        buttons={(int(w.grid_info()['row']),int(w.grid_info()['column'])):w for w in box.winfo_children() if isinstance(w,ttk.Button)}
        for bit in range(8):
            buttons[bit,1].invoke();buttons[bit,2].invoke()
            ck(f'unit{unit}/Y{bit:02} buttons write exactaddress',sink.writes[-2:]==[(base+bit,1),(base+bit,0)])
            values={1872+(unit-1)*48:1,1600+(unit-1)*70:1<<(8+bit),base+bit:1}
            panel.update_values(values)
            ck(f'unit{unit}/Y{bit:02} feedback uses actualmirror',panel._do_feedback_vars[unit,bit].get()=='316反馈 开')
            values[1872+(unit-1)*48]=0;panel.update_values(values)
            ck(f'unit{unit}/Y{bit:02} offline feedback invalid', '离线' in panel._do_feedback_vars[unit,bit].get())
    covered={a for block in app.POLL_BLOCKS for a in range(block.start,block.start+block.count)}
    ck('poll all16 new commandwords',set(range(2892,2908))<=covered)
    defs={d.address:d for d in app.INDOOR_MANUAL_DEBUG}
    ck('register catalog all16 0/1 writable',all(a in defs and defs[a].minimum==0 and defs[a].maximum==1 for a in range(2892,2908)))
    root.destroy();q=dict(passed=True,serial_opened=False,checks=checks)
    (DAY/'monitor_UI_tests.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('MONITOR BUTTON/FEEDBACK PASS',len(checks),flush=True)

if __name__=='__main__':main()
