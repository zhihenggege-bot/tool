"""Execute both real ARM PID paths and their interlocks, without hardware."""
import json
from test_defrost_lifecycle_arm import Firmware, ROOT

OUT = ROOT / '.codex-tmp/eev_start_hold_v1065_v1247_20261118'
IMAGES = {
    '330': OUT / 'PRODUCTION/PSC330_V10.65_PRODUCTION.axf',
    '316': OUT / 'PRODUCTION/PSC316_V12.47_PRODUCTION.axf',
}
OLD = {
    '330': ROOT / '.codex-tmp/local_remote_v1064_20261117/PRODUCTION/PSC330_V10.64_PRODUCTION.axf',
    '316': ROOT / '.codex-tmp/vfd_unload_min30_v1063_v1246_20261117/PRODUCTION/PSC316_V12.46_PRODUCTION.axf',
}


class Rig:
    def __init__(self, board, path=None):
        self.board = board
        self.f = f = Firmware(path or IMAGES[board])
        self.flag, self.count, self.close, self.init = (0x20060000 + 16*i for i in range(4))
        self.old = 1153 if board == '330' else 809
        self.new = 1145 if board == '330' else 805
        for a, v in {10: 500, 12: 500, 19: 30, 80: 1, 107: 1}.items():
            f.p(a, v)
        if board == '330':
            for a, v in {214: 5, 236: 0, 709: 2, 365: 1, 411: 200, 366: 50,
                         367: 20, 16: 1, 368: 5, 369: 100, 370: 0, 371: 20}.items():
                f.p(a, v)
            for i in range(8):
                f.p(250+i, 1)
            for u in range(1, 5):
                for c in range(2):
                    f.field(True, u, 'CompControl', c, 1)
                    f.field(False, u, 'CompStatus', c, 2)
                    f.field(False, u, 'BII', c, 150)
                    f.field(False, u, 'BII', c+2, 50)
        else:
            for a, v in {1: 1, 200: 1, 201: 200, 198: 50, 202: 20, 203: 1,
                         199: 5, 204: 100, 205: 0, 206: 20,
                         1437: 150, 1438: 150, 527: 50, 528: 50}.items():
                f.p(a, v)
            for i in range(2):
                f.var('output', 1, i, 1)
        self.reset(0)

    def reset(self, channel, delay=30, current=200):
        self.channel = channel
        self.f.p(19, delay)
        self.f.p(self.old+channel, current)
        self.f.p(self.new+channel, current)
        for addr, value in ((self.flag, 1), (self.count, 0), (self.close, 0), (self.init, 0)):
            self.f.write(addr, value)
        self.ready(True)

    def ready(self, value):
        if self.board == '330':
            self.f.field(False, self.channel//2+1, 'CompStatus', self.channel%2, 2 if value else 0)
        else:
            self.f.var('output', int(value), self.channel, 1)

    def call(self, seconds=0, pid_tick=0):
        self.f.var('uc1s', seconds)
        self.f.var('uc100ms', pid_tick)
        if self.board == '330':
            self.f.call('EEVSpecAutoAction', self.channel, self.flag, self.count, self.close, self.init)
        else:
            self.f.call('EEVSpecAutoAction', self.channel, self.flag, self.count)
        return self.f.p(self.new+self.channel)

    def phase(self):
        return self.f.read(self.flag)


def timer_matrix(board):
    r = Rig(board)
    cases = []
    for channel in range(8 if board == '330' else 2):
        for delay in (0, 1, 5, 30, 90, 999):
            r.reset(channel, delay, current=100)
            # Neither waiting for valve movement nor missing run feedback consumes hold time.
            for _ in range(3):
                assert r.call(1) == 200 and r.phase() == 1
                assert r.f.read(r.count) == 0
            r.f.p(r.old+channel, 200)
            r.ready(False)
            for _ in range(3):
                r.call(1)
                assert r.phase() == 1 and r.f.read(r.count) == 0
            r.ready(True)
            r.call()
            assert r.phase() == (2 if delay else 0)
            for _ in range(20):
                assert r.call() == 200  # CPU scans without a second tick cannot advance the hold.
            for elapsed in range(1, delay+1):
                assert r.call(1) == 200
                assert r.phase() == (0 if elapsed == delay else 2), (board, channel, delay, elapsed)
            # Two history samples precede a real PID step; the hold must not disable PID forever.
            changed = False
            for _ in range(40):
                if r.call(pid_tick=1) != 200:
                    changed = True
                    break
            assert changed, (board, channel, delay, 'PID never resumed')
            cases.append(dict(channel=channel+1, delay=delay, passed=True))
    return cases


def interruption_cases(board):
    r = Rig(board)
    cases = []
    for interruption in ('feedback_lost', 'position_not_ready', 'normal_stop', 'mode_change', 'defrost'):
        r.reset(0, 5)
        r.call()
        for _ in range(3):
            r.call(1)
        f = r.f
        if interruption == 'feedback_lost':
            r.ready(False)
        elif interruption == 'position_not_ready':
            f.p(r.old, 100)
        elif interruption == 'normal_stop':
            if board == '330':
                f.field(True, 1, 'CompControl', 0, 0)
            else:
                r.ready(False)
        elif interruption == 'mode_change':
            f.p(236 if board == '330' else 1, 1 if board == '330' else 0)
        else:
            if board == '330':
                f.p(236, 1)
                f.field(False, 1, 'CanDefrost', 0, 8)
                f.p(21, 350)
            else:
                f.var('SysHaveDef', 1, 0, 1)
        r.call(1)
        assert r.phase() == 1 and f.read(r.count) == 0, (board, interruption)
        if interruption == 'defrost':
            assert f.p(r.new) == 350 if board == '330' else f.p(r.new) < 200
        if board == '330':
            f.p(236, 0)
            f.field(True, 1, 'CompControl', 0, 1)
            f.field(False, 1, 'CanDefrost', 0, 0)
        else:
            f.p(1, 1)
            f.var('SysHaveDef', 0, 0, 1)
        r.ready(True)
        f.p(r.old, 200)
        r.call()
        assert r.phase() == 2
        for _ in range(4):
            r.call(1)
            assert r.phase() == 2
        r.call(1)
        assert r.phase() == 0
        cases.append(dict(interruption=interruption, complete_hold_restarted=True))
    return cases


def interlock_preservation(board):
    rows = []
    cases = ('fault', 'emergency', 'manual', 'stopped', 'defrost') if board == '330' else ('fault', 'manual', 'stopped', 'defrost')
    for case in cases:
        states = []
        for image in (OLD[board], IMAGES[board]):
            r = Rig(board, image)
            f = r.f
            # Complete the existing power-on homing gate before injecting a service state.
            f.var('uc1s', 1)
            f.call('EEV_Action', 0)
            if board == '330':
                f.p(r.old, 0)
                f.call('EEV_Action', 0)
            f.p(r.old, 200)
            if board == '316':
                for _ in range(25):
                    f.call('EEV_Action', 0)
            f.p(r.old, 200)
            f.p(r.new, 200)
            f.var('uc1s', 0)
            if board == '330':
                if case == 'fault':
                    f.p(710, 1)
                elif case == 'emergency':
                    f.p(1406, 1)
                elif case == 'manual':
                    f.p(709, 0)
                    f.p(1300, 1)
                    f.p(1062, 350)
                    f.p(1063, 1)
                elif case == 'stopped':
                    f.p(709, 0)
                else:
                    f.p(236, 1)
                    f.p(21, 350)
                    f.field(False, 1, 'CanDefrost', 0, 8)
            else:
                if case in ('fault', 'emergency'):
                    f.var('UnitLevelFault', 1)
                elif case == 'manual':
                    r.ready(False)
                    f.p(155, 350)
                    f.p(156, 1)
                elif case == 'stopped':
                    r.ready(False)
                else:
                    f.var('SysHaveDef', 1, 0, 1)
            f.call('EEV_Action', 0)
            if case in ('fault', 'emergency', 'stopped') or (board == '316' and case == 'defrost'):
                for _ in range(3):
                    f.var('uc1s', 0)
                    f.call('EEV_Action', 0)
                    f.var('uc1s', 1)
                    f.call('EEV_Action', 0)
            states.append([f.p(r.new), f.p(r.old)])
        assert states[0] == states[1], (board, case, states)
        if case == 'manual':
            assert states[1][0] == 350, (board, case, states)
        if board == '330' and case == 'defrost':
            assert states[1][0] == 350
        if case in ('fault', 'emergency', 'stopped') or (board == '316' and case == 'defrost'):
            assert states[1][0] < 200, (board, case, states)
        rows.append(dict(case=case, old_and_new_equal=True, target=states[1][0]))
    return rows


def main():
    results = []
    for board in ('330', '316'):
        old, new = Rig(board, OLD[board]), Rig(board)
        pid_trace = []
        for r in (old, new):
            r.f.write(r.flag, 0)
        for _ in range(100):
            values = [r.call(pid_tick=1) for r in (old, new)]
            assert values[0] == values[1], (board, 'running PID changed', values)
            pid_trace.append(values[1])
            for r in (old, new):
                r.f.p(r.old, values[1])
        row = dict(board=board, timers=timer_matrix(board),
                   interruptions=interruption_cases(board),
                   preservation=interlock_preservation(board),
                   post_hold_PID_old_and_new_equal_100_scans=True, passed=True)
        results.append(row)
        print('ARM PASS', board, len(row['timers']), 'timer cases,',
              len(row['interruptions']), 'restart cases,', len(row['preservation']), 'preservation cases', flush=True)
    report = dict(hardware_access=False, profile='PRODUCTION', results=results)
    (OUT / 'ARM_regression.json').write_text(json.dumps(report, indent=2), 'utf8')


if __name__ == '__main__':
    main()
