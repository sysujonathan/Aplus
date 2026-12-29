"""Built-in manual candidate reviews, separate from frozen trade-strategy adapters."""
from dataclasses import dataclass
from typing import Callable

from .strategies import verify_frozen


@dataclass(frozen=True)
class ManualReviewSpec:
    """Built-in candidate review contract, separate from executable trade strategies.

    The existing catalog and frozen core registry keep their original semantics.
    A manual review cannot be enabled for the formal scan, backtest, or plan
    pipeline: it has no trading-price/strategy-instance interface.
    """
    id: str
    name: str
    source: str
    scope: str
    timeframe: str
    scanner: Callable
    frame_loader: Callable
    state: str = "research"

    def run(self, root, progress, check_stop):
        verify_frozen()
        report = self.scanner(root, progress, check_stop)
        if report.get('strategy') != self.id:
            raise ValueError('人工复核回执策略版本不一致')
        return report


def manual_review_catalog():
    """Explicit opt-in registrations; not part of catalog() or the auto scan pool."""
    from .wdp_review import REVISION, SOURCE, scan, review_frame
    return {REVISION: ManualReviewSpec(
        REVISION, 'WDP · 日线三推人工复核', SOURCE, '沪深主板', 'daily', scan, review_frame
    )}
