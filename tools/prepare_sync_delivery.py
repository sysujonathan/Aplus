"""Stage a self-contained desktop source and an approval request; never upload."""
import argparse
import csv
from datetime import date
import json
from pathlib import Path
import shutil
import sys
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from workbench.market import completed_date
from workbench.snapshot import ReadOnlyStore, load_snapshot, snapshot_digest
from workbench.store import digest, dumps
from workbench.sync_packages import is_sha, load_latest, manifest_files, write_latest, write_package
from workbench.sync_source import write_sync_source

TARGET_FOLDER_ID = '1CpQsi8WdmouMv6T5EaK-JMG4OiZofuJo'
TARGET_PARENT_ID = '1Dl3Qjmb24H8VqBdrV9YeHSkAIuN2lSbp'


def delivery_files(source):
    """Only manifest-declared market/inventory/calendar artifacts may leave runtime."""
    manifest = json.loads((source / 'manifest.json').read_text(encoding='utf-8'))
    if manifest['sha256'] != snapshot_digest(manifest):
        raise ValueError('同步源清单校验失败')
    records = [*manifest['datasets'], *manifest['directories'], manifest['calendar']]
    files = {}
    for record in records:
        relative = record['path']
        path = source / relative
        allowed = (relative.startswith('market/') and len(Path(relative).parts) == 2
                   and relative.endswith('.csv')) or relative in (
                       'sources/tickflow/universe.csv', 'trading_calendar.json',
                       'sources/tickflow/trading_calendar.json')
        if not allowed or not path.resolve().is_relative_to(source.resolve()):
            raise ValueError('同步源包含越界或未授权文件')
        if digest(path.read_bytes()) != record['sha256']:
            raise ValueError(f'同步源文件校验失败：{relative}')
        files[relative] = dict(path=relative, bytes=path.stat().st_size, sha256=record['sha256'])
    path = source / 'manifest.json'
    # Manifest always goes last, after every declared artifact is verified remotely.
    return manifest, [files[k] for k in sorted(files)] + [
        dict(path='manifest.json', bytes=path.stat().st_size, sha256=digest(path.read_bytes()))]


def _delivery_parent(manifest, parent_source, previous):
    """Start a fresh baseline only for a verified, later-day engine transition."""
    if (parent_source is None) != (previous is None):
        raise ValueError('增量备包必须同时提供已发布 latest 与父版本完整源')
    if parent_source is None:
        return None, None
    raw = Path(previous).read_bytes()
    tip = load_latest(raw)['chain'][-1]
    parent = json.loads((Path(parent_source) / 'manifest.json').read_bytes())
    manifest_files(parent)
    if (parent['sha256'], parent['asof']) != (tip['version'], tip['asof']):
        raise ValueError('父版本完整源与已发布 latest 不一致')
    if parent['engine'] == manifest['engine']:
        return parent_source, raw
    if (not is_sha(parent['engine']) or not is_sha(manifest['engine'])
            or parent['asof'] >= manifest['asof']
            or any(parent[k] != manifest[k] for k in ('source', 'timeframe', 'frozen_sha256'))):
        raise ValueError('引擎切换要求更晚交易日、相同行情来源、周期与冻结策略')
    # A fresh desktop must never need the old engine to reconstruct this package.
    return None, None


def prepare(runtime, asof, out, *, versioned=False, parent_source=None, previous=None, recovery=False):
    runtime, out = Path(runtime).resolve(), Path(out).resolve()
    if out.is_relative_to(runtime) or runtime.is_relative_to(out):
        raise ValueError('待上传目录必须与正式 runtime 隔离')
    if out.exists():
        raise ValueError('待上传目录已存在；请使用新的目录，保留上一批审批材料')
    if date.fromisoformat(asof).isoformat() != asof:
        raise ValueError('待发布交易日格式错误')
    snapshot = load_snapshot(runtime / 'snapshots' / asof / 'snapshot.json')
    if snapshot['asof'] != asof:
        raise ValueError('快照日期与本次晚间交付日期不一致；拒绝回落到旧数据')
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix='.sync-delivery-', dir=out.parent))
    try:
        source = temporary / 'source'
        write_sync_source(ReadOnlyStore(runtime), asof, source)
        manifest, files = delivery_files(source)
        # Export may hardlink immutable market files. Detach every staged inode so
        # review, packaging or future staging edits cannot modify runtime bytes.
        for record in files:
            path = source / record['path']
            detached = path.with_suffix(path.suffix + '.detached')
            shutil.copyfile(path, detached)
            detached.replace(path)
        with (temporary / 'upload-files.csv').open('w', newline='', encoding='utf-8') as stream:
            writer = csv.DictWriter(stream, fieldnames=['order', 'target_root_id', 'path', 'bytes', 'sha256'])
            writer.writeheader()
            for order, record in enumerate(files, 1):
                writer.writerow(dict(order=order, target_root_id=TARGET_FOLDER_ID, **record))
        archive = temporary / 'sync-source.zip'
        with ZipFile(archive, 'w', ZIP_DEFLATED) as bundle:
            for record in files:
                bundle.write(source / record['path'], record['path'])
        if versioned:
            base, prior = _delivery_parent(manifest, parent_source, previous)
            package = write_package(source, temporary, base)
            fallback = write_package(source, temporary) if recovery and base is not None else None
            pointer_sha = write_latest(temporary, package, prior, fallback)
        request = dict(status='awaiting-human-upload-approval', asof=asof,
                       target_folder_id=TARGET_FOLDER_ID, expected_parent_id=TARGET_PARENT_ID,
                       source=str(out / 'source'), manifest_digest=manifest['sha256'],
                       archive_sha256=digest(archive.read_bytes()),
                       files=len(files), datasets=len(manifest['datasets']),
                       observations=len(manifest['observations']),
                       coverage=manifest['coverage'],
                       instructions='监督方先发起真实上传审批卡；批准后按 upload-files.csv 上传 source 内容到目标根目录，'
                                    '逐文件校验后最后替换 manifest.json；ZIP 仅供运输，须解包。此文件不是审批凭据。')
        if versioned:
            if parent_source is not None and base is None:
                request['baseline_reason'] = '计算引擎变更，本交易日使用独立完整基线'
            request.update(pointer_sha256=pointer_sha, package=package, fallback=fallback,
                           instructions='监督方发起真实上传审批并绑定 latest SHA；按版本包发布流程上传、'
                                        '远端核验后最后切换 latest.json。此文件不是审批凭据。')
        (temporary / 'upload-request.json').write_text(dumps(request), encoding='utf-8')
        temporary.rename(out)
        return request
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)


def main(argv=None):
    parser = argparse.ArgumentParser(description='生成桌面同步源、压缩包和逐文件审批清单（不上传）')
    parser.add_argument('--runtime', required=True)
    parser.add_argument('--asof', default=None)
    parser.add_argument('--out', required=True, help='新的待审批目录；不得位于 runtime 内')
    parser.add_argument('--versioned', action='store_true')
    parser.add_argument('--parent-source')
    parser.add_argument('--previous')
    parser.add_argument('--recovery', action='store_true')
    args = parser.parse_args(argv)
    asof = args.asof or completed_date()
    print(dumps(prepare(args.runtime, asof, args.out, versioned=args.versioned or bool(args.parent_source),
                        parent_source=args.parent_source, previous=args.previous, recovery=args.recovery)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
