"""Installed release checks and out-of-process installer updates; no local Git."""
from contextlib import contextmanager, nullcontext
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import shutil
import time
from urllib.request import Request, urlopen
from http.client import HTTPException
from itertools import chain
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError

from .installed_data import state_home, atomic_json, bound_runtime, bind_existing, file_sha256
from .version_update import github_json, acceptance, application_mutex, require_web_closed
from .release_identity import read_identity, validate_identity, version_label, version_parts

REPO='sysujonathan/Aplus'
PACKAGE_BASE='https://github.com/'+REPO+'/releases/download/'
DATABASE_SCHEMA=9


def current_release():
    return read_identity()


def network_failure_message(error, *, now=None):
    """Explain a real transport failure without weakening release admission."""
    if isinstance(error,HTTPError):
        headers=error.headers or {}
        if error.code==429 or (error.code==403 and headers.get('X-RateLimit-Remaining')=='0'):
            when=''
            try:
                reset=float(headers.get('X-RateLimit-Reset',''))
                if 0<reset-(time.time() if now is None else now)<=7200:
                    stamp=datetime.fromtimestamp(reset,timezone(timedelta(hours=8)))
                    when='预计北京时间 '+stamp.strftime('%H:%M:%S')+' 后可重试。'
            except (TypeError,ValueError,OverflowError,OSError):pass
            return 'GitHub 暂时限制了当前网络的更新查询次数。'+when+'请稍后再检查更新；反复点击不会加快恢复。'
        return None  # A 403 is not necessarily a rate limit.
    reason=error.reason if isinstance(error,URLError) else error
    if isinstance(reason,TimeoutError):
        return '连接更新服务器超时，请检查网络后重试。'
    return None


def validate_manifest(value):
    if type(value.get('protocol')) is not int or value['protocol']!=1 or value.get('channel')!='stable':
        raise ValueError('更新信息格式不受支持。')
    if value.get('preview') is not False:
        raise ValueError('预览安装包不能作为自动更新的正式发布。')
    validate_identity(value)
    if not re.fullmatch(r'\d{4}\.\d{1,2}\.\d{1,2}\.\d+',value.get('version','')):
        raise ValueError('更新版本无效。')
    if type(value.get('sequence')) is not int or value['sequence']<1:
        raise ValueError('更新发布序号无效。')
    if not re.fullmatch('[0-9a-f]{40}',value.get('commit','')):
        raise ValueError('无法确认正式版提交。')
    package=value.get('package',{})
    url=package.get('url','')
    expected=PACKAGE_BASE+'v'+value['version']+'/AplusSetup-'+value['version']+'-x64.exe'
    if url!=expected:
        raise ValueError('更新包不是官方发布地址。')
    if not re.fullmatch('[0-9a-f]{64}',package.get('sha256','')):
        raise ValueError('更新包校验信息缺失。')
    if type(package.get('bytes')) is not int or not 0<package['bytes']<=2_000_000_000:
        raise ValueError('更新包大小无效。')
    # Release tooling must still inspect the previous schema-eight release.
    # Admission to a real update stays separate and same-schema below.
    if type(value.get('database_schema')) is not int or value['database_schema'] not in (8, DATABASE_SCHEMA):
        raise ValueError('此更新需要单独的数据兼容升级，当前版本继续可用。')
    from .installed_bundle import canonical_manifest, bridge_plan, BRIDGE_COMPONENT
    bundle=canonical_manifest(value)
    if bundle is not value:validate_manifest(bundle)
    if bundle.get('component')==BRIDGE_COMPONENT or 'upgrade' in bundle:bridge_plan(bundle)
    return value


def require_same_schema(target, current):
    """Only an explicitly verified 8-to-9 bundle may cross data versions."""
    schema=current.get('database_schema')
    from .installed_bundle import canonical_manifest
    validate_manifest(target)
    if type(schema) is int and schema==8 and target['database_schema']==9 and canonical_manifest(target) is not target:
        return
    if type(schema) is not int or target['database_schema']!=schema:
        raise ValueError('此更新需要单独的数据兼容升级，当前版本继续可用。')


