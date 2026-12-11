"""Read-only evidence extraction. Does not connect to hardware."""
import csv,json,hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];DAY=ROOT/'测试证据/安全问题在线验证_20261201'
NAMES=('压机1','压机2','风机1／低速','风机2','四通阀1','四通阀2','底盘加热／Y06','高速／Y07（随风机配置）')

def load(path):return json.loads(path.read_text('utf8'))

def transitions(path):
    previous=None;rows=[];maxgap=0
    for line in path.open(encoding='utf8'):
        try:z=json.loads(line)
        except json.JSONDecodeError:continue
        if 'gpio' not in z:continue
        if previous:
            gap=z['t']-previous['t'];maxgap=max(maxgap,gap)
            changes=[('DO',i,NAMES[i],old,new) for i,(old,new) in enumerate(zip(previous['gpio'],z['gpio'])) if old!=new]
            changes += [('AO',i,'DA'+str(i),old,new) for i,(old,new) in enumerate(zip(previous['DA'],z['DA'])) if old!=new]
            changes += [('EEV',i,'EEV'+str(i+1)+'目标',previous['parameters'].get(str(805+i)),z['parameters'].get(str(805+i))) for i in (0,1)
                        if previous['parameters'].get(str(805+i))!=z['parameters'].get(str(805+i))]
            for kind,ch,name,old,new in changes:
                rows.append(dict(unit=z['unit'],at=z['at'],previous_sample_at=previous['at'],channel_type=kind,channel=ch,name=name,
                                 before=old,after=new,observation_bracket_seconds=round(gap,6),
                                 t_monotonic=z['t'],source=path.name))
        previous=z
    return rows,maxgap

def main():
    q=dict(scope='Board input simulations, GPIO output latch reads and software AO; not physical voltage/relay-contact/load measurements',
           firmware_modified=False,checks={},limitations=[])
    s04=[]
    for p in sorted(DAY.glob('330_S04_*.json')):
        d=load(p)
        if d.get('sequence_completed'):
            for c in d['cases']:
                if 'missing_alarm_reproduced' in c:s04.append(dict(source=p.name,channel=c['channel'],alarm=c['alarm_address'],
                       reproduced=c['missing_alarm_reproduced'],engineering=c['engineering_value_on_invalid'],restored=d['restored']))
    q['checks']['330_S04']=s04
    s05=[]
    for p in sorted(DAY.glob('S05_repeat_*.json')):
        d=load(p)
        for c in d['cases']:
            for unit,z in c['boards'].items():
                comp=c['system']-1
                s05.append(dict(source=p.name,unit=int(unit),system=comp+1,case=c['failed_sensor'],
                    exhaust10=z['parameters'][str(1433+comp)],fin10=z['parameters'][str(1431+comp)],
                    fin_sensor_status=z['sensor_status'][7+comp],exhaust_sensor_status=z['sensor_status'][9+comp],
                    high_temperature_alarm=z['parameters'][str(602+comp)],at=z['at']))
    q['checks']['S05']=s05
    storage=[]
    for p in sorted(DAY.glob('S07_现有记录保存重启_*.json')):
        d=load(p)
        if d.get('sequence_completed'):storage.append(dict(source=p.name,results=d.get('results'),restored=d.get('restored'),
                         limitation=d.get('conditional_invalid_slot_test')))
    q['checks']['S07_normal_records_debug_reset']=storage
    cases=[];output_rows=[];gaps={}
    for p in sorted(set(DAY.glob('S02_S04_S06_*.json')) | set(DAY.glob('S02_SECOND_S06_*.json'))):
        d=load(p);cases.extend(dict(source=p.name,**c) for c in d.get('cases',[]))
        for f in DAY.glob(p.stem+'_316*.jsonl'):
            rows,gap=transitions(f);output_rows.extend(rows);gaps[f.name]=gap
    q['checks']['outdoor_cases']=cases;q['output_sampling_max_gaps_seconds']=gaps
    if output_rows:
        with (DAY/'外机输出及EEV动作时间表.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,list(output_rows[0]));writer.writeheader();writer.writerows(sorted(output_rows,key=lambda x:x['t_monotonic']))
    power=DAY/'S07_实际断电待核对.json'
    if power.exists():q['checks']['actual_power_cycle']=load(power)
    q['limitations']=['S07现有双有效槽的正常保存通过，不等于已覆盖单槽无效触发条件。',
                     'ST-Link调试复位不能当成实际断电；实际断电以用户确认及后续回读为准。',
                     '保留USB中断、旧报警基线及输入刷新不充分的首轮证据，不扩大通过范围。']
    (DAY/'在线验证汇总.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('330_S04',s04,'S05 observations',len(s05),'storage runs',len(storage),'outdoor cases',len(cases),'output transitions',len(output_rows))

if __name__=='__main__':main()
