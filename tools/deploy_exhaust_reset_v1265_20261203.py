"""Reuse verified316-only backup/program/readback flow with exact new package."""
from pathlib import Path
from build_exhaust_reset_v1265_20261203 import R


def main():
    path=R/'tools/deploy_lp_reset_v1264_20261203.py'
    src=path.read_text('utf8')
    for a,b in [
        ('from build_lp_reset_v1264_20261203 import OUT,OLD,DAY,inventory','from build_exhaust_reset_v1265_20261203 import OUT,OLD,DAY,inventory'),
        ('PSC316_V12.64_PRODUCTION.hex','PSC316_V12.65_PRODUCTION.hex'),
        ('PSC316_V12.63_PRODUCTION.hex','PSC316_V12.64_PRODUCTION.hex'),
        ('低压复位ARM专项及回归.json','排气高温人工复位ARM专项及回归.json'),
        ('[316,12,64,2026,12,3]','[316,12,65,2026,12,3]'),
        ('V12.64 FLASH','V12.65 FLASH')]:
        assert a in src,a;src=src.replace(a,b)
    ns={'__name__':'exhaust_deploy','__file__':str(path)}
    exec(compile(src,str(path),'exec'),ns);ns['main']()


if __name__=='__main__':main()