def load_manifest(api=github_json, opener=urlopen, *, select_payload=True):
    release=api('/releases/latest')
    if release.get('draft') is not False or release.get('prerelease') is not False:
        raise ValueError('正式发布尚未准备好。')
    assets=release.get('assets',[])
    metadata=next((a for a in assets if a.get('name')=='latest.json'),None)
    if not metadata or metadata.get('size',0)>32768:
        raise ValueError('正式发布尚未准备好。')
    url=metadata['browser_download_url']
    if not url.startswith(PACKAGE_BASE):
        raise ValueError('正式发布来源无效。')
    with opener(Request(url,headers={'User-Agent':'Aplus-installed-update'}),timeout=15) as response:
        value=validate_manifest(json.loads(response.read(32769)))
    tag='v'+value['version']
    if release.get('tag_name')!=tag or url!=PACKAGE_BASE+tag+'/latest.json':
        raise ValueError('正式发布标签与更新清单不一致。')
    if api('/commits/'+tag)['sha']!=value['commit']:
        raise ValueError('正式发布标签与提交不一致。')
    package=next((a for a in assets if a.get('browser_download_url')==value['package']['url']),None)
    if not package or package.get('size')!=value['package']['bytes']:
        raise ValueError('新版程序包尚未完整发布。')
    target=value['commit']
    main=api('/commits/main')['sha']
    if main!=target:
        comparison=api('/compare/'+target+'...'+main)
        if comparison.get('status') not in ('ahead','identical'):
            raise ValueError('更新提交不属于官方主线。')
    if not acceptance(target,api):
        raise ValueError('正式版本验收尚未完成，请稍后检查。')
    if select_payload and value.get('component')=='schema_bridge':
        from .installed_bundle import primary_target
        return validate_manifest(primary_target(value))
    return value


def check_update(current=None, *, api=github_json, opener=urlopen):
    prefix=''
    try:
        current=current or current_release()
        prefix=('当前版本：'+version_label(current)+'。\n') if current.get('version') else ''
        target=load_manifest(api,opener)
        require_same_schema(target,current)
        if target['sequence']<=current['sequence']:
            return dict(state='current',message=prefix+'当前已是最新版本。')
        return dict(state='available',target=target,message=prefix+'发现新版 '+version_label(target)+'，更新后自动重启。')
    except Exception as exc:
        reason=network_failure_message(exc)
        return dict(state='unavailable',message=prefix+(reason+'\n' if reason else '暂时无法检查更新，')+
                    '当前版本可继续使用。',detail=str(exc))


def verify_package(target,path):
    """Trust official GitHub/main acceptance, not Windows certificate possession."""
    validate_manifest(target)
    path=Path(path)
    if path.stat().st_size!=target['package']['bytes'] or file_sha256(path)!=target['package']['sha256']:
        raise ValueError('安装包大小或 SHA256 不一致，未安装。')


def verify_candidate(target,path,current):
    validate_identity(current)
    require_same_schema(target,current)
    if load_manifest()!=target:
        raise ValueError('正式发布已变化，请重新检查。')
    if target['sequence']<=current['sequence']:
        raise ValueError('更新版本没有前进，拒绝降级或重复安装。')
    verify_package(target,path)


def download(target, destination, *, opener=urlopen, progress=None):
    target=validate_manifest(target)
    destination=Path(destination)
    # GUI transactions are siblings. Serialize cache cleanup and publication
    # independently of the installer worker's mutex on installed Windows.
    folder=destination.parent
    root=folder.parent if folder.parent.name=='updates' else folder
    cache=root/'download-cache'
    package=target['package']
    key=f"{target['version']}-{package['sha256']}-{package['bytes']}"
    with update_mutex(r'Local\AplusInstalledDownload') if os.name=='nt' else nullcontext():
        cache.mkdir(exist_ok=True)
        temp=cache/(key+'.part')
        for old in cache.glob('*.part'):
            if old!=temp:old.unlink(missing_ok=True)
        return _download_package(package,temp,destination,opener,progress)


