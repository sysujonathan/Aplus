"""Run with python -m tests.entry_plan_probe from the repository root."""
from statistics import median
from timeit import repeat

import pandas as pd

from workbench.strategies import StrategyRegistry, StrategySpec, signal_at_end


def awil_bars():
    bars = pd.DataFrame(dict(date=pd.bdate_range('2026-01-01', periods=180).strftime('%Y-%m-%d'),
                             open=120., high=122., low=119., close=121., volume=100000.))
    for i, (high, low) in enumerate([(155., 150.), (151., 146.), (153., 147.),
                                     (150., 144.89), (151.89, 146.)], 175):
        bars.loc[i, ['open', 'high', 'low', 'close']] = [low + .1, high, low, high - .01]
    bars.attrs['code'] = 'sh.600809'
    return bars


def awil_spec():
    key = 'STRATEGY_AWIL'
    return StrategySpec(key, key, StrategyRegistry._strategies[key]['class'], {}, '', ['daily'], 'active', '')


if __name__ == '__main__':
    spec, bars = awil_spec(), awil_bars()
    def scan():
        return signal_at_end(spec, bars)
    print(scan()['entry'], flush=True)
    print('ms/scan', median(repeat(scan, number=20, repeat=9)) * 50)
