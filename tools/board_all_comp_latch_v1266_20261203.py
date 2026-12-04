"""V12.66 relay bench: single protection, all-failed hold and fresh HMI reset.

Production1300=0; normal HMI DI polarity and raw NTC acquisition stimuli only.
No fault/output/demand/timer/cumulative writes. Formal protection times retained.
"""
import json
import time
import traceback
import board_lp_reset_v1264_20261203 as previous
from build_all_comp_latch_v1266_20261203 import OUT, DAY, inventory

base = previous.base
for m in (previous, previous.previous, previous.prior, previous.prior.normal,
          previous.prior.normal.previous, previous.prior.normal.previous.previous,
          previous.ntc, base):
    m.DAY = DAY
base.I = OUT / 'PRODUCTION/PSC330_V10.90_PRODUCTION.hex'
base.O = OUT / 'PRODUCTION/PSC316_V12.66_PRODUCTION.hex'
previous.prior.normal.previous.previous.inventory = inventory


class Capture(previous.ContinuousCapture):
    def sample(self, gap):
        row = super().sample(gap)
        self.feeding = True
        try:
            row['parameters']['1501'] = self.p(1501)
            row['unit_latch'] = self.mem('OutdoorAllCompFaultLatched', 1)[0]
            row['unit_fault'] = self.mem('UnitLevelFault', 1)[0]
            row['feed_count'] = self.feed_count
            for a in (2598, 2599, 2037, 2038, 2165, 2166):
                self.feed()
                row['indoor'][str(a)] = self.b.words(self.b.boards['330'],
                    self.b.sy['330']['Parameter']+2*a, 1)[0]
                self.feed()
            row['max_feed_gap_s'] = self.max_feed_gap
            return row
        finally:
            self.feeding = False