def _download_chunks(response):
    # Only transport failures are retryable. Local write errors must propagate.
    try:
        while chunk:=response.read(128*1024):
            yield chunk
    except (OSError,HTTPException):
        return


def _download_package(package,temp,destination,opener,progress):
    total=package['bytes']
    size=temp.stat().st_size if temp.exists() else 0
    if size>total:
        temp.unlink()
        size=0
    digest=hashlib.sha256()
    if size:
        with temp.open('rb') as source:
            for chunk in iter(lambda:source.read(1024*1024),b''):
                digest.update(chunk)
    if progress:progress(size,total)
    for delay in (0,1,2,4):
        if size==total:break
        if delay:time.sleep(delay)
        if shutil.disk_usage(destination.parent).free < total-size+64*1024*1024:
            raise ValueError('下载更新的磁盘空间不足，当前版本未改动。')
        headers={'User-Agent':'Aplus-installed-update'}
        if size:headers['Range']=f'bytes={size}-'
        # Always resolve a fresh signed redirect. Socket timeout bounds idle reads.
        try:
            response=opener(Request(package['url'],headers=headers),timeout=30)
        except HTTPError as exc:
            exc.close()
            if exc.code==416 and size:
                temp.unlink()
                size=0
                digest=hashlib.sha256()
            continue
        except (OSError,HTTPException):
            continue
        with response:
            status=getattr(response,'status',200)
            if status==206:
                if response.headers.get('Content-Range')!=f'bytes {size}-{total-1}/{total}':
                    temp.unlink(missing_ok=True)
                    size=0
                    digest=hashlib.sha256()
                    continue
            elif status!=200:
                continue
            # A proxy can ignore Range and then send an empty body. Keep the
            # checkpoint until a replacement stream actually delivers data.
            chunks=_download_chunks(response)
            first=next(chunks,None)
            if first is None:continue
            if status==200 and size:
                temp.unlink()
                size=0
                digest=hashlib.sha256()
                if progress:progress(0,total)
                if shutil.disk_usage(destination.parent).free < total+64*1024*1024:
                    raise ValueError('下载更新的磁盘空间不足，当前版本未改动。')
            with temp.open('ab') as output:
                for chunk in chain((first,),chunks):
                    if size+len(chunk)>total:
                        size=total+1
                        break
                    output.write(chunk)
                    digest.update(chunk)
                    size+=len(chunk)
                    if progress:progress(size,total)
        if size>total:break
    if size<total:
        raise ValueError('更新包下载多次中断，请检查网络后重试，当前版本未改动。')
    if size!=total or digest.hexdigest()!=package['sha256']:
        temp.unlink(missing_ok=True)
        raise ValueError('更新包校验未通过，当前版本未改动。')
    os.replace(temp,destination)
    return destination


def confirmed_start(folder, target, runtime):
    path=Path(folder)/'started.json'
    if not path.exists():return False
    try:value=json.loads(path.read_text(encoding='utf-8'))
    except (OSError,ValueError):return False
    if target.get('bridge_manifest') and value.get('database_schema')!=target['database_schema']:return False
    return (value.get('started') is True and value.get('version')==target['version']
            and value.get('commit')==target['commit']
            and Path(value.get('runtime','')).resolve()==Path(runtime).resolve())


def finish_recovered_start(path,release,runtime):
    path=Path(path);folder=path.parent;root=Path(os.environ['APLUS_INSTALL_ROOT']).resolve()
    pending=root/'update-pending.json'
    if not pending.exists():return
    record=json.loads(pending.read_text(encoding='utf-8'))
    request=json.loads((folder/'request.json').read_text(encoding='utf-8'))
    target=validate_manifest(request['target'])
    if (Path(record.get('folder','')).resolve()!=folder.resolve()
            or Path(request['install_root']).resolve()!=root
            or not record.get('migration') or not confirmed_start(folder,target,runtime)
            or any(release.get(k)!=target.get(k) for k in ('version','commit','database_schema'))):
        raise ValueError('恢复启动确认不一致，已保留记录。')
    atomic_json(folder/'receipt.json',dict(state='completed',version=release['version'],recovered=True))
    pending.unlink(missing_ok=True)
    from .installed_cleanup import finish_update
    finish_update(root,runtime,folder,target)


