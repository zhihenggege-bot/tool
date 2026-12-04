"""S01 deployment only after exact-image ARM checks; isolated relay bench."""
import json
import deploy_three_findings_20261203 as deploy
from build_s01_ntc_20261203 import OUT,OLD,DAY,inventory


def main():
    assert json.loads((DAY/'S01_ARM专项.json').read_text('utf8'))['passed']
    for n in ('三项修复ARM专项.json','相关功能ARM回归汇总.json','四通阀停机保持ARM回归.json'):
        assert json.loads((DAY/n).read_text('utf8'))['passed']
    deploy.DAY=DAY;deploy.OUT=OUT/'PRODUCTION';deploy.inventory=inventory
    deploy.IMAGES={b:deploy.OUT/f'PSC{b}_V{v}_PRODUCTION.hex' for b,v in [('330','10.90'),('316','12.63')]}
    deploy.OLD={b:OLD/f'PSC{b}_V{v}_PRODUCTION.hex' for b,v in [('330','10.89'),('316','12.62')]}
    deploy.EXPECTED_VERSIONS=[330,10,90,2026,12,3]+[316,12,63,2026,12,3]*2
    deploy.AUTHORIZATION='2026-12-03 用户要求修改S01并测试；本日已确认动力负载全部断开，仅继电器／指示灯'
    deploy.main()


if __name__=='__main__':main()
