"""Execute all six HMI port guards in final ARM image; real mode stays protected."""
import json
from test_factory_fix_v1080_20261126 import Bus
from build_factory_fix_v1080_20261126 import DAY

def main():
    b=Bus();f=b.f;checks=[]
    for gate,state in ((0,0),(0,3),(1,3)):
        f.p(1300,gate);f.p(709,state)
        for port in range(1,7):
            for fn in (6,16):
                for a in (1302,1310,2892,2900):
                    f.p(a,0);b.write(port,fn,a,1)
                    row=dict(gate=gate,state=state,port=port,function=fn,address=a,passed=f.p(a)==0);checks.append(row);assert row['passed'],row
    (DAY/'normal_HMI_guards_ARM.json').write_text(json.dumps(dict(passed=True,checks=checks),indent=2),'utf8')
    print('NORMAL HMI GUARD ARM PASS',len(checks),flush=True)

if __name__=='__main__':main()
