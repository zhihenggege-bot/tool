"""Check a source-supported cause for transient zero feedback; no board access."""
import json
from build_factory_io34_20261126 import DAY
from test_factory_io34_20261126 import fixture

def main():
    checks=[]
    for unit,word in ((3,0x10ff),(4,0x20ff)):
        f=fixture();f.p(214,5);f.p(388,4);f.p(1300,1)
        f.field(False,unit,'InStatus1',value=word)
        f.var('UnitCommErr',1,index=unit,width=2)
        f.call('ErrorCheck');f.call('PLCset')
        cleared=f.p(1600+70*(unit-1))
        f.call('PSC316Gateway_NoteResponse',unit);f.call('PLCset')
        revived_online_before_new_io=f.var('UnitCommErr',index=unit,width=2)==0
        still_zero=f.p(1600+70*(unit-1))==0
        row=dict(unit=unit,initial_IO_word=word,IO_after_commfault_clear=cleared,response_marks_online=revived_online_before_new_io,IO_stays_zero_until_IOread=still_zero,
            passed=cleared==0 and revived_online_before_new_io and still_zero)
        checks.append(row);assert row['passed'],row
    q=dict(passed=True,hardware_access=False,checks=checks,
        conclusion='ARM confirms existing ErrorCheck clears IOcache on UnitCommErr; a laterresponse clears offline immediately but IOcache remains0 until actualIOread. Supports a possible mechanism; not proof that physicalDO dropped or exact benchcause.')
    (DAY/'当前3和4号补测/反馈归零代码复核_ARM.json').write_text(json.dumps(q,ensure_ascii=False,indent=2),'utf8')
    print('FEEDBACK CLEAR MECHANISM ARM REPRODUCED',checks,flush=True)

if __name__=='__main__':main()
