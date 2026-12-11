"""Reproduce fast gate0->1 cancelling pending releaseframes on actual330 ARM."""
import json
from test_factory_io34_20261126 import fixture,frames
from build_factory_io34_20261126 import DAY

def main():
    f=fixture();f.p(214,5);f.p(388,4);f.p(1300,1);frames(f,24)
    f.p(1300,0);zero=frames(f,1)
    f.p(1300,1);following=frames(f,36)
    got_zero={u for _,u,v in zero+following if v[0]==0}
    q=dict(reproduced=True,hardware_access=False,case='gate0 issued,one ModuleSendData slot,gate1 reissued',
        gate0_targets=sorted(got_zero),targets_without_gate0=sorted(set((1,2,3,4))-got_zero),
        first_release=zero,next_frames=following,
        interpretation='A quickreentry resetsreleaseLeft in PSC316FactoryIOSend and cancancel pendinggate0 to laterstations. A previouslyblocked316 needs explicitgate0,so it mayremainblocked. Doesnotbyitselfprove theearlier livefailure cause.')
    assert q['targets_without_gate0']==[2,3,4],q
    (DAY/'当前3和4号补测/快速重入丢失退出帧_ARM.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('FAST REENTRY RELEASE CANCELLATION REPRODUCED',q['targets_without_gate0'],flush=True)

if __name__=='__main__':main()
