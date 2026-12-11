"""Two anonymous demo-mode GETs for the existing OKX instruments. No account/session."""
from contextlib import closing
from datetime import datetime, timezone
from http.client import HTTPException
import json
import re
from time import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener

from .okx_spot import HOSTS, INSTRUMENT as SPOT, OKXError, _NoRedirect, _positive_decimal
from .okx_swap import INSTRUMENT as SWAP

_INSTRUMENTS = {'SPOT': SPOT, 'SWAP': SWAP}
_LIMIT = 64 * 1024
_MAX_QUOTE_AGE_MS = 60_000
_STATES = {'live': '连续交易', 'suspend': '暂停', 'preopen': '未开盘',
           'test': '测试', 'settling': '结算中', 'rebase': '调整中', 'post_only': '仅挂单'}


def _row(open_url, host, path, instrument):
    req = Request('https://' + host + path, headers={'Accept': 'application/json',
                  'x-simulated-trading': '1', 'User-Agent': 'Aplus/OKX-public-demo'}, method='GET')
    try:
        with closing(open_url(req, timeout=6)) as response:
            if response.status != 200:
                raise OKXError(f'公开接口 HTTP {int(response.status)}')
            payload = response.read(_LIMIT + 1)
        if len(payload) > _LIMIT:
            raise ValueError('size')
        result = json.loads(payload)
    except HTTPError as error:
        error.close()
        raise OKXError(f'公开接口 HTTP {error.code}，请核对网络和所选地区') from None
    except (OSError, HTTPException, ValueError):
        raise OKXError('无法读取所选地区的公开接口') from None
    if not isinstance(result, dict) or result.get('code') != '0':
        raise OKXError('所选地区未返回有效的公开数据')
    data = result.get('data')
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict) or data[0].get('instId') != instrument:
        raise OKXError('公开接口没有返回该指定品种的唯一记录')
    return data[0]


def _num(row, name):
    try:
        return format(_positive_decimal(row[name], name), 'f')
    except (ValueError, KeyError, TypeError):
        raise OKXError('公开回执的价格或规格不完整') from None


def public_demo_check(region, kind, *, opener=None, clock=time):
    """One snapshot, no retries/fallback across domains, no private transport or fee guessing."""
    if region not in HOSTS or kind not in _INSTRUMENTS:
        raise OKXError('请选择已有的账户地区和品种')
    host, instrument = HOSTS[region], _INSTRUMENTS[kind]
    open_url = opener or build_opener(_NoRedirect()).open
    spec_path = '/api/v5/public/instruments?' + urlencode({'instType': kind, 'instId': instrument})
    row = _row(open_url, host, spec_path, instrument)
    if row.get('instType') != kind or (kind == 'SPOT' and
            (row.get('baseCcy'), row.get('quoteCcy')) != ('BTC', 'USDT')) or (kind == 'SWAP' and
            (row.get('ctType'), row.get('ctValCcy'), row.get('settleCcy')) != ('linear', 'BTC', 'USDT')):
        raise OKXError('公开回执的品种或计价单位与面板不一致')
    state = row.get('state')
    status = _STATES.get(state, '状态未识别') if isinstance(state, str) else '状态未识别'
    source = f'模拟请求 · {region} · {host} · {instrument} · 公开状态：{status}'
    if state != 'live':
        return source + '。不提供参考报价；账户、权限和费率未验证。'
    unit = 'BTC' if kind == 'SPOT' else '张'
    spec = (f"价格步长 {_num(row, 'tickSz')} USDT；数量步长 {_num(row, 'lotSz')} {unit}，"
            f"最小数量 {_num(row, 'minSz')} {unit}")
    if kind == 'SWAP':
        # ctMult=1 for the supported linear BTC contract; do not assume another multiplier.
        if row.get('ctMult') not in ('1', '1.0', '1.00'):
            raise OKXError('公开合约乘数未核实，不能换算 BTC')
        spec += f"；每张 {_num(row, 'ctVal')} BTC"
    try:
        ticker = _row(open_url, host, '/api/v5/market/ticker?' + urlencode({'instId': instrument}), instrument)
        if ticker.get('instType') != kind or not isinstance(ticker.get('ts'), str) or not re.fullmatch(r'[0-9]{13}', ticker['ts']):
            raise OKXError('行情时间或品种不符')
        stamp = int(ticker['ts'])
        stamp_text = datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).strftime('%Y-%m-%d %H:%M:%S UTC')
        age = int(clock() * 1000) - stamp
        if not -5_000 <= age <= _MAX_QUOTE_AGE_MS:
            raise OKXError(f'行情已过期或时钟不符（回执：{stamp_text}）')
        quote = f"成交参考价 {_num(ticker, 'last')} USDT（{stamp_text}，一次快照）"
    except OKXError as error:
        quote = f'参考报价不可用：{error}'
    return f'{source}\n{spec}\n{quote}。账户、权限和费率未验证。'
