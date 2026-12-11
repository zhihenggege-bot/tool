"""Supplemental current ARM parameter/boundary checks; never opens hardware."""
import json
from board_defrost_supplement_20261127 import DAY, OUT
from test_defrost_lifecycle_arm import Firmware


def fixture(ambient=50):
    f=Firmware(OUT/'PRODUCTION/PSC316_V12.58_PRODUCTION.axf')
    f.var('BoardAddressSet',1)
    for a,v in {1:1,107:2,165:0,167:0,168:0,169:0,182:150,183:20,184:2,
        185:5,186:-20,187:100,188:15,189:15,190:400,191:2,192:3,1422:ambient}.items():f.p(a,v)
    for i in range(2):
        f.var('output',1,i,1);f.var('Comp',1,i,1)
        f.var('CompRunTime',2000,i,4);f.var('DefGapCount',5000,i,4)
        f.var('FinTemp',-250,i,2)
    return f


def main():
    rows=[]
    def ck(name,actual,expected):rows.append(dict(name=name,actual=actual,expected=expected,passed=actual==expected))
    # Full parameter values and adjacent temperature comparisons, isolated gates.
    for start in (-40,-20,-10):
        for fin,expected in ((start,0),(start-1,1)):
            f=fixture();f.p(186,start);f.p(187,50);f.var('FinTemp',fin,0,2)
            f.var('FinTemp',100,1,2);f.var('NormalEnvLowCount',60);f.var('FinLowCount',30,0,4)
            f.call('DefEnable');ck(f'start{start}/fin{fin}',int(f.var('DefComp0',index=0,width=4)>0),expected)
    for delta in (50,100,150):
        for extra,expected in ((0,0),(1,1)):
            f=fixture(ambient=-200+delta+extra);f.p(187,delta)
            f.var('FinTemp',-200,0,2);f.var('FinTemp',100,1,2)
            f.var('NormalEnvLowCount',60);f.var('FinLowCount',30,0,4)
            f.call('DefEnable');ck(f'delta{delta}/extra{extra}',int(f.var('DefComp0',index=0,width=4)>0),expected)
    for ambient,param,values in ((50,188,(15,30,60)),(-10,189,(15,35,70))):
        for minutes in values:
            for offset,expected in ((-1,0),(0,1)):
                f=fixture(ambient);f.p(param,minutes)
                f.var('DefGapCount',minutes*60+offset,0,4);f.var('DefGapCount',0,1,4)
                f.var('NormalEnvLowCount',60);f.var('FinLowCount',30,0,4)
                f.call('DefEnable');ck(f'gap ambient{ambient}/{minutes}min/offset{offset}',int(f.var('DefComp0',index=0,width=4)>0),expected)
    for minimum in (5,10,30):
        for offset,expected in ((-1,0),(0,1)):
            f=fixture();f.p(185,minimum);f.var('CompRunTime',minimum*60+offset,0,4)
            f.var('DefGapCount',0,1,4);f.var('NormalEnvLowCount',60);f.var('FinLowCount',30,0,4)
            f.call('DefEnable');ck(f'minrun{minimum}min/offset{offset}',int(f.var('DefComp0',index=0,width=4)>0),expected)
    # Invoke active control with real ARM settings, checking previous and final tick.
    for ambient,param in ((50,191),(-10,192)):
        for minutes in (2,4,8):
            f=fixture(ambient);f.p(param,minutes);f.p(1409,1);f.p(1410,1);f.call('DefrostProcess')
            ck(f'active normal ambient{ambient}/{minutes}min',f.var('PSC316DefrostState'),1)
            for i in range(2):f.var('PSC316DefrostRunTime',minutes*60-1,i,4)
            f.call('DefrostProcess');ck(f'duration ambient{ambient}/{minutes}min before',f.var('Comp',index=0,width=1),1)
            f.var('uc1s',1);f.call('DefrostProcess')
            ck(f'duration ambient{ambient}/{minutes}min end',f.var('Comp',index=0,width=1),0)
    for endtemp in (300,400,600):
        f=fixture();f.p(190,endtemp);f.p(1409,1);f.p(1410,1);f.call('DefrostProcess')
        f.var('FinTemp',endtemp-1,0,2);f.call('DefrostProcess')
        ck(f'endtemp{endtemp} below',f.var('Comp',index=0,width=1),1)
        f.var('FinTemp',endtemp,0,2);f.call('DefrostProcess')
        ck(f'endtemp{endtemp} corresponding only',[f.var('Comp',index=i,width=1) for i in range(2)],[0,1])
    for threshold in (50,100,150):
        for ambient,expected in ((threshold,0),(threshold-1,1)):
            f=fixture(ambient);f.p(182,threshold);f.p(617,1);f.p(800,1);f.var('output',0,0,1)
            f.call('DefEnable');ck(f'timedthreshold{threshold}/ambient{ambient}',int(f.var('DefComp0',index=1,width=4)>0),expected)
    for ambient in (30,70):
        for minutes in (2,4,8):
            f=fixture(ambient);f.p(184,minutes)
            ck(f'timedduration ambient{ambient}/{minutes}min',f.call('PSC316TimedDefrostSeconds'),(minutes-int(ambient>60))*60)
    q=dict(scope='Current ARM functions only, isolated gates; no serial/scanning/physical timing acceptance',
        strict_wording_difference='DefEnable uses >= at minute counters, whereas original says exceeds/greater; recorded separately, not silently treated as exact specification equality',
        checks=rows,passed=all(r['passed'] for r in rows))
    (DAY/'当前ARM参数边界.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('ARM PARAMETER CHECKS',len(rows),'FAILED',[r for r in rows if not r['passed']])


if __name__=='__main__':main()
