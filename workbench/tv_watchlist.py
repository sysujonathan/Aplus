"""TradingView text watchlists for symbols Aplus can identify unambiguously."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import re
from tempfile import NamedTemporaryFile

from .external_quotes import BTC_CODE, ES_CODE


EXCHANGES = {'SSE': 'sh', 'SZSE': 'sz'}
EXTERNAL = {'BINANCE:BTCUSDT': BTC_CODE, 'CME_MINI:ES1!': ES_CODE}
SYMBOL_ALIASES = {'INDEX:000001': 'sh.000001'}
PREFIXES = {prefix: exchange for exchange, prefix in EXCHANGES.items()}
EXTERNAL_SYMBOLS = {code: symbol for symbol, code in EXTERNAL.items()}
MAX_BYTES = 2 * 1024 * 1024
MAX_SYMBOLS = 5000


@dataclass
class WatchlistImport:
    codes: list[str]
    sections: dict[str, str]
    section_names: list[str]
    unsupported: list[str]
    duplicates: int


def _group_name(name):
    if not name or len(name) > 40 or ',' in name or any(ord(char) < 32 for char in name):
        raise ValueError('TXT 分组名须为 1–40 个字符，且不含半角逗号或控制字符')
    return name


def parse_watchlist(text):
    codes, sections, section_names, unsupported = {}, {}, {}, {}
    group, duplicates = '', 0
    for token in re.split(r'[,\r\n]', text.lstrip('\ufeff')):
        token = token.strip()
        if not token:
            continue
        if token.startswith('###'):
            group = _group_name(token[3:].strip())
            section_names[group] = None
            if len(section_names) > MAX_SYMBOLS:
                raise ValueError(f'一次最多导入 {MAX_SYMBOLS} 个分组')
            continue
        symbol = token.upper()
        exchange, _, number = symbol.partition(':')
        code = EXTERNAL.get(symbol) or SYMBOL_ALIASES.get(symbol)
        if exchange in EXCHANGES and re.fullmatch(r'[0-9]{6}', number):
            code = f'{EXCHANGES[exchange]}.{number}'
        if not code:
            unsupported[token] = None
        elif code in codes:
            duplicates += 1
        else:
            codes[code] = None
            if group:
                sections[code] = group
            if len(codes) > MAX_SYMBOLS:
                raise ValueError(f'一次最多导入 {MAX_SYMBOLS} 个标的')
    return WatchlistImport(list(codes), sections, list(section_names), list(unsupported), duplicates)


def read_watchlist(path):
    with Path(path).open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('TXT 文件不能超过 2 MB')
    return parse_watchlist(data.decode('utf-8-sig'))


def format_watchlist(codes, sections, section_names=()):
    groups, unsupported = {_group_name(name): [] for name in section_names}, []
    for code in dict.fromkeys(codes):
        prefix, _, ticker = code.partition('.')
        symbol = EXTERNAL_SYMBOLS.get(code)
        if prefix in PREFIXES and re.fullmatch(r'[0-9]{6}', ticker):
            symbol = f'{PREFIXES[prefix]}:{ticker}'
        if not symbol:
            unsupported.append(code)
            continue
        group = sections.get(code, '')
        if group:
            _group_name(group)
        groups.setdefault(group, []).append(symbol)
    # Bare tickers belong before the first section in the TXT format.
    tokens = groups.pop('', [])
    for group, symbols in groups.items():
        tokens.extend((f'###{group}', *symbols))
    return ','.join(tokens), unsupported


def write_watchlist(path, text):
    target = Path(path)
    staged = None
    try:
        with NamedTemporaryFile(mode='w', dir=target.parent, encoding='utf-8',
                                prefix='.watchlist-', suffix='.tmp', delete=False) as stream:
            staged = Path(stream.name)
            stream.write(text + '\n')
        os.replace(staged, target)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