@contextmanager
def update_mutex(name='Local\\AplusInstalledUpdate'):
    kernel=ctypes.windll.kernel32;kernel.CreateMutexW.restype=ctypes.c_void_p
    handle=kernel.CreateMutexW(None,False,name)
    if not handle:raise ctypes.WinError()
    try:
        if kernel.GetLastError()==183:raise ValueError('已有更新正在进行。')
        yield
    finally:kernel.CloseHandle(ctypes.c_void_p(handle))


def worker(request_path, *, progress=None):
    request_path=Path(request_path).resolve();folder=request_path.parent
    request=json.loads(request_path.read_text(encoding='utf-8'))
    if folder.parent!=state_home()/'updates' or request_path.name!='request.json':
        raise ValueError('更新请求位置无效。')
    root=Path(request['install_root']).resolve()
    target=validate_manifest(request['target'])
    setup=folder/'setup.exe'
    def receipt(state,**extra):atomic_json(folder/'receipt.json',dict(state=state,**extra))
    def report(stage):
        # Display-only: a UI failure must never change release admission or recovery.
        if progress:
            try:progress(stage)
            except Exception:pass
    with update_mutex():
        kernel=ctypes.windll.kernel32;kernel.OpenProcess.restype=ctypes.c_void_p
        parent=kernel.OpenProcess(0x100000,False,int(request['parent_pid']))
        if not parent:raise ValueError('无法确认旧程序进程，未更新。')
        try:
            report('waiting')
            atomic_json(folder/'ready.json',{'ready':True})
            if kernel.WaitForSingleObject(ctypes.c_void_p(parent),60000)!=0:
                raise ValueError('旧程序未退出，当前版本保持不变。')
        finally:kernel.CloseHandle(ctypes.c_void_p(parent))
        previous=(root/'current.txt').read_text().strip()
        version_parts(previous)  # Reject traversal before building any executable path.
        previous_exe=root/'app'/previous/'AplusApp.exe'
        process=None;migration=None;handoff=request.get('bundle_handoff') is True;fallback_verified=not handoff
        try:
            if (folder/'cancelled.json').exists():raise ValueError('本次更新已取消。')
            report('verifying')
            current=read_identity(root/'app'/previous/'_internal')
            from .installed_bundle import installed_identity, canonical_manifest, verify_payload
            from .installed_data import inspect_data
            if current.get('component')=='schema_bridge':
                current=installed_identity(root,previous,inspect_data(request['runtime'])['schema'])
            if handoff:
                installed=previous
                fallback=(root/'previous.txt').read_text().strip();version_parts(fallback)
                old=read_identity(root/'app'/fallback/'_internal')
                if (old.get('version')!=fallback or old.get('database_schema')!=8
                        or old['sequence']>=target['sequence'] or old.get('component')=='schema_bridge'):
                    raise ValueError('旧版恢复入口未能确认，原数据未修改。')
                previous=fallback;previous_exe=root/'app'/previous/'AplusApp.exe'
                fallback_verified=True
                bundle=canonical_manifest(target)
                if (bundle is target or current.get('component')!='schema_bridge'
                        or any(current.get(k)!=target.get(k) for k in ('version','sequence','commit','preview'))
                        or load_manifest()!=target):
                    raise ValueError('兼容升级接力身份不一致，原数据未修改。')
                verify_payload(root/'app'/installed,target)
            else:
                verify_candidate(target,setup,current)
            with application_mutex():
                require_web_closed()
                runtime=bound_runtime()
                if str(runtime)!=request['runtime']:raise ValueError('数据绑定已变化，未更新。')
                report('protecting')
                bind_existing(runtime,install_root=root)
                if current['database_schema']==8 and inspect_data(runtime)['schema']!=8:
                    raise ValueError('程序与数据版本不一致，已保留原件。')
            receipt('installing',previous=previous,target=target['version'])
            pending=dict(previous=previous,folder=str(folder),phase='installing',
                         previous_sha256=file_sha256(previous_exe))
            atomic_json(root/'update-pending.json',pending)
            if not handoff:
                report('installing')
                code=subprocess.run([str(setup),'/CURRENTUSER','/SILENT','/SUPPRESSMSGBOXES','/NORESTART',
                                     '/DIR='+str(root)],timeout=900).returncode
                if code!=0:raise ValueError('新版安装未完成，正在恢复旧版本。')
            if (root/'current.txt').read_text().strip()!=target['version']:
                raise ValueError('安装版本与请求不一致。')
            if canonical_manifest(target) is not target:
                verify_payload(root/'app'/target['version'],target)
            if current['database_schema']==8 and target['database_schema']==9:
                require_same_schema(target,current)
                from . import installed_migration
                with application_mutex():
                    require_web_closed()
                    report('protecting')
                    migration=installed_migration.prepare(runtime,folder)
                    pending.update(phase='migrating',migration=migration)
                    atomic_json(root/'update-pending.json',pending)
                    receipt('migrating',message='副本已验证，正在安全接续数据。')
                    report('connecting')
                    installed_migration.commit(migration,runtime,folder)
            pending.update(phase='installed')
            atomic_json(root/'update-pending.json',pending)
            env=dict(os.environ,APLUS_INSTALL_ROOT=str(root),APLUS_INSTALLED_ACK=str(folder/'started.json'))
            pending.update(phase='launching')
            atomic_json(root/'update-pending.json',pending)
            report('starting')
            process=subprocess.Popen([str(root/'app'/target['version']/'AplusApp.exe')],env=env,cwd=root)
            pending.update(phase='startup_wait',pid=process.pid)
            atomic_json(root/'update-pending.json',pending)
            deadline=time.monotonic()+60
            while time.monotonic()<deadline and process.poll() is None:
                if confirmed_start(folder,target,request['runtime']):
                    receipt('completed',version=target['version'])
                    report('started')
                    (root/'update-pending.json').unlink(missing_ok=True)
                    from .installed_cleanup import finish_update
                    finish_update(root,request['runtime'],folder,target)
                    return
                time.sleep(.2)
            if process.poll() is None:
                receipt('startup_unconfirmed',message='新版仍在启动确认，请保留当前状态。');return
            raise ValueError('新版未能启动，正在恢复旧版本。')
        except Exception as exc:
            if process is not None and process.poll() is None:
                receipt('startup_unconfirmed',message=str(exc),pid=process.pid)
                return  # Never switch code underneath a potentially live new app.
            if not fallback_verified:
                receipt('blocked',message=str(exc));return
            report('recovering')
            if migration is not None:
                from .installed_migration import restore_if_unchanged
                with application_mutex():
                    require_web_closed()
                    if not restore_if_unchanged(migration,request['runtime'],folder):
                        receipt('startup_unconfirmed',message='新版数据已有写入，保留新版以便继续启动，不回退数据。')
                        return
            temp=root/'current.txt.new';temp.write_text(previous,encoding='ascii');os.replace(temp,root/'current.txt')
            explanation=network_failure_message(exc)
            receipt('rolled_back',message=explanation or str(exc),previous=previous,target=target['version'])
            (root/'update-pending.json').unlink(missing_ok=True)
            subprocess.Popen([str(previous_exe)],cwd=root,
                env=dict(os.environ,APLUS_INSTALL_ROOT=str(root)))
            if explanation:
                ctypes.windll.user32.MessageBoxW(0,
                    '更新到 '+target['version']+' 尚未完成。\n'+explanation+
                    '\n已恢复 '+previous+'，原数据保留，请继续使用当前版本。',
                    '本次更新未完成',0x40)
