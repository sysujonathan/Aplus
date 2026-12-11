"""Advisory receipts of local CLI checks. Never control a worker or an alert."""
from datetime import datetime, timezone, timedelta
from heapq import nlargest
import json
import math
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import time


_FOLDER = 'local-alert-worker-status'
_LOOP = re.compile(r'loop-[0-9]{1,12}\.json\Z')
_RECENT = 120  # recent evidence, not a process liveness check
_CHINA = timezone(timedelta(hours=8))
_ERRORS = {'source': '行情或数据', 'store': '本机数据库', 'io': '读写', 'unknown': '未确认原因'}


class WorkerReceipt:
    def __init__(self, runtime, *, once, clock=time, pid=None):
        self.folder = Path(runtime) / _FOLDER
        self.clock = clock
        self.path = self.folder / ('once.json' if once else f'loop-{os.getpid() if pid is None else int(pid)}.json')
        self.last = dict(v=1, state='checking', result='none', ok=0, done=0,
                         issue='', minute_failures=0, emitted=0)
        try:
            previous = _record(self.path)
            self.last.update((k, previous[k]) for k in ('result','ok','done','issue','minute_failures','emitted'))
        except (ValueError, OSError):
            pass
        self._pruned = False

    def mark(self, state, *, issue='', minute_failures=0, emitted=0):
        """Best effort. A read-only/broken status directory must not prevent ordinary checks."""
        stamp = self.clock()
        data = self.last
        data.update(state=state, stamp=stamp)
        if state in ('ok','error'):
            data.update(result=state, done=stamp, issue=issue if issue in _ERRORS else '',
                        minute_failures=int(minute_failures), emitted=int(emitted))
            if state == 'ok':
                data['ok'] = stamp
        tmp = None
        try:
            if self.folder.is_symlink():
                return False
            self.folder.mkdir(exist_ok=True)
            if not self._pruned:
                self._pruned = True
                # Only stale receipt files in our diagnostic directory; never the source/alert data.
                for old in self.folder.glob('loop-*.json'):
                    if _LOOP.fullmatch(old.name) and not old.is_symlink():
                        try:
                            if old.stat().st_mtime < stamp - 14 * 86400:
                                old.unlink(missing_ok=True)
                        except OSError:
                            pass
            with NamedTemporaryFile('w', dir=self.folder, delete=False, encoding='utf-8', prefix='.write-') as f:
                tmp = Path(f.name)
                json.dump(data, f, allow_nan=False, separators=(',', ':'))
            os.replace(tmp, self.path)
            return True
        except (OSError, ValueError):
            return False
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass


def _record(path):
    if path.is_symlink():
        raise ValueError('unexpected link')
    with path.open('rb') as f:
        raw = f.read(1025)
    if len(raw) > 1024:
        raise ValueError('size')
    r = json.loads(raw)
    if (not isinstance(r,dict) or r.get('v')!=1 or r.get('state') not in ('checking','ok','error','stopped')
            or r.get('result') not in ('none','ok','error') or r.get('issue') not in ('',*_ERRORS)
            or any(type(r.get(k)) not in (int,float) or not math.isfinite(r[k]) or not 0<=r[k]<=4_102_444_800
                   for k in ('stamp','ok','done')) or r['stamp']<=0
            or any(type(r.get(k)) is not int or r[k]<0 for k in ('minute_failures','emitted'))):
        raise ValueError('invalid receipt')
    return r


def _at(stamp):
    return datetime.fromtimestamp(stamp, tz=_CHINA).strftime('%m-%d %H:%M:%S')


def _clock_ok(r, now):
    return (max(r['stamp'], r['ok'], r['done']) <= now + 5 and r['done'] <= r['stamp'] + 5
            and r['ok'] <= r['done'] + 5)


def _result(r, now):
    if not _clock_ok(r, now):
        return '时钟不符，不能判为运行'
    if r['state']=='checking':
        state='最近开始检查，尚无本轮完成回执'
    elif r['state']=='stopped':
        state='已报告停止'
    else:
        state='已完成' if r['state']=='ok' else '检查失败'
    details=[]
    if r['result']=='error':
        details.append('最近失败：'+_ERRORS.get(r['issue'],'未确认原因'))
    if r['ok']:
        details.append('最近成功 '+_at(r['ok']))
    if r['minute_failures']:
        details.append(f"未恢复的分钟抓取异常 {r['minute_failures']} 只")
    if r['done'] and r['result']=='ok':
        details.append(f"最近完成轮本机终端输出 {r['emitted']} 条")
    return f"{state}（{'；'.join(details)}）" if details else state


def status_text(runtime, *, now=None):
    """Read at most 32 recent loop receipts. No creation/write on the UI path."""
    now=time() if now is None else now
    folder=Path(runtime)/_FOLDER
    if not folder.exists():
        return '独立检查：无本机回执，后台状态未确认。'
    if not folder.is_dir() or folder.is_symlink():
        return '独立检查：状态目录不可读，后台状态未确认。'
    loops=[]; once=None; unknown=False
    try:
        paths=nlargest(32, (p for p in folder.glob('loop-*.json') if _LOOP.fullmatch(p.name)),
                       key=lambda p:p.stat().st_mtime)
        for path in [*paths,folder/'once.json']:
            try:
                record=_record(path)
            except FileNotFoundError:
                continue
            except (OSError,ValueError,UnicodeError):
                unknown=True
                continue
            if path.name=='once.json': once=record
            else: loops.append(record)
    except OSError:
        return '独立检查：状态目录不可读，后台状态未确认。'
    current=[r for r in loops if r['state']!='stopped' and -5<=now-r['stamp']<=_RECENT
             and _clock_ok(r, now)]
    if current:
        latest=max(current,key=lambda r:r['stamp'])
        bad=sum(r['result']=='error' or bool(r['minute_failures']) for r in current)
        msg=f'持续检查：近 {_RECENT} 秒有 {len(current)} 份回执（异常 {bad}），不证明此刻存活；'+_result(latest,now)
    elif loops:
        latest=max(loops,key=lambda r:r['stamp'])
        msg='持续检查：无近期活动依据；最近回执 '+_at(latest['stamp'])+' '+_result(latest,now)
    else:
        msg='持续检查：无本机回执，后台状态未确认'
    if once:
        msg+='。单轮（非持续监控） '+_at(once['stamp'])+' '+_result(once,now)
    if unknown: msg+='。部分状态记录不可读'
    return msg+'。'
