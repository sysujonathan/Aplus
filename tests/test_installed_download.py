"""Exercise the installed updater across fresh GUI transactions."""
import hashlib
import io

import pytest

from tests.test_installed_distribution import manifest
from workbench import installed_update as update

RAW = b'installer bytes'


class Response(io.BytesIO):
    def __init__(self, body, content_range=None, error=None):
        super().__init__(body)
        self.status = 206 if content_range else 200
        self.headers = {'Content-Range': content_range}
        self.error = error

    def read(self, count):
        chunk = super().read(count)
        if not chunk and self.error:
            raise self.error
        return chunk


@pytest.fixture
def server(monkeypatch):
    calls, delays = [], []
    monkeypatch.setattr(update.time, 'sleep', delays.append)

    def serve(*responses, target=None):
        replies = iter(responses)

        def open_url(request, timeout):
            assert request.full_url == (target or manifest())['package']['url']
            assert 0 < timeout <= 30
            calls.append(request.get_header('Range'))
            return next(replies, Response(b''))
        return open_url
    return serve, calls, delays


def transaction(root, name):
    folder = root / 'updates' / name
    folder.mkdir(parents=True)
    return folder / 'setup.exe'


@pytest.mark.parametrize('error', [ConnectionResetError(), TimeoutError(), None],
                         ids=['disconnect', 'stall', 'short-eof'])
def test_resume_after_interruption(tmp_path, server, error):
    serve, calls, delays = server
    path = transaction(tmp_path, 'first')
    seen = []
    update.download(manifest(), path, opener=serve(
        Response(RAW[:5], error=error), Response(RAW[5:], 'bytes 5-14/15')),
        progress=lambda done, total: seen.append((done, total)))
    assert calls == [None, 'bytes=5-'] and delays[0] > 0
    assert seen[0] == (0, 15) and seen[-1] == (15, 15) and (5, 15) in seen
    update.verify_package(manifest(), path)


def test_exhaustion_then_new_transaction(tmp_path, server):
    serve, calls, delays = server
    first = transaction(tmp_path, 'first')
    with pytest.raises(ValueError, match='当前版本未改动'):
        update.download(manifest(), first, opener=serve(Response(RAW[:5])))
    assert not first.exists() and 1 < len(calls) <= 6
    assert len(delays) == len(calls)-1 and delays[-1] > delays[0] > 0
    second = transaction(tmp_path, 'second')
    update.download(manifest(), second, opener=serve(Response(RAW[5:], 'bytes 5-14/15')))
    assert calls[1:] == ['bytes=5-'] * (len(calls)-1)
    assert not first.exists() and second.read_bytes() == RAW


def test_range_ignored_restarts(tmp_path, server):
    serve, calls, _ = server
    path = transaction(tmp_path, 'first')
    update.download(manifest(), path, opener=serve(Response(RAW[:5]), Response(RAW)))
    assert calls == [None, 'bytes=5-'] and path.read_bytes() == RAW


def test_wrong_range_never_appended(tmp_path, server):
    serve, calls, _ = server
    path = transaction(tmp_path, 'first')
    update.download(manifest(), path, opener=serve(
        Response(RAW[:5]), Response(b'x'*11, 'bytes 4-14/15'), Response(RAW)))
    assert calls == [None, 'bytes=5-', None] and path.read_bytes() == RAW


@pytest.mark.parametrize('new', [b'x'*15, b'y'*16])
def test_changed_package_discards_partial(tmp_path, server, new):
    serve, calls, _ = server
    with pytest.raises(ValueError):
        update.download(manifest(), transaction(tmp_path, 'first'), opener=serve(Response(RAW[:5])))
    assert 'bytes=5-' in calls
    target = manifest()
    target['package'].update(bytes=len(new), sha256=hashlib.sha256(new).hexdigest())
    path = transaction(tmp_path, 'second')
    update.download(target, path, opener=serve(Response(new)))
    assert calls[-1] is None and path.read_bytes() == new
    assert not list(tmp_path.rglob('*.part'))


def test_bad_hash_discards_cache(tmp_path, server):
    serve, calls, _ = server
    path = transaction(tmp_path, 'first')
    with pytest.raises(ValueError, match='校验'):
        update.download(manifest(), path, opener=serve(Response(b'x'*15)))
    assert not path.exists() and not list(tmp_path.rglob('*.part'))
    update.download(manifest(), path, opener=serve(Response(RAW)))
    assert calls[-1] is None and path.read_bytes() == RAW


def test_changed_version_same_bytes_starts_fresh(tmp_path, server):
    serve, calls, _ = server
    with pytest.raises(ValueError):
        update.download(manifest(), transaction(tmp_path, 'first'), opener=serve(Response(RAW[:5])))
    target = manifest()
    target.update(version='2026.10.30.3', sequence=202610300003)
    package = target['package']
    package['url'] = package['url'].replace('2026.10.30.2', target['version'])
    path = transaction(tmp_path, 'second')
    update.download(target, path, opener=serve(Response(RAW), target=target))
    assert calls[-1] is None and path.read_bytes() == RAW
    assert not list(tmp_path.rglob('*.part'))