class Bench(previous.Bench):
    def __init__(self):
        self.latch_stream = None
        super().__init__()
        self.q.update(scope=__doc__, versions={'330': '10.90', '316': '12.66'},
                      all_comp_cases=[], single_comp_cases=[])
        self.save()

    def sample(self):
        z = super().sample()
        for u, v in z['outdoor'].items():
            t = self.boards['外机'+u]
            v['unit_latch'] = self.mem(t, self.sy['316']['OutdoorAllCompFaultLatched'], 1)[0]
            v['unit_fault'] = self.mem(t, self.sy['316']['UnitLevelFault'], 1)[0]
        t = self.boards['330']
        z['indoor']['fault_status'] = self.words(t, self.sy['330']['Parameter']+2*2598, 4)
        z['indoor']['fault_mirrors'] = {
            str(a): self.words(t, self.sy['330']['Parameter']+2*a, 2)
            for a in (2022, 2037, 2150, 2165)}
        if self.latch_stream is None:
            self.latch_stream = self.path.with_name(self.path.stem+'_整机锁定及DO.jsonl').open('x', encoding='utf8', buffering=1)
        self.latch_stream.write(json.dumps(z, ensure_ascii=False, separators=(',', ':'))+'\n')
        return z

    def all_healthy(self, z):
        return super().all_healthy(z) and all(
            v['unit_latch'] == v['unit_fault'] == 0 and not (v['p']['1501'] & 16)
            for v in z['outdoor'].values())

    @staticmethod
    def protected(v):
        return v['unit_latch'] == v['unit_fault'] == 1 and bool(v['p']['1501'] & 16) and not any(v['gpio'][:6])

    def lp_single(self):
        before = self.prepare('single LP1 both boards', low=True)
        old = self.rd(3)
        self.allow_fault = True
        self.write(3, 1-old)
        alarm = self.wait('single LP1 affected comp off healthy comp2 held', lambda z: all(
            v['p']['600'] == 1 and v['p']['601'] == 0 and v['unit_latch'] == v['unit_fault'] == 0
            and v['gpio'][0] == v['gpio'][4] == 0 and v['gpio'][1] == v['gpio'][5] == 1
            for v in z['outdoor'].values()), 35, healthy=False)
        def held(z):
            for v in z['outdoor'].values():
                assert v['unit_latch'] == v['unit_fault'] == 0
                assert v['gpio'][0] == v['gpio'][4] == 0 and v['gpio'][1] == v['gpio'][5] == 1
        self.hold('single LP1 no whole-unit latch', 12, held)
        self.write(3, old)
        recovered = self.wait('single LP1 automatic alarm clearance WITHOUT reset', self.all_healthy, 40, healthy=False)
        self.q['single_comp_cases'].append(dict(label='single LP1 both boards', passed=True,
            before=before, alarm=alarm, automatic_recovery=recovered))
        self.save()
        self.prepare('single LP1 original restart', low=True)
        print('SINGLE LP1 BOTH BOARDS PASS', flush=True)

    def lp_all(self):
        before = self.prepare('both LP both boards', low=True)
        original = {a: self.rd(a) for a in (3, 5)}
        self.allow_fault = True
        for a, old in original.items(): self.write(a, 1-old)
        alarm = self.wait('both LP both boards all failed', lambda z: all(
            self.protected(v) and v['p']['600'] == v['p']['601'] == 1
            for v in z['outdoor'].values()), 40, healthy=False)
        stages = []
        def held(z):
            assert all(self.protected(v) for v in z['outdoor'].values()), z
        def stage(label, seconds):
            rows = self.hold(label, seconds, held)
            stages.append(dict(label=label, requested_seconds=seconds, **rows))
            self.save()
        self.reset()
        stage('both LP reset rejected while both still abnormal', 15)
        self.write(3, original[3])
        partial = self.wait('LP1 repaired LP2 active whole-unit hold', lambda z: all(
            self.protected(v) and v['p']['600'] == 0 and v['p']['601'] == 1
            for v in z['outdoor'].values()), 35, healthy=False)
        self.reset()
        stage('partial LP recovery reset rejected', 15)
        self.write(5, original[5])
        repaired = self.wait('both LP alarms clear WITHOUT reset latch retained', lambda z: all(
            self.protected(v) and v['p']['600'] == v['p']['601'] == 0
            for v in z['outdoor'].values()), 35, healthy=False)
        stage('both LP repaired125s WITHOUT reset no restart', 125)
        assert self.last['indoor']['p']['861'] == 1
        assert all((x & 16) for x in self.last['indoor']['fault_status'][:2])
        assert all(v['p']['805'] == v['p']['806'] == v['p']['809'] == v['p']['810'] == 0
                   for v in self.last['outdoor'].values())
        self.reset()
        accepted = self.wait('both LP repaired fresh reset releases both units', self.all_healthy, 40, healthy=False)
        case = dict(label='both LP both boards', passed=True, before=before, alarm=alarm,
            partial_repair=partial, all_repaired_without_reset=repaired, stages=stages,
            reset_accepted=accepted)
        self.q['all_comp_cases'].append(case)
        self.save()
        case['reloaded'] = self.prepare('both LP repaired normal reloading')
        self.save()
        print('BOTH LP WHOLE-UNIT RESET BOTH BOARDS PASS', flush=True)

    def probe_all(self, name):
        label = name+' exhaust probes whole-unit reset'
        self.prepare(label)
        self.allow_fault = True
        self.active = Capture(self, name)
        self.q['raw_captures'].append(dict(name=name, path=self.active.path.name,
            original_raw=self.active.original))
        case = dict(label=label, name=name, trace=self.active.path.name, stages=[], resets=[])
        u = int(name[-1])
        def check(rows, tail, alarms, locked, single=False):
            r = dict(probe_alarms=all([z['parameters']['615'], z['parameters']['616']] == alarms for z in tail),
                whole_unit_layer=all(z['unit_latch'] == z['unit_fault'] == int(locked)
                    and bool(z['parameters']['1501'] & 16) == locked for z in tail),
                other_outdoor_kept_running=all(all(g[:2]+g[4:6]) for z in rows for g in z['other_gpio'].values()),
                production=all(z['indoor']['1299'] == z['indoor']['1300'] == 0 for z in rows),
                refresh_gap_under50ms=max(z['max_feed_gap_s'] for z in rows) < .05)
            if locked: r['all_equipment_DO_off'] = all(not any(z['gpio'][:6]) for z in tail)
            if single:
                r['healthy_comp1_fourway_held'] = all(z['gpio'][0] == z['gpio'][4] == 1 for z in rows)
                r['affected_comp2_fourway_off'] = all(z['gpio'][1] == z['gpio'][5] == 0 for z in tail)
            return r
        def hold(stage, seconds, **kw):
            rows = self.raw_hold(label+' '+stage, seconds, lambda rows, tail: check(rows, tail, **kw))
            case['stages'].append(dict(stage=stage, seconds=seconds, checks=self.q['s01_cases'][-1]['checks'],
                first=rows[0], last=rows[-1]))
            self.save()
            return rows
        def reset(stage):
            self.reset()
            case['resets'].append(dict(stage=stage, **self.q['normal_resets'][-1]))
            self.save()
        self.active.temp(4, 'invalid_raw0')
        hold('single comp2 probe fault leaves comp1 running', 12, alarms=[0, 1], locked=False, single=True)
        self.active.temp(3, 'invalid_raw0')
        hold('both probes fault whole-unit locked', 12, alarms=[1, 1], locked=True)
        reset('both probes invalid')
        hold('invalid-probe reset rejected', 15, alarms=[1, 1], locked=True)
        with self.active.lock: self.active.values[3] = self.active.original[3]
        hold('probe1 repaired probe2 active', 8, alarms=[0, 1], locked=True)
        reset('one probe still invalid')
        hold('partial repair reset rejected', 15, alarms=[0, 1], locked=True)
        with self.active.lock: self.active.values[4] = self.active.original[4]
        hold('both probe alarms auto-clear unit locked', 8, alarms=[0, 0], locked=True)
        rows = hold('both probes repaired125s WITHOUT reset', 125, alarms=[0, 0], locked=True)
        assert all(z['unit_latch'] == 1 and not any(z['gpio'][:6]) for z in rows)
        assert all(z['indoor']['861'] == 1 and (z['indoor'][str(2597+u)] & 16) for z in rows)
        reset('both probes repaired fresh reset')
        hold('valid reset releases whole-unit latch', 15, alarms=[0, 0], locked=False)
        case['passed'] = True
        self.q['all_comp_cases'].append(case)
        self.save()
        self.release_raw()
        self.wait(label+' physical inputs restored alarms clear', self.all_healthy, 40, healthy=False)
        case['reloaded'] = self.prepare(label+' original restart gates')
        self.save()
        print('BOTH PROBES WHOLE-UNIT RESET PASS', name, flush=True)

    def run(self):
        self.start_heat()
        self.lp_single()
        self.lp_all()
        for name in ('外机1', '外机2'):
            self.probe_all(name)
        self.q['sequence_completed'] = True
        self.save()

    def close(self):
        try:
            super().close()
        finally:
            if self.latch_stream: self.latch_stream.close()


def main():
    assert json.loads((DAY/'烧录记录.json').read_text('utf8'))['passed']
    b = None
    try:
        b = Bench()
        print('V12.66 ALL-COMPRESSOR RESET BOARD START', b.path, flush=True)
        b.run()
    except BaseException:
        if b:
            b.q['error'] = traceback.format_exc()
            b.save()
        raise
    finally:
        if b: b.close()
    print('V12.66 ALL-COMPRESSOR RESET BOARD SEQUENCE FINISHED', b.path, flush=True)


if __name__ == '__main__':
    main()
