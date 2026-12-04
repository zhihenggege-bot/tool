"""Authorized V12.66 deployment using the verified316 backup/readback flow."""
from build_all_comp_latch_v1266_20261203 import R


def main():
    path = R / 'tools/deploy_lp_reset_v1264_20261203.py'
    source = path.read_text('utf8')
    for old, new in [
        ('from build_lp_reset_v1264_20261203 import OUT,OLD,DAY,inventory',
         'from build_all_comp_latch_v1266_20261203 import OUT,OLD,DAY,inventory'),
        ('PSC316_V12.64_PRODUCTION.hex', 'PSC316_V12.66_PRODUCTION.hex'),
        ('PSC316_V12.63_PRODUCTION.hex', 'PSC316_V12.65_PRODUCTION.hex'),
        ('低压复位ARM专项及回归.json', '整机锁定ARM专项及回归.json'),
        ('[316,12,64,2026,12,3]', '[316,12,66,2026,12,3]'),
        ('V12.64 FLASH', 'V12.66 FLASH')]:
        assert old in source, old
        source = source.replace(old, new)
    namespace = {'__name__': 'all_comp_latch_deploy', '__file__': str(path)}
    exec(compile(source, str(path), 'exec'), namespace)
    namespace['main']()


if __name__ == '__main__':
    main()
