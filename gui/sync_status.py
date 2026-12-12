"""Read the activated cloud receipt for display, never for scan eligibility."""
import json
import logging


def activated_sync_coverage(store, source, day, timeframe, market_date):
    """Publish-scope counts are distinct from the selected local scan scope.

    Only an activated versioned manifest can supply these counts. No market
    files are opened, no quality cache is built and no scan gate is changed.
    """
    if source != 'tickflow' or timeframe != 'daily' or day != market_date:
        return None
    saved = {r['key']: r['value'] for r in store.rows(
        "SELECT key,value FROM meta WHERE key IN "
        "('sync_version','sync_digest','sync_asof','sync_applied_at')")}
    version = saved.get('sync_version')
    from workbench.sync_packages import is_sha
    if (not is_sha(version) or saved.get('sync_digest') != version
            or saved.get('sync_asof') != day or not saved.get('sync_applied_at')):
        return None
    try:
        from workbench.snapshot import snapshot_digest
        from workbench.sync_activate import _version_manifest
        manifest = json.loads(store.read_artifact(_version_manifest(version)))
        if not isinstance(manifest, dict):
            raise ValueError('同步清单根节点不是对象')
        if (manifest.get('kind') != 'aplus-sync-source' or manifest.get('schema') != 1
                or manifest.get('sha256') != version or snapshot_digest(manifest) != version
                or manifest.get('source') != source or manifest.get('timeframe') != timeframe
                or manifest.get('asof') != day):
            raise ValueError('激活版本与同步清单不一致')
        coverage = manifest['coverage']
        counts = {key: coverage[key] for key in ('expected', 'ready', 'suspended', 'excluded_count')}
        if (any(type(n) is not int or n < 0 for n in counts.values())
                or counts['expected'] <= 0
                or counts['ready'] + counts['suspended'] + counts['excluded_count'] != counts['expected']):
            raise ValueError('同步覆盖回执计数不完整')
        return dict(asof=day, version=version, complete=manifest.get('complete') is True, **counts)
    except (OSError, ValueError, KeyError, TypeError):
        logging.getLogger('aplus.desktop_sync').warning('同步覆盖回执暂不可展示，保留本地核验状态', exc_info=True)
        return None
