"""107 FC06 and FC16 rejection on all330/316 ports; no board access."""
import json
from test_pressure_by_type_arm_20261125 import fixture,NEW,INDOOR
from build_pressure_by_type_20261125 import DAY


def main():
    checks=[]
    for model,image,ports in (('330',INDOOR,6),('316',NEW,5)):
        f=fixture(image=image)
        for port in range(1,ports+1):
            for fn,addr,values in ((6,107,[1]),(16,107,[1]),(16,106,[1,1]),(16,105,[4,1,1])):
                f.p(105,2);f.p(106,0);f.p(107,2)
                before=[f.p(a) for a in (105,106,107)]
                frame=[1,fn,addr>>8,addr&255]
                if fn==6:frame+=list(values[0].to_bytes(2,'big'))
                else:
                    frame +=[0,len(values),2*len(values)]
                    for v in values:frame+=list(v.to_bytes(2,'big'))
                frame += [0,0]
                buf=f.symbols[f'ucUart{port}Buff'][0];f.uc.mem_write(buf,bytes(frame))
                f.var(f'ucUart{port}ReceLen',len(frame),width=2)
                f.call(f'ModbusUart{port}Fun{fn}')
                after=[f.p(a) for a in (105,106,107)]
                row=dict(model=model,port=port,fn=fn,address=addr,n=len(values),before=before,after=after,
                    passed=before==after and f.var(f'ucUart{port}ReceLen',width=2)==0)
                checks.append(row);assert row['passed'],row
        guard='ModbusWriteOverlapsDiagnostics' if model=='330' else 'ModbusWriteOverlapsReadOnly'
        for addr,n,blocked in ((106,1,0),(108,1,0),(81,26,0),(81,27,1),(107,1,1),(106,2,1)):
            actual=f.call(guard,addr,n)
            checks.append(dict(model=model,range=[addr,n],expected=blocked,actual=actual,passed=actual==blocked))
            assert actual==blocked,checks[-1]
    (DAY/'107_readonly_ARM.json').write_text(json.dumps(dict(passed=True,hardware_access=False,checks=checks),ensure_ascii=False,indent=2),'utf8')
    print('107 READONLY ARM PASS',len(checks),'checks;all ports;FC16 rejection atomic')


if __name__=='__main__':main()
