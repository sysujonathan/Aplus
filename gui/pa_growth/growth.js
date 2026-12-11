/* Production PA workspace. All user records are read and written through Store. */
(() => {
  'use strict';
  const $ = (selector, parent = document) => parent.querySelector(selector);
  const $$ = (selector, parent = document) => Array.from(parent.querySelectorAll(selector));
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const icons = {
    trial:'<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    library:'<path d="M4 4c2-1 5-1 8 1 3-2 6-2 8-1v15c-2-1-5-1-8 1-3-2-6-2-8-1zM12 5v15"/>',
    universe:'<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="11" ry="4.5" transform="rotate(-28 12 12)"/><circle cx="12" cy="12" r="2"/>',
    growth:'<path d="M3 19V5m0 14h18M6 15l5-5 4 3 5-8m-4 0h4v4"/>',
    search:'<circle cx="11" cy="11" r="7"/><path d="m16.5 16.5 4 4"/>',
    plus:'<path d="M12 5v14M5 12h14"/>',minus:'<path d="M5 12h14"/>',
    close:'<path d="m6 6 12 12M6 18 18 6"/>',back:'<path d="m15 18-6-6 6-6"/>',
    upload:'<path d="M12 16V3m-5 5 5-5 5 5M4 16v4h16v-4"/>',
    paste:'<rect x="5" y="5" width="15" height="17" rx="2"/><path d="M9 5V2h7v3M9 11h7M9 15h7"/>',
    image:'<rect x="3" y="3" width="18" height="18" rx="2"/><path d="m3 17 5-5 4 4 4-6 5 7"/><circle cx="8" cy="8" r="1"/>',
    zoom:'<circle cx="10" cy="10" r="7"/><path d="M10 7v6M7 10h6m8 11-6-6"/>',
    arrow:'<path d="M5 12h14m-6-6 6 6-6 6"/>',filter:'<path d="M3 5h18M6 12h12M9 19h6"/>',
    note:'<path d="M4 4h16v13H9l-5 4z"/>',edit:'<path d="m4 20 4-.7L19 8a2 2 0 0 0-3-3L5 16z"/>',
    layers:'<path d="m12 3 9 5-9 5-9-5zM3 12l9 5 9-5M3 16l9 5 9-5"/>',
    check:'<path d="m5 12 4 4L19 6"/>',pin:'<path d="M12 21V10M5 9l3-3V3h8v3l3 3z"/>',
    lock:'<rect x="4" y="10" width="16" height="12" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>'
  };
  const icon = name => `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${icons[name] || icons.image}</svg>`;
  const navItems = [['library','案例研究'],['trial','PA 交易试炼'],['universe','知识宇宙'],['growth','个人成长']];
  const S = {
    terms:[], graph:{nodes:[],edges:[]}, scope:'public', composing:false, ready:false, page:'library', boot:{}, cases:[], topics:[], stats:{}, trials:[], records:[],
    query:'', filters:{symbol:'',timeframe:'',market:'',data_kind:''}, filterOpen:false,
    searchSeq:0, searchTimer:null, searchError:'', searchBusy:false, hasMore:false, case:null, imageIndex:0,
    actionContext:null, commentRequests:{}, studyPane:'memory', returnPage:'library', returnScroll:0, overlay:null, pending:[],
    captureCaseId:null, captureMetadata:{}, captureGroup:false, captureError:'', duplicateAllowed:false,
    saving:0, staging:0, draftText:{}, original:null, topicId:null, topicParent:null, topicCases:[], topicSeq:0, topicLoading:false,
    trialCase:null, trialDepth:'quick', judgment:'', trialThought:'', marks:[], marking:false,
    trialRecord:null, trialReview:{}, context:null, dirtyMetadata:false, bootFailed:false,
    caseSeq:0, imageError:null, atlasCases:[], atlasView:{x:0,y:0,zoom:1}, atlasDrag:null, trialStep:0, trialReveal:0, setupCase:null, setupDraft:null, setupThenStart:false,
  };
  const cloudTasks=new Map();
  const thumbCache=new Map(), thumbErrors=new Set();
  let thumbBytes=0, thumbWorker=false, thumbPaused=false, thumbGeneration=0;
  const originalCache = new Map();
  const ORIGINAL_CACHE_BYTES = 64 * 1024 * 1024;
  let originalCacheBytes = 0, imageWanted = null, imageWorker = false;
  let bridgeResolve;
  let security=null, securitySeq=0, securityReload=false, securityPolling=false;
  const bridgeReady = new Promise(resolve => { bridgeResolve = resolve; });
  function resolveBridge() { if (window.pywebview?.api) bridgeResolve(); }
  window.addEventListener('pywebviewready', resolveBridge);
  resolveBridge();
  async function api(method, ...args) {
    await bridgeReady;
    const seq=securitySeq;
    const fn = window.pywebview.api[method];
    if (typeof fn !== 'function') throw new Error('当前窗口未能连接此操作，请重新打开成长空间。');
    const response = typeof window.pywebview.api.call_scoped==='function' && method!=='security_state'
      ? await window.pywebview.api.call_scoped(method,args,security) : await fn(...args);
    if(seq!==securitySeq) {const error=new Error('账号或访问权限已改变，请重新操作');error.kind='security';throw error;}
    if(response?.security!==undefined) {
      const changed=security!==null&&security!==response.security;
      if(changed||response.error_kind==='security') {
        invalidateSecurity(response.security);
        if(!['bootstrap','connect_google','disconnect_google','refresh_shared'].includes(method)||response.ok===false) {
          reloadSecurity();const error=new Error(response.error||'账号或公共访问权限已改变，已关闭原内容');error.kind='security';throw error;
        }
      } else security=response.security;
    }
    if (!response || response.ok === false) {const error=new Error(response?.error || '操作未完成，请重试。');error.kind=response?.error_kind;throw error;}
    return response;
  }
  function invalidateSecurity(value) {
    security=value;securitySeq++;cloudTasks.clear();
    // Preserve pending local screenshots, but never carry another account's
    // research text, original images, async replies or rendered content forward.
    if(S.overlay==='capture')captureMetadata();
    cancelSearch();S.caseSeq++;S.topicSeq++;clearThumbnails();
    originalCache.clear();originalCacheBytes=0;imageWanted=null;
    Object.assign(S,{case:null,trialCase:null,trialRecord:null,original:null,cases:[],topicCases:[],topicId:null,
      topicParent:null,topicLoading:false,trials:[],records:[],draftText:{},commentRequests:{},actionContext:null,publishedCaseId:null,stats:{},boot:{},graph:{nodes:[],edges:[]},
      query:'',filters:{},trialThought:'',trialReview:{},marks:[],judgment:'',setupCase:null,setupDraft:null,
      dirtyMetadata:false,page:'library',composing:false});
    closeOverlay(true);render();
  }
  function reloadSecurity() {
    if(securityReload)return;securityReload=true;
    setTimeout(async()=>{try{await boot();}finally{securityReload=false;}},0);
  }
  async function pollSecurity() {
    if(securityPolling||!S.ready)return;securityPolling=true;
    try{await api('security_state');}catch(error){if(error.kind!=='security')return;}
    finally{securityPolling=false;}
  }
  function toast(message, error = false) {
    const node = document.createElement('div');
    node.className = `toast${error ? ' error' : ''}`;
    node.textContent = message;
    $('#toast-zone').append(node);
    setTimeout(() => node.remove(), error ? 7500 : 4300);
  }
  function date(value) {
    if (!value) return '';
    const d = new Date(value);
    return Number.isNaN(d.getTime()) ? String(value) : d.toLocaleString('zh-CN', {year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false});
  }
  const caseTitle = c => c?.title || c?.memory || c?.symbol || '未命名案例';
  const sourceLabel = c => c?.data_kind === 'test' ? '测试样本' : '个人导入';
  const summary = c => [c.symbol,c.timeframe,c.market].filter(Boolean).join(' · ') || sourceLabel(c);
  const notesOf = c => Array.isArray(c?.notes) ? c.notes : [];
  function imageOf(c, index = 0) {
    return c?.images?.[index] || (c?.thumbnail ? {data_url:c.thumbnail} : null);
  }
  function imageUrl(image) {
    const value = image?.data_url || image?.thumbnail_data_url || image?.thumbnail || originalCache.get(image?.id)?.data_url || '';
    return /^data:image\/(png|jpeg|webp|gif|bmp);base64,[A-Za-z0-9+/=\s]+$/i.test(value) ? value : '';
  }
  function thumbOf(c) {
    return thumbCache.get(c?.id)||imageUrl({data_url:c?.thumbnail_data_url || c?.thumbnail || c?.image_data_url}) || (c?.status==='shared'?'':imageUrl(imageOf(c)));
  }
  function clearThumbnails() {thumbGeneration++;thumbCache.clear();thumbErrors.clear();thumbBytes=0;thumbPaused=false;}
  async function requestThumbnails() {
    if(thumbWorker||!S.ready)return;
    thumbWorker=true;const generation=thumbGeneration;
    try {
      while(generation===thumbGeneration) {
        const nodes=$$('[data-thumb-case]');
        for(const node of nodes){const url=thumbCache.get(node.dataset.thumbCase);if(url&&!node.querySelector('img'))node.innerHTML=`<img src="${url}" alt="案例缩略图" loading="lazy">`;}
        const target=nodes.find(n=>!thumbCache.has(n.dataset.thumbCase)&&!thumbErrors.has(n.dataset.thumbCase));
        if(!target)break;
        const id=target.dataset.thumbCase,c=[...S.cases,...S.topicCases].find(c=>c.id===id);
        if(!c?.images?.[0]){thumbErrors.add(id);continue;}
        try {
          const result=await api('get_image',id,c.images[0].id,true,thumbPaused),url=imageUrl(result.image);
          if(generation!==thumbGeneration)break;
          if(!url)throw Error('缩略图无法读取');
          while(thumbCache.size&&thumbBytes+url.length>32*1024*1024){const key=thumbCache.keys().next().value;thumbBytes-=thumbCache.get(key).length;thumbCache.delete(key);}
          thumbCache.set(id,url);thumbBytes+=url.length;
          $$('[data-thumb-case]').filter(n=>n.dataset.thumbCase===id).forEach(n=>{n.innerHTML=`<img src="${url}" alt="案例缩略图" loading="lazy">`;});
        }catch(e){if(generation!==thumbGeneration)break;thumbErrors.add(id);target.textContent='缩略图未缓存或暂不可用';target.title=e.message;if(e.kind==='offline')thumbPaused=true;}
      }
    } finally {thumbWorker=false;if(generation!==thumbGeneration)setTimeout(requestThumbnails,0);}
  }
  function topicName(id) { return S.terms.find(t => t.id===id)?.name || S.topics.find(topic => topic.id === id)?.name || id; }
  function imageTarget() {
    const c = S.original?.case || (S.page === 'study' ? S.case : S.page === 'trial' ? S.trialCase : null);
    const index = S.original ? S.original.index : S.imageIndex;
    const image = imageOf(c,index);
    return c?.id && image?.id ? {case:c,image,key:`${c.id}/${image.id}`} : null;
  }
  function imageMessage(image) {
    return S.imageError?.id === image?.id ? S.imageError.text : '正在读取原图…';
  }
  function rememberOriginal(image) {
    // These are ASCII data URLs, bounded by encoded payload bytes and count.
    // Case metadata never retains a second copy or every original in a gallery.
    const previous = originalCache.get(image.id);
    if (previous) { originalCacheBytes -= previous.data_url.length; originalCache.delete(image.id); }
    while (originalCache.size && (originalCache.size >= 2 || originalCacheBytes + image.data_url.length > ORIGINAL_CACHE_BYTES)) {
      const oldest = originalCache.keys().next().value;
      originalCacheBytes -= originalCache.get(oldest).data_url.length; originalCache.delete(oldest);
    }
    if (image.data_url.length > ORIGINAL_CACHE_BYTES) throw new Error('原图过大，无法在当前窗口预览。');
    originalCache.set(image.id,image); originalCacheBytes += image.data_url.length;
  }
  function paintVisibleImage(key) {
    const target = imageTarget();
    if (!target || target.key !== key) return;
    const src = imageUrl(target.image);
    if (S.original) { renderOriginal(); return; }
    if (S.page === 'study') {
      const panel = $('.study-image');
      if (panel) panel.innerHTML = src ? `<img src="${esc(src)}" alt="${esc(target.image.name || caseTitle(target.case))}">` : `<span class="muted">${esc(imageMessage(target.image))}</span>`;
    } else if (S.page === 'trial') {
      const panel = $('#trial-image-wrap');
      if (panel) panel.innerHTML = `${src ? trialMarkup(target.image) : `<span class="muted">${esc(imageMessage(target.image))}</span>`}<div class="mark-layer" id="trial-mark-layer"></div>`;
      const save = $('[data-action="save-judgment"]');
      if (save) save.disabled = !S.judgment || !src;
      paintMask(); renderMarks();
    }
  }
  function requestVisibleImage() {
    const target = imageTarget();
    if (!target || imageUrl(target.image) || S.imageError?.id === target.image.id) return;
    imageWanted = target;
    if (imageWorker) return;
    imageWorker = true;
    (async () => {
      try {
        while (imageWanted) {
          const wanted = imageWanted; imageWanted = null;
          if (imageTarget()?.key !== wanted.key || imageUrl(wanted.image)) continue;
          try {
            const result = await api('get_image',wanted.case.id,wanted.image.id,false);
            if (imageTarget()?.key !== wanted.key) continue;
            if (result.image?.id !== wanted.image.id || !imageUrl(result.image)) throw new Error('未能读取原图，请重试。');
            rememberOriginal(result.image); S.imageError = null;
          } catch (error) {
            if (imageTarget()?.key !== wanted.key) continue;
            S.imageError = {id:wanted.image.id,text:error.message};
          }
          paintVisibleImage(wanted.key);
        }
      } finally { imageWorker = false; }
    })();
  }
  const clockMs=()=>globalThis.performance?.now?.()??Date.now();
  const cloudPending=()=>[...cloudTasks.values()].some(t=>t.state==='pending');
  const cloudFor=id=>cloudTasks.get(id)?.state==='pending';
  function cloudMetric(operation,stage,start) {
    const rows=S.cloudTimings||(S.cloudTimings=[]);rows.push({operation,stage,ms:Math.round((clockMs()-start)*1000)/1000});
    if(rows.length>100)rows.shift();
  }
  window.aplusGrowthTimings=()=>[...(S.cloudTimings||[])];
  function renderCloudActivity() {
    const host=$('#cloud-activity');if(!host)return;
    const values=[...cloudTasks.values()],active=values.filter(t=>t.state==='pending'),recent=values.filter(t=>t.state!=='pending').slice(-2);
    host.innerHTML=[...active,...recent].map(t=>`<div class="cloud-task"><span>${esc(t.title.slice(0,32))} · ${esc(t.message)}</span>${t.publicId?`<button class="link-button" data-action="cloud-view" data-id="${esc(t.publicId)}">查看公共案例</button>`:''}</div>`).join('');
    $$('[data-action="connect-google"],[data-action="disconnect-google"]').forEach(b=>{if(cloudPending())b.disabled=true;else if(!S.saving)b.disabled=false;});
  }
  function repaintCloudCase(c) {
    if(S.page==='library') {
      $$('.case-card').filter(n=>n.dataset.id===c.id).forEach(n=>{
        const row=S.cases.find(v=>v.id===c.id);if(row)n.outerHTML=card(row);else n.remove();
      });
      if(!S.boot.recent_case)$$('.resume').forEach(n=>n.remove());
      const count=$('.results-head > span');if(count)count.textContent=`${S.hasMore?'已显示 ':''}${S.cases.length} 个案例`;
      requestThumbnails();
    } else if(!S.overlay&&!S.composing&&(S.case?.id===c.id||['universe','growth'].includes(S.page)))render();
    if(S.original?.case.id===c.id&&S.overlay==='original') {
      if(S.original.fromTrial&&!S.trialCase)closeOriginal();else renderOriginal();
    }
  }
  async function runCloud(c,operation,call) {
    if(cloudFor(c.id)){toast('该案例正在同步，请勿重复提交。');return;}
    const generation=securitySeq,start=clockMs();
    const task={state:'pending',title:caseTitle(c),message:operation==='publish'?'正在上传':'正在同步下架状态'};
    cloudTasks.set(c.id,task);renderCloudActivity();repaintCloudCase(c);
    const current=()=>generation===securitySeq&&cloudTasks.get(c.id)===task;
    try {
      const result=await call();if(!current())return;
      cloudMetric(operation,'cloud_wait',start);const uiStart=clockMs();
      if(operation==='publish'&&!result.published)throw Error('未收到云端提交确认');
      const changed=result.case;
      if(changed)applyCaseUpdate(changed);
      if(result.graph)S.graph=result.graph;
      if(result.public_count!==undefined){S.boot.public_count=result.public_count;S.stats.public_cases=result.public_count;S.stats.contributions=result.contributions;}
      task.state='done';task.message=operation==='publish'?'已发布':changed?.hidden?'已下架，可在筛选中恢复':'已恢复';
      if(operation==='publish'){task.publicId=result.case_id;task.needsRefresh=!S.boot.shared_status?.cached;}
      repaintCloudCase(c);if(changed&&changed.id!==c.id)repaintCloudCase(changed);
      renderCloudActivity();cloudMetric(operation,'ui_update',uiStart);
      for(const [id,old]of [...cloudTasks])if(old.state!=='pending'&&[...cloudTasks.values()].filter(t=>t.state!=='pending').length>3)cloudTasks.delete(id);
    } catch(error) {
      if(!current())return;
      task.state='failed';task.message='失败：'+error.message;renderCloudActivity();repaintCloudCase(c);
      // A conflict may have committed both heads. Read only this cached case;
      // never reload the user's page or overwrite another editor/viewer.
      if(operation==='visibility'&&error.kind!=='security')try{const data=await api('get_case',c.id);if(current()){applyCaseUpdate(data.case);repaintCloudCase(data.case);}}catch(_){}
    }
  }
  function canLeaveDraft() {
    return S.saving === 0 && S.staging === 0 && S.pending.length === 0 && !S.dirtyMetadata &&
      !Object.values(S.draftText).some(value => String(value || '').trim()) &&
      !S.trialThought.trim() && !Object.values(S.trialReview).some(value => String(value || '').trim()) &&
      !(S.judgment && !S.trialRecord) && !(S.marks.length && !S.trialRecord);
  }
  window.aplusGrowthCanClose = canLeaveDraft;
  window.aplusGrowthBusy = () => S.saving > 0 || S.staging > 0 || cloudPending();
  window.addEventListener('beforeunload', event => {
    if (!canLeaveDraft()||cloudPending()) { event.preventDefault(); event.returnValue = ''; }
  });
  async function boot() {
    try {
      const data = await api('bootstrap');
      S.terms = data.terms || S.terms; S.graph = data.graph || S.graph; S.boot = data; S.atlasCases = data.atlas_cases || [];
      S.cases = S.scope==='public' ? (data.public_cases || []) : (data.cases || []);
      S.hasMore = S.scope==='public' ? data.public_count>100 : data.has_more === true;
      S.topics = data.topics || [];
      S.stats = data.stats || {};
      S.trials = data.trials || [];
      S.records = data.records || [];
      S.context = data.context || null;
      if (S.context?.code || S.context?.symbol) S.page = 'library';
      S.ready = true;
      S.bootFailed = false;
      render();
      if (data.context?.case_id) await openCase(data.context.case_id,false);
    } catch (error) {
      S.bootFailed = true;
      $('#main').innerHTML = `<div class="failure-screen"><h1>成长空间暂时无法打开</h1><p>${esc(error.message)}</p><button class="btn" data-action="retry-boot">重新打开</button></div>`;
    }
  }
  async function refreshData() {
    const data = await api('bootstrap');
    S.terms = data.terms || S.terms; S.graph = data.graph || S.graph; S.boot = data; S.atlasCases = data.atlas_cases || [];
    S.stats = data.stats || {};
    S.topics = data.topics || S.topics;
    S.trials = data.trials || [];
    S.records = data.records || [];
    if (S.page === 'library' && !S.query && !Object.values(S.filters).some(Boolean)) { S.cases = S.scope==='public' ? (data.public_cases || []) : (data.cases || []); S.hasMore = S.scope==='public' ? data.public_count>100 : data.has_more === true; }
    return data;
  }
  function navigation() {
    const account=$('#shared-account');if(account){const a=S.boot.shared_status;account.innerHTML=a?.connected?`<span class="micro">${esc(a.user.name)}</span><button class="quiet-button" data-action="connect-google">${a.reconnect_required?'重新授权':'切换账号'}</button><button class="quiet-button" data-action="refresh-shared">刷新公共案例</button><button class="quiet-button" data-action="disconnect-google">断开连接</button>`:'<button class="quiet-button" data-action="connect-google">连接 Google 账号</button>'; }
    renderCloudActivity();
    $('#navigation').innerHTML = navItems.map(([id,label]) => `<button class="${S.page === id || (S.page === 'study' && id === 'library') ? 'active' : ''}" data-action="navigate" data-page="${id}" title="${label}">${icon(id)}<span>${label}</span></button>`).join('');
  }
  function contextBanner() {
    if (!S.context?.code && !S.context?.symbol) return '';
    const period={daily:'日线',weekly:'周线',monthly:'月线','5m':'5分钟',m5:'5分钟','1h':'1小时','4h':'4小时'}[S.context.timeframe]||S.context.timeframe;
    const label = [S.context.name || S.context.code || S.context.symbol,period].filter(Boolean).join(' · ');
    return `<div class="context-banner"><span>${icon('layers')} 当前行情 · ${esc(label)}</span><button class="btn small" data-action="return-chart">返回行情</button></div>`;
  }
  function searchBox(value, id = 'search-input') {
    return `<div class="search-box">${icon('search')}<input id="${id}" type="search" value="${esc(value)}" autocomplete="off" placeholder="品种、关键词或一句记忆" aria-label="搜索案例"><span class="key">Ctrl K</span><button class="btn small" data-action="search-now">搜索</button></div>`;
  }
  function sharedBanner() {
    const a=S.boot.shared_status;
    return `${a?.directory_shared===false?'<div class="alert-line">目录尚未配置团队共享，请由负责人在 Google Drive 中添加成员。</div>':''}${a?.cache_error?`<div class="alert-line">${esc(a.cache_error)}</div>`:''}${S.boot.personal_error?`<div class="alert-line">${esc(S.boot.personal_error)}</div>`:''}<div class="shared-banner"><div class="button-group"><button class="btn small ${S.scope==='public'?'primary':''}" data-action="set-scope" data-scope="public">公共案例</button><button class="btn small ${S.scope==='private'?'primary':''}" data-action="set-scope" data-scope="private">私密草稿</button></div><span class="micro">${S.scope==='private'?'仅本机可见':a?.cached?`缓存于 ${esc(date(a.refreshed))}`:'连接后查看共享知识空间'}</span><button class="btn small" data-action="${a?.connected?'refresh-shared':'connect-google'}">${a?.connected?'刷新':'连接 Google 账号'}</button><button class="btn small" data-action="enter-pa-reference">打开团队引用…</button></div>`;
  }
  function termColors(c) {
    return `<span class="term-colors">${[...new Set((c.term_ids||c.topic_ids||[]).map(id=>S.terms.find(t=>t.id===id)?.color).filter(Boolean))].map(color=>`<i style="background:${color}"></i>`).join('')}</span>`;
  }
  function closeCaseMenus(){ $$('.case-menu').forEach(n=>{n.hidden=true;});$$('.case-menu-trigger').forEach(n=>n.setAttribute('aria-expanded','false')); }
  function caseAction(c,command,label,enabled=true,reason='') {
    return `<button class="btn ghost small" data-action="case-command" data-command="${command}" data-id="${esc(c.id)}" ${enabled?'':`disabled title="${esc(reason)}"`}>${label}</button>`;
  }
  function caseActions(c,locked=false) {
    const a=S.boot.shared_status||{},shared=c.status==='shared';
    locked=locked||cloudFor(c.id);
    const edit=!locked&&(!shared||a.writable),reason=cloudFor(c.id)?'该案例正在云端同步':locked?'完成当前判断后可管理案例':'需要公共库写入权限';
    const items=caseAction(c,'edit','编辑资料',edit,reason)+(shared
      ? (a.admin?caseAction(c,'visibility',c.hidden?'恢复案例':'下架公共案例',!locked&&a.writable,reason):'<span class="micro">下架与恢复仅管理员可用</span>')
      : caseAction(c,'publish','发布到公共案例',!locked&&a.connected&&a.writable,locked?reason:'请先连接有写入权限的 Google 账号')+caseAction(c,'delete','从本机案例库移除',!locked,reason));
    const shape = !locked && S.case?.id===c.id && c.data_kind!=='test' ? '<button class="btn" data-action="shape-similar">寻找相似股票</button>' : '';
    const reference=shared && !c.hidden ? caseAction(c,'reference','生成只读引用',!locked,reason) : '';
    return `${shape}<div class="case-menu-host"><button class="btn small case-menu-trigger" data-action="case-menu" aria-label="案例管理" aria-expanded="false">···</button><div class="case-menu" hidden>${items}${reference}</div></div>`;
  }
  function applyCaseUpdate(c) {
    if(S.actionContext?.case.id===c.id)S.actionContext.updated=c;
    if(S.case?.id===c.id)S.case=c;
    if(S.original?.case.id===c.id)S.original.case=c;
    if(S.trialCase?.id===c.id){if(c.hidden){S.trialCase=null;S.trialRecord=null;}else S.trialCase=c;}
    S.cases=S.cases.map(v=>v.id===c.id?c:v).filter(v=>S.scope!=='public'||(S.filters.hidden==='yes'?v.hidden:!v.hidden));
    S.topicCases=S.topicCases.map(v=>v.id===c.id?c:v).filter(v=>!v.hidden);
    if(S.boot.recent_case?.id===c.id)S.boot.recent_case=c.hidden?null:c;
  }
  function forgetCase(id) {
    if(S.actionContext?.case.id===id)S.actionContext.deleted=true;
    S.cases=S.cases.filter(c=>c.id!==id);S.topicCases=S.topicCases.filter(c=>c.id!==id);S.atlasCases=S.atlasCases.filter(c=>c.id!==id);
    if(S.boot.recent_case?.id===id){S.boot.recent_case=null;S.boot.recent_case_id=null;}
    if(S.case?.id===id)S.case=null;
    if(S.trialCase?.id===id){S.trialCase=null;S.trialRecord=null;S.judgment='';S.trialThought='';S.trialReview={};S.marks=[];}
    if(S.original?.case.id===id)S.original=null;
    for(const key of Object.keys(S.draftText))if(key.endsWith(':'+id))delete S.draftText[key];
    delete S.commentRequests[id];clearThumbnails();originalCache.clear();originalCacheBytes=0;
    if(S.page==='study')S.page='library';
  }
  async function caseCommand(command,id) {
    if(S.saving)return;
    if(cloudFor(id)){toast('该案例正在云端同步，可先研究其他案例。');return;}
    if(S.overlay&&S.overlay!=='original'){toast('先完成当前操作，再管理案例。');return;}
    if(S.original?.fromTrial&&!S.trialRecord){toast('完成当前判断后可管理案例。');return;}
    if(command==='reference')return viewTeamReference('make',id);
    const seq=++S.caseSeq;
    let c;S.saving++;
    try{c=(await api('get_case',id)).case;}finally{S.saving--;}
    if(seq!==S.caseSeq)return;
    const a=S.boot.shared_status||{};
    if(c.status==='shared'&&command==='visibility'&&!a.admin){toast('只有管理员可下架或恢复公共案例。',true);return;}
    if(c.status==='shared'&&['edit','visibility'].includes(command)&&!a.writable){toast('需要公共库写入权限。',true);return;}
    S.actionContext={case:c,previousCase:S.case,viewer:S.original?{...S.original}:null};S.case=c;
    if(command==='edit'){editCase();return;}
    if(command==='publish'&&c.status!=='shared'){publishPreview();return;}
    if(command==='visibility'&&c.status==='shared')return changeVisibility();
    try {
      if(command==='delete'&&c.status!=='shared')await deleteLocalCase();
      else throw Error('此案例不支持该操作');
    } finally {closeOverlay(true);render();}
  }
  async function deleteLocalCase() {
    const c=S.case;
    if(!window.confirm(`从本机案例库移除“${caseTitle(c)}”？\n该案例及其本机研究记录将移除，原图文件与恢复资料保留在本机。已发布的公共版本与账号历史不受影响。`))return;
    S.saving++;let committed=false;
    try {
      const result=await api('delete_case',c.id);if(!result.deleted)throw Error('未收到删除确认');committed=true;
      forgetCase(c.id);await refreshData();if(S.page==='library')await search(false);toast('案例已从本机案例库移除，原图和恢复资料仍保留');
    } catch(e){toast(committed?'案例已从本机案例库移除，列表尚未刷新：'+e.message:e.message,true);}finally{S.saving--;}
  }
  function card(c) {
    const src = thumbOf(c);
    const reasons = c.match_reasons || c.hit_reasons || c.matches || [];
    const hit = Array.isArray(reasons) ? reasons.map(v => typeof v === 'string' ? v : v.label || v.field || '').join(' · ') : String(reasons);
    return `<article role="group" class="case-card" data-action="quick-open" data-id="${esc(c.id)}" aria-label="查看 ${esc(caseTitle(c))}"><button class="case-card-main" data-action="quick-open" data-id="${esc(c.id)}"><div class="case-photo" ${c.status==='shared'?`data-thumb-case="${esc(c.id)}"`:''}>${src ? `<img src="${esc(src)}" alt="${esc(caseTitle(c))}" loading="lazy">` : `<span class="micro">${c.thumbnail_pending?'正在读取缩略图…':'图片暂不可用'}</span>`}${c.data_kind === 'test' ? '<span class="test-tag">测试样本</span>' : ''}</div><div class="case-info"><small class="between"><span>${esc(summary(c))}</span><span class="privacy">${c.status==='shared'?esc(c.contributor.name):'私密'}</span></small><b>${esc(caseTitle(c))}</b>${termColors(c)}${hit ? `<span class="hit">命中：${esc(hit)}</span>` : `<small>${esc((c.keywords || []).join ? (c.keywords || []).join(' / ') : c.keywords || '')}${c.image_count > 1 ? ` · ${c.image_count} 张图` : ''}</small>`}</div></button>${caseActions(c)}</article>`;
  }
  function grid(cases, emptyText = '还没有案例') {
    return cases.length ? `<div class="case-grid">${cases.map(card).join('')}</div>` : `<div class="empty"><strong>${esc(emptyText)}</strong><p>粘贴或导入一张截图。</p><button class="btn primary" data-action="paste">${icon('paste')} 粘贴截图</button><button class="btn" style="margin-left:8px" data-action="import">${icon('upload')} 导入图片</button></div>`;
  }
  function library() {
    const count = S.cases.length;
    const recent = S.boot.recent_case;
    const resume = recent ? `<div class="resume"><span>继续研究 · ${esc(caseTitle(recent))}<small class="micro"> · ${recent.status==='shared'?'公共案例':'私密草稿'}</small></span>${caseActions(recent)}<button class="btn small" data-action="study-open" data-id="${esc(recent.id)}">继续 ${icon('arrow')}</button></div>` : '';
    const results = S.searchError && !count
      ? `<div class="save-error">${esc(S.searchError)}<br><button class="link-button" data-action="search-now">重新搜索</button></div>`
      : count ? grid(S.cases) : `<div class="empty"><strong>${S.query || Object.values(S.filters).some(Boolean) ? '没有找到对应案例' : '还没有案例'}</strong><p>${S.query || Object.values(S.filters).some(Boolean) ? '试试更短的关键词，或清除筛选。' : 'Ctrl+V 粘贴截图，或拖入、批量导入；不填标题也能保存。'}</p>${S.query || Object.values(S.filters).some(Boolean) ? '<button class="btn" data-action="reset-search">查看全部案例</button>' : '<button class="btn primary" data-action="import">收录截图</button>'}</div>`;
    const more = S.hasMore ? `${S.searchError && count ? `<div class="save-error" style="margin-top:18px">${esc(S.searchError)}</div>` : ''}<div style="display:flex;justify-content:center;margin-top:22px"><button class="btn" data-action="load-more" ${S.searchBusy ? 'disabled' : ''}>${S.searchBusy ? '正在加载…' : S.searchError ? '重试加载更多' : '加载更多案例'}</button></div>` : '';
    return `<section class="page">${contextBanner()}${sharedBanner()}<div class="library-header between"><div><span class="eyebrow">CASE STUDIES</span><h1>案例研究</h1></div><div class="button-group"><button class="btn" data-action="paste">${icon('paste')} 粘贴</button><button class="btn primary" data-action="import">${icon('plus')} 收录截图</button></div></div>${searchBox(S.query)}${resume}<div class="between results-head"><span>${S.searchBusy ? '正在找图…' : `${S.hasMore ? '已显示 ' : ''}${count} 个案例${S.query ? ` · “${esc(S.query)}”` : ''}`}</span><button class="btn ghost small" data-action="toggle-filters" aria-expanded="${S.filterOpen}">${icon('filter')} 筛选${Object.values(S.filters).some(Boolean) ? ' · 已启用' : ''}</button></div>${S.filterOpen ? `<div class="filter-bar"><label>品种<input class="field" data-filter="symbol" value="${esc(S.filters.symbol)}" placeholder="名称或代码"></label><label>周期<input class="field" data-filter="timeframe" value="${esc(S.filters.timeframe)}" placeholder="如 日线、5m"></label><label>市场<input class="field" data-filter="market" value="${esc(S.filters.market)}" placeholder="如 A股、加密"></label><label>贡献者<select class="field" data-filter="contributor"><option value="">全部</option><option value="me" ${S.filters.contributor==='me'?'selected':''}>我上传的案例</option></select></label><label>来源<select class="field" data-filter="data_kind"><option value="">全部</option><option value="imported" ${S.filters.data_kind === 'imported' ? 'selected' : ''}>个人导入</option><option value="test" ${S.filters.data_kind === 'test' ? 'selected' : ''}>测试样本</option></select></label>${S.scope==='public'&&S.boot.shared_status?.admin?`<label>状态<select class="field" data-filter="hidden"><option value="">正常案例</option><option value="yes" ${S.filters.hidden==='yes'?'selected':''}>已下架</option></select></label>`:''}<button class="btn ghost small" data-action="clear-filters">清除</button></div>` : ''}<div id="search-results">${results}${more}</div></section>`;
  }
  function study() {
    const c = S.case;
    if (!c) return '<div class="loading">正在打开案例…</div>';
    const image = imageOf(c,S.imageIndex);
    const src = imageUrl(image);
    const topics = c.topic_ids || [];
    return `<section class="page study-page">${contextBanner()}<div class="study-header between"><div><h1>${esc(caseTitle(c))}</h1><p>${esc(summary(c))} · ${c.status==='shared'?'公共案例 · '+esc(c.contributor.name):sourceLabel(c)+' · 本机私密草稿'}</p></div><div class="button-group">${caseAction(c,'edit','编辑',c.status!=='shared'||S.boot.shared_status?.writable,'需要公共库写入权限')}${caseActions(c)}<button class="btn" data-action="study-back">${icon('back')} 返回搜索</button><button class="btn" data-action="original">${icon('zoom')} 查看原图</button>${S.context?.can_compare === true && !S.context?.comparison ? '<button class="btn primary" data-action="compare">' + icon('layers') + ' 与当前行情对照</button>' : ''}</div></div><div class="study-layout"><section class="photo-panel"><div class="photo-heading"><span>${icon('image')} 历史原图</span><span class="muted">${c.data_kind === 'test' ? '测试样本 · ' : ''}${S.imageIndex + 1} / ${(c.images || []).length}</span></div><button class="study-image" data-action="original" title="放大原图">${src ? `<img src="${esc(src)}" alt="${esc(image?.name || caseTitle(c))}">` : `<span class="muted">${esc(imageMessage(image))}</span>`}</button>${gallery(c)}<div class="photo-footer"><div class="topic-list">${(c.tags || []).map(t => `<span class="tag">${esc(t)}</span>`).join('')}</div>${c.status==='shared'?termColors(c):`<button class="btn ghost small" data-action="append-images">${icon('plus')} 追加图片</button>`}</div></section><aside class="study-side"><h2>案例笔记</h2><nav class="tabs">${[['memory','案例资料'],['notes','个人笔记'],['topics','知识线索'],...(c.status==='shared'?[['comments','公共留言'],['history','修改历史']]:[])].map(([id,name]) => `<button data-action="study-pane" data-pane="${id}" class="${S.studyPane === id ? 'active' : ''}">${name}</button>`).join('')}</nav><div class="side-content">${c.hidden?'<div class="alert-line">已下架 · 原图和记录保留</div>':''}${c.revision_conflict?'<div class="alert-line">资料有并发修改，当前显示分歧前版本。请查看修改历史后重新保存。</div>':''}${c.visibility_conflict?'<div class="alert-line">上下架操作冲突，案例暂保持下架；请重新确认状态。</div>':''}${studyPane(c,topics)}</div></aside></div></section>`;
  }
  function gallery(c, action = 'case-image') {
    return c.images?.length > 1 ? `<div class="small-gallery">${c.images.map((image,index) => `<button class="${S.imageIndex === index ? 'active' : ''}" data-action="${action}" data-index="${index}" aria-label="第 ${index + 1} 张图片" title="${esc(image.name || '案例图片')}"><span class="micro">第 ${index + 1} 张</span></button>`).join('')}</div>` : '';
  }
  function studyPane(c,topics) {
    if (S.studyPane === 'comments') return `<p class="micro">团队可见</p>${(c.comments||[]).map(n=>`<article class="note-item"><small>${esc(n.author.name)} · ${esc(date(n.created))}</small><p class="memory">${esc(n.text)}</p></article>`).join('')||'<div class="inline-empty">还没有公共留言。</div>'}<div class="note-composer"><textarea id="public-comment" class="field" maxlength="10000" data-draft="public-comment:${esc(c.id)}" aria-label="公共留言" placeholder="留下自己的观点">${esc(S.draftText['public-comment:'+c.id]||'')}</textarea>${S.boot.shared_status?.writable?'<button class="btn primary small" data-action="save-comment">发表公共留言</button>':''}<button class="btn ghost small" data-action="reload-case">刷新留言</button></div>`;
    if (S.studyPane === 'history') {
      const revisions=[{id:'original',author:c.contributor,created:c.created,values:c.original_metadata},...(c.history||[])];
      return revisions.map(n=>`<article class="note-item"><small>${n.id==='original'?'原始贡献':'资料修订'} · ${esc(n.author.name)} · ${esc(date(n.created))}</small><b>${esc(n.values?.title||'未命名')}</b><p class="memory">${esc(n.values?.memory||'')}</p><small>${esc((n.values?.keywords||[]).join(' / '))}<br>${esc((n.values?.term_ids||[]).map(topicName).join(' / '))}</small></article>`).join('');
    }
    if (S.studyPane === 'memory') return `${c.personal_error?`<div class="alert-line">${esc(c.personal_error)}</div>`:''}${c.trial_setup_error?`<div class="alert-line">${esc(c.trial_setup_error)}</div>`:''}<div class="memory">${esc(c.memory || '尚未添加记忆描述')}</div><div class="rule"></div><div class="source-details">${c.keywords?.length ? `<div>关键词 <strong>${esc(Array.isArray(c.keywords) ? c.keywords.join(' / ') : c.keywords)}</strong></div>` : ''}<div>收录于 <strong>${esc(date(c.created))}</strong></div><div>图片 <strong>${c.images?.length || 0} 张</strong></div></div><div class="form-actions">${c.status==='shared'?`<button class="btn small" data-action="mark-studied">记为已研究</button><button class="btn ghost small" data-action="reload-case">刷新案例</button>`:''}</div><div class="rule"></div>${c.hidden?'':`<button class="btn ghost small" data-action="start-trial" data-id="${esc(c.id)}">${icon('trial')} 开始分阶段试炼</button>`}${c.status==='shared'?'':'<button class="btn ghost small" data-action="configure-trial">设置试炼</button>'}`;
    if (S.studyPane === 'topics') return `<div class="topic-list">${topics.length ? topics.map(id => `<button class="topic-chip" data-action="open-topic" data-id="${esc(id)}">${esc(topicName(id))}</button>`).join('') : '<span class="micro">尚未关联知识主题</span>'}</div>${c.status==='shared'?'':'<div class="form-actions"><button class="btn small" data-action="edit-case">关联术语</button></div>'}`;
    return `${notesOf(c).length ? `<div class="note-list">${notesOf(c).map(note => `<article class="note-item"><small>${esc(note.author || '我')} · ${esc(date(note.created))}</small><p>${esc(note.text || note.content || '')}</p></article>`).join('')}</div>` : '<div class="inline-empty">还没有研究记录。</div>'}<div class="note-composer"><label class="field-label" for="case-note">个人研究笔记 · 仅本人可见</label><textarea id="case-note" class="field" data-draft="case-note:${esc(c.id)}" placeholder="现在看到了什么？">${esc(S.draftText['case-note:' + c.id] || '')}</textarea><button class="btn primary small" data-action="save-note">保存研究笔记</button></div>`;
  }
  function trialFraction() {
    const cfg=S.trialCase?.trial_setup;
    return cfg?.mode==='mask' ? (S.trialRecord ? cfg.cutoff+(1-cfg.cutoff)*S.trialReveal : cfg.cutoff) : 1;
  }
  function trialMarkup(image,id='trial-image') {
    if(!imageUrl(image)) return `<span class="muted">${esc(imageMessage(image))}</span>`;
    if(S.trialCase?.trial_setup?.mode==='mask') return `<canvas id="${id}" class="masked-chart" width="${image.width}" height="${image.height}" aria-label="按入场分界遮挡的走势图"></canvas>`;
    return `<img id="${id}" src="${esc(imageUrl(image))}" alt="阶段截图" draggable="false">`;
  }
  function paintMask() {
    if(S.page!=='trial'||S.trialCase?.trial_setup?.mode!=='mask'||typeof Image==='undefined') return;
    const target=imageTarget(), canvas=$(S.original?'#original-image':'#trial-image');
    if(!target || !canvas || canvas.tagName!=='CANVAS' || !imageUrl(target.image)) return;
    const ratio=trialFraction(), generation=(S.maskGeneration||0)+1; S.maskGeneration=generation;
    const submit=$('[data-action="save-judgment"]');if(submit)submit.disabled=true;
    const source=new Image(); const release=()=>{source.onload=null;source.onerror=null;source.src='';}; source.onload=()=>{
      if(S.maskGeneration!==generation||imageTarget()?.key!==target.key||!canvas.isConnected) {release();return;}
      const w=canvas.width,h=canvas.height,x=Math.floor(w*ratio),ctx=canvas.getContext('2d');
      ctx.fillStyle='#08111c';ctx.fillRect(0,0,w,h);
      ctx.drawImage(source,0,0,x,h,0,0,x,h);
      if(ratio<1) {ctx.strokeStyle='#8aafd0';ctx.lineWidth=Math.max(1,w/1000);ctx.beginPath();ctx.moveTo(x,0);ctx.lineTo(x,h);ctx.stroke();}
      canvas.complete=true;canvas.naturalWidth=w;canvas.naturalHeight=h;
      const save=$('[data-action="save-judgment"]');if(save) save.disabled=!S.judgment;
      release();if(!S.original)renderMarks();
    };source.onerror=()=>{release();toast('截图绘制失败，请重新读取原图。',true);};source.src=imageUrl(target.image);
  }
  function trial() {
    const c=S.trialCase;
    if(!c) return `<section class="page"><span class="eyebrow">PA PRACTICE</span><h1>PA 交易试炼</h1><div class="empty"><strong>从入场时开始判断</strong><p>随机抽取已设置前后截图或入场分界的案例。</p><button class="btn primary" data-action="choose-trial">随机开始</button></div>${S.trials.length?trialHistory():''}</section>`;
    const image=imageOf(c,S.imageIndex), judged=!!S.trialRecord, cfg=c.trial_setup;
    const steps=cfg?.mode==='sequence'?cfg.image_ids:[];
    const next=judged&&(cfg?.mode==='mask'?S.trialReveal<1:S.trialStep<steps.length-1);
    return `<section class="page"><div class="between wrap"><div><span class="eyebrow">PA PRACTICE</span><h1>PA 交易试炼</h1></div><button class="btn small" data-action="choose-trial">随机下一例</button></div><div class="trial-layout"><section class="photo-panel"><div class="photo-heading"><span>${judged?esc(caseTitle(c)):'入场时 · 先留下判断'}</span><span class="trial-label">${cfg?.mode==='mask'?'截图遮挡练习':`分阶段截图 · ${S.trialStep+1} / ${steps.length}`}${c.data_kind==='test'?' · 测试样本':''}</span></div><div class="trial-image-wrap ${S.marking?'marking':''}" id="trial-image-wrap">${trialMarkup(image)}<div class="mark-layer" id="trial-mark-layer"></div></div><div class="trial-footer"><span>截图原有文字可能包含提示 · 无自动评分</span><div class="button-group">${!judged?`<button class="btn ghost small" data-action="toggle-mark">${icon('pin')} ${S.marking?'完成标记':'标记位置'}</button>`:''}<button class="btn ghost small" data-action="trial-original">${icon('zoom')} 放大当前阶段</button>${next?'<button class="btn primary small" data-action="trial-next">揭示下一阶段 →</button>':''}</div></div></section><aside class="trial-panel"><div class="trial-depth">${[['quick','快速判断'],['structure','结构辨析'],['deep','深度推演']].map(([id,n])=>`<button class="${S.trialDepth===id?'active':''}" data-action="trial-depth" data-depth="${id}" ${judged?'disabled':''}>${n}</button>`).join('')}</div>${!judged?`<h2>此刻你会怎么做？</h2><div class="judgments">${[['consider','考虑计划'],['wait','继续观察'],['pass','主动放弃']].map(([id,n])=>`<button data-action="judgment" data-value="${id}" class="${S.judgment===id?'active':''}">${n}</button>`).join('')}</div><label class="field-label" for="trial-thought">一句判断（可选）</label><textarea id="trial-thought" class="field" placeholder="先留下自己的看法">${esc(S.trialThought)}</textarea><div class="form-actions"><button class="btn primary" data-action="save-judgment" ${!S.judgment||!imageUrl(image)?'disabled':''}>记录判断</button></div>`:`<div class="judgment-record"><b>${esc(judgmentName(S.trialRecord.judgment))}</b><p>${esc(S.trialRecord.details?.thought||'')}</p><p>判断已保存 · ${esc(date(S.trialRecord.created))}</p></div><div class="trial-review"><label class="field-label" for="trial-evidence">后来看到的证据</label><textarea id="trial-evidence" class="field" data-review="evidence">${esc(S.trialReview.evidence||'')}</textarea>${S.trialDepth!=='quick'?`<label class="field-label" for="trial-invalidation">什么会使判断失效？</label><textarea id="trial-invalidation" class="field" data-review="invalidation">${esc(S.trialReview.invalidation||'')}</textarea>`:''}${S.trialDepth==='deep'?`<label class="field-label" for="trial-reflection">后续推演</label><textarea id="trial-reflection" class="field" data-review="reflection">${esc(S.trialReview.reflection||'')}</textarea>`:''}<div class="form-actions"><button class="btn small" data-action="save-trial-review">保存事后研究</button><button class="btn primary small" data-action="finish-trial">完成</button></div></div>`}</aside></div>${S.trials.length?trialHistory():''}</section>`;
  }
  function revealNext() {
    if(!S.trialRecord || S.saving || S.original) return;
    const cfg=S.trialCase.trial_setup;
    if(cfg.mode==='mask') S.trialReveal=Math.min(1,Math.round((S.trialReveal+.25)*100)/100);
    else {S.trialStep=Math.min(cfg.image_ids.length-1,S.trialStep+1);S.imageIndex=S.trialCase.images.findIndex(i=>i.id===cfg.image_ids[S.trialStep]);}
    render();
  }
  function openTrialSetup(c,thenStart=false) {
    S.setupCase=c;S.setupThenStart=thenStart;S.setupDraft=JSON.parse(JSON.stringify(c.trial_setup||{mode:c.images.length>1?'sequence':'mask',image_ids:c.images.slice(0,Math.min(2,c.images.length)).map(i=>i.id),cutoff:.6}));
    if(S.setupDraft.mode==='mask')S.setupDraft.image_ids=S.setupDraft.image_ids.slice(0,1);
    renderTrialSetup();
  }
  function renderTrialSetup() {
    const c=S.setupCase,d=S.setupDraft, options=(id)=>c.images.map((im,i)=>`<option value="${esc(im.id)}" ${im.id===id?'selected':''}>第 ${i+1} 张 · ${esc(im.name)}</option>`).join('');
    const fields=d.mode==='sequence'?d.image_ids.map((id,i)=>`<label class="field-label">${i?'后续阶段 '+i:'入场时'}<select class="field" data-setup-step="${i}">${options(id)}</select></label>`).join('')+`<button class="btn small" data-action="setup-add-step" ${d.image_ids.length>=c.images.length?'disabled':''}>追加后续阶段</button>`:`<label class="field-label">截图<select class="field" data-setup-step="0">${options(d.image_ids[0])}</select></label><label class="field-label">入场分界 <output id="cutoff-value">${Math.round(d.cutoff*100)}%</output><input class="field" id="setup-cutoff" type="range" min="5" max="95" value="${Math.round(d.cutoff*100)}"></label><div id="setup-chart" class="setup-chart"><img id="setup-image" alt="点击图片标记入场分界"><span id="setup-line" style="left:${d.cutoff*100}%"></span></div><p class="micro">点击图上入场时的位置，右侧作为后续走势。</p>`;
    overlayHTML(dialog('设置试炼',`<label class="field-label">呈现方式<select id="setup-mode" class="field"><option value="mask" ${d.mode==='mask'?'selected':''}>单图 · 遮挡后续</option><option value="sequence" ${d.mode==='sequence'?'selected':''} ${c.images.length<2?'disabled':''}>多图 · 按阶段揭示</option></select></label>${fields}<p class="micro">截图原有文字和画线可能透露后续信息。</p>`,`<button class="btn" data-action="close-overlay">取消</button><button class="btn primary" data-action="save-trial-setup" ${S.saving?'disabled':''}>保存${S.setupThenStart?'并开始':''}</button>`,true),'trial-setup');
    if(d.mode==='mask'){
      const id=d.image_ids[0];api('get_image',c.id,id,false).then(r=>{if(S.overlay==='trial-setup'&&S.setupCase?.id===c.id&&S.setupDraft?.image_ids[0]===id){const im=$('#setup-image');if(im)im.src=r.image.data_url;}}).catch(e=>toast(e.message,true));
    }
  }
  async function saveTrialSetup() {
    if(S.saving)return;S.saving++;
    const c=S.setupCase, start=S.setupThenStart;
    try {const d=await api('set_trial_setup',c.id,S.setupDraft);c.trial_setup=d.setup;S.dirtyMetadata=false;closeOverlay(true);if(S.case?.id===c.id)S.case.trial_setup=d.setup;if(start) await startTrial(c.id);else render();toast('试炼设置已保存');}
    catch(e){toast(e.message,true);}finally{S.saving--;}
  }
  function judgmentName(value) { return ({consider:'考虑计划',wait:'继续观察',pass:'主动放弃'})[value] || value || '已记录判断'; }
  function trialHistory() {
    return `<div class="section-head"><h2>我的判断记录</h2></div><div class="timeline">${S.trials.slice(0,8).map(record => `<article class="timeline-item"><b>${esc(judgmentName(record.judgment))}</b><p>${esc(record.case_title || record.title || '截图自主试炼')}${record.data_kind === 'test' ? ' · 测试样本' : ''}</p><small>${esc(date(record.created))}</small>${record.case_id && record.case_available!==false ? ` · <button class="link-button" data-action="study-open" data-id="${esc(record.case_id)}">查看案例</button>` : ''}</article>`).join('')}</div>`;
  }
  function universe() {
    const graph=S.graph||{nodes:[],edges:[]}, nodes=graph.nodes||[], selected=nodes.find(n=>n.id===S.topicId);
    const positions=new Map(nodes.map((n,i)=>{const a=i*2.39996,r=90+Math.sqrt(i)*66;return [n.id,{x:500+Math.cos(a)*r,y:415+Math.sin(a)*r*.8}];}));
    const lines=(graph.edges||[]).map(e=>{const a=positions.get(e.source),b=positions.get(e.target);return a&&b?`<line class="cooccurrence" x1="${a.x}" y1="${a.y}" x2="${b.x}" y2="${b.y}" stroke-width="${Math.min(3,.5+Math.log2(e.count+1)*.4)}"><title>${e.count} shared cases</title></line>`:'';}).join('');
    const dots=nodes.map(n=>{const p=positions.get(n.id),r=5+Math.min(13,Math.sqrt(n.case_count)*2);return `<g class="term-node ${selected?.id===n.id?'selected':''}" data-action="select-topic" data-id="${esc(n.id)}" role="button" tabindex="0" aria-label="${esc(n.name)}"><circle cx="${p.x}" cy="${p.y}" r="${r+10}" fill="transparent"/><circle cx="${p.x}" cy="${p.y}" r="${r}" fill="${n.color}"/><text x="${p.x}" y="${p.y+r+19}">${esc(n.name)} · ${n.case_count}</text></g>`;}).join('');
    const v=S.atlasView;
    return `<section class="universe-page graph-page"><div class="universe-top"><span class="eyebrow">KNOWLEDGE GRAPH</span><h1>知识宇宙</h1><span class="micro">公共案例 · ${nodes.length} terms</span></div><div class="universe-stage"><svg id="atlas-map" viewBox="0 0 1000 800" role="group" aria-label="共享知识图谱"><g id="atlas-world" transform="translate(${v.x} ${v.y}) translate(500 400) scale(${v.zoom}) translate(-500 -400)">${lines}${dots}${nodes.length?'':'<circle class="origin-point" cx="500" cy="415" r="3"/>'}</g></svg></div><div class="atlas-tools"><button class="btn small" data-action="atlas-reset">定位</button><button class="btn small" data-action="atlas-out" aria-label="缩小图谱">−</button><button class="btn small" data-action="atlas-in" aria-label="放大图谱">＋</button></div><aside class="universe-inspector"><span class="eyebrow">SHARED CASES</span><h2>${esc(selected?.name||'知识关联')}</h2>${!nodes.length?'<p class="micro">还没有带标准术语的公共案例。</p>':!selected?'<p class="micro">选择术语，查看相关案例。</p>':''}<div class="topic-case-list">${S.topicLoading?'正在查找…':S.topicCases.map(c=>`<button class="topic-case" data-action="study-open" data-id="${esc(c.id)}"><span class="mini-thumb" data-thumb-case="${esc(c.id)}">${thumbOf(c)?`<img src="${esc(thumbOf(c))}" alt="">`:''}</span><span>${esc(caseTitle(c))}</span></button>`).join('')}</div>${selected?`<div class="topic-note-entry"><div class="rule"></div><label class="field-label" for="topic-note">个人研究</label><textarea id="topic-note" class="field" data-draft="topic-note:${esc(S.topicId)}">${esc(S.draftText['topic-note:'+S.topicId]||'')}</textarea><button class="btn small" data-action="save-topic-note">保存记录</button></div>`:''}</aside></section>`;
  }
  function atlasZoom(factor) {
    S.atlasView.zoom=Math.min(2.5,Math.max(.55,S.atlasView.zoom*factor));
    paintAtlas();
  }
  function paintAtlas() {
    const v=S.atlasView, world=$('#atlas-world'), box=$('#atlas-viewport');
    world?.setAttribute('transform',`translate(${v.x} ${v.y}) translate(500 400) scale(${v.zoom}) translate(-500 -400)`);
    if(box) for(const [k,n] of Object.entries({x:500-500/v.zoom-v.x/v.zoom,y:400-400/v.zoom-v.y/v.zoom,width:1000/v.zoom,height:800/v.zoom})) box.setAttribute(k,n);
  }
  function growth() {
    const stats = S.stats;
    const cases = Number(stats.cases || 0), images = Number(stats.images || stats.assets || 0), topics = Number(stats.researched_topics || stats.topics || 0), trials = Number(stats.trials || 0);
    const records = S.records || [];
    return `<section class="page"><span class="eyebrow">MY JOURNEY</span><h1>个人成长</h1><p class="micro">${S.boot.shared_status?.connected?'当前 Google 账号 · 本机历史记录仍在私密案例页':'本机记录 · 账号研究请连接原 Google 账号查看'}</p>${S.boot.personal_error?`<div class="alert-line">${esc(S.boot.personal_error)}</div>`:''}<div class="growth-grid"><section class="growth-cell"><h3>${S.boot.shared_status?.connected?'我的公共贡献':'本机私密案例'}</h3><strong class="growth-number">${S.boot.shared_status?.connected?Number(stats.contributions||0):cases}</strong><p>${S.boot.shared_status?.connected?`公共库共 ${Number(stats.public_cases||0)} 个案例 · 已研究 ${Number(stats.studied_cases||0)} 个`:`${images} 张原始图片 · 私密草稿`}${Number(stats.test_cases || 0) ? `<br>含 ${Number(stats.test_cases)} 个测试样本` : ''}</p><button class="btn ghost small" data-action="navigate" data-page="library">查看案例 →</button></section><section class="growth-cell"><h3>已开展的知识研究</h3><strong class="growth-number">${S.boot.personal_error?'—':topics}</strong><p>${Number(stats.topic_notes || 0)} 条主题研究记录</p><button class="btn ghost small" data-action="navigate" data-page="universe">进入知识宇宙 →</button></section><section class="growth-cell"><h3>真实判断记录</h3><strong class="growth-number">${S.boot.personal_error?'—':trials}</strong><p>截图自主试炼 · 不自动评判盈亏${Number(stats.test_trials || 0) ? `<br>含 ${Number(stats.test_trials)} 条测试样本判断` : ''}</p><button class="btn ghost small" data-action="navigate" data-page="trial">查看判断 →</button></section></div><div class="growth-lower"><section class="growth-panel"><h2>个人研究轨迹</h2>${records.length ? `<div class="timeline">${records.slice(0,12).map(record => `<article class="timeline-item"><b>${esc(record.title || record.case_title || (record.topic_id ? topicName(record.topic_id) : '个人研究'))}</b><p>${esc(record.text || record.content || record.memory || '')}</p><small>${esc(record.author || '我')} · ${esc(date(record.created))}</small>${record.case_id && record.case_available!==false ? ` · <button class="link-button" data-action="study-open" data-id="${esc(record.case_id)}">查看案例</button>` : ''}</article>`).join('')}</div>` : '<div class="inline-empty">案例笔记和主题研究保存后，会出现在这里。</div>'}</section><section class="growth-panel"><h2>判断与回看</h2>${S.trials.length ? `<div class="timeline">${S.trials.slice(0,8).map(record => `<article class="timeline-item"><b>${esc(judgmentName(record.judgment))}</b><p>${esc(record.case_title || record.title || '截图自主试炼')}${record.data_kind === 'test' ? ' · 测试样本' : ''}<br>${esc(record.details?.thought || '')}</p><small>${esc(date(record.created))}</small>${record.case_id && record.case_available!==false ? ` · <button class="link-button" data-action="study-open" data-id="${esc(record.case_id)}">回看原图</button>` : ''}</article>`).join('')}</div>` : '<div class="inline-empty">还没有判断记录。</div>'}</section></div></section>`;
  }
  function render() {
    navigation();
    const scroll = $('#main').scrollTop;
    $('#main').innerHTML = ({library,study,trial,universe,growth}[S.page] || library)();
    $('#main').scrollTop = scroll;
    if (S.page === 'trial') requestAnimationFrame(renderMarks);
    requestVisibleImage(); paintMask(); requestThumbnails();
  }
  async function navigate(page) {
    if (S.overlay) { if (!closeOverlay()) return; if(S.overlay==='original')closeOriginal(); }
    cancelSearch();
    S.caseSeq++; S.page = page;
    $('#main').scrollTop = 0;
    if (page === 'library') { render(); await search(false); }
    else if (['growth','universe','trial'].includes(page)) {
      try { await refreshData(); } catch (error) { toast(error.message,true); }
      render();
    } else render();
  }
  async function search(preserveFocus = true, append = false) {
    if (append && (S.searchBusy || !S.hasMore)) return;
    if(S.composing)return;
    const origin=S.page;
    const seq = ++S.searchSeq;
    const query = S.query;
    const filters = {...S.filters,scope:S.scope};
    const offset = append ? S.cases.length : 0;
    if (!append) { S.cases = []; S.hasMore = false; }
    S.searchBusy = true; S.searchError = '';
    const resultsLabel = $('.results-head > span');
    if (resultsLabel) resultsLabel.textContent = append ? '正在加载…' : '正在找图…';
    const moreButton = $('[data-action="load-more"]');
    if (moreButton) { moreButton.disabled = true; moreButton.textContent = '正在加载…'; }
    try {
      const result = await api('search_cases',query,filters,offset);
      if (seq !== S.searchSeq || S.page !== origin || S.page!=='library' || S.composing || query !== S.query || JSON.stringify(filters) !== JSON.stringify({...S.filters,scope:S.scope})) return;
      S.cases = append ? [...S.cases,...(result.cases || [])] : result.cases || [];
      S.hasMore = result.has_more === true;
    } catch (error) {
      if (seq !== S.searchSeq) return;
      if (!append) { S.cases = []; S.hasMore = false; }
      S.searchError = error.message;
    } finally {
      if (seq === S.searchSeq) {
        S.searchBusy = false;
        if (!S.composing && S.page===origin && S.page==='library') {
          {
            const host=$('#search-results'), html=library(), marker='<div id="search-results">';
            if(host)host.innerHTML=html.slice(html.indexOf(marker)+marker.length,html.lastIndexOf('</div></section>'));
            const count=$('.results-head > span');if(count)count.textContent=`${S.hasMore?'已显示 ':''}${S.cases.length} 个案例`;
          }
          requestThumbnails();
        }
      }
    }
  }
  function cancelSearch() {
    clearTimeout(S.searchTimer); S.searchTimer = null;
    S.searchSeq++; S.searchBusy = false;
  }
  function scheduleSearch() {
    clearTimeout(S.searchTimer);
    if(S.composing)return;
    const origin=S.page;
    S.searchTimer = setTimeout(() => {
      if(S.page===origin && S.page==='library' && !S.overlay && !S.composing)search();
    },180);
  }
  async function openCase(id, quick = false) {
    cancelSearch();
    const seq = ++S.caseSeq;
    try {
      const result = await api('get_case',id);
      if (seq !== S.caseSeq) return;
      S.case = result.case;
      S.imageIndex = 0;
      S.boot.recent_case_id = id;
      S.boot.recent_case = S.case;
      if (quick) { S.returnPage = S.page; S.returnScroll = $('#main').scrollTop; openOriginal(false); }
      else {
        if (S.page !== 'study') { S.returnPage = S.page; S.returnScroll = $('#main').scrollTop; }
        S.page = 'study'; S.studyPane = 'memory'; render(); $('#main').scrollTop = 0;
      }
    } catch (error) { if (seq === S.caseSeq) toast(error.message,true); }
  }
  async function backToSearch() {
    S.caseSeq++;
    S.page = S.returnPage === 'study' ? 'library' : S.returnPage;
    if (!['library','universe','growth','trial'].includes(S.page)) S.page = 'library';
    render();
    if(S.sharedChanged&&S.page==='library'){S.sharedChanged=false;await search(false);}
    $('#main').scrollTop = S.returnScroll;
  }
  function dialog(title,body,foot,wide = false) {
    return `<div class="overlay"><section class="dialog ${wide ? 'wide' : ''}" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="dialog-head"><h2>${title}</h2><button class="btn ghost icon-button" data-action="close-overlay" aria-label="关闭">${icon('close')}</button></div><div class="dialog-body">${body}</div>${foot ? `<div class="dialog-foot">${foot}</div>` : ''}</section></div>`;
  }
  function overlayHTML(html,type) {
    S.overlay = type;
    $('#overlay-root').innerHTML = html;
    const focus = $('#overlay-root button') || $('#overlay-root input');
    focus?.focus();
  }
  function teamReferenceInput() {
    overlayHTML(dialog('打开团队只读引用',
      '<p>引用本身不授予访问权限。只接受既有 PA 团队目录内的案例；打开时必须联网验证当前账号与版本。</p>'+
      '<label>粘贴案例引用 <input id="pa-reference-input" maxlength="256" autocomplete="off"></label>',
      '<button class="btn primary" data-action="open-pa-reference">核对并打开</button>'),'team-reference');
    $('#pa-reference-input')?.focus();
  }
  async function viewTeamReference(mode,value,index=0) {
    const seq=++S.caseSeq;
    // Drop the last case before verifying the next one, including failed,
    // offline and revoked lookups. Reopening must not rely on page caches.
    overlayHTML(dialog('团队只读引用','<p>正在联网核对团队访问权限和案例版本…</p>',''),'team-reference');
    let info;
    try {info=await api('case_reference',mode,value,index);}
    catch(e){
      if(seq===S.caseSeq && S.overlay==='team-reference') {
        overlayHTML(dialog('无法打开团队引用',`<p>${esc(e.message)}</p>`,
          '<button class="btn" data-action="enter-pa-reference">重新输入</button>'),'team-reference');
      }
      return;
    }
    if(seq!==S.caseSeq || S.overlay!=='team-reference')return;
    const c=info.view;
    const lead = mode==='make' ? '<p>下方是该版本的案例定位符，不是公开网址。只发给已有 PA 团队访问权的人。</p>' :
      '<p>仅展示本版本的已发布内容；不加载任何人的笔记、练习或交易记录。</p>';
    const image=info.preview?`<img style="display:block;max-width:100%;max-height:38vh" alt="已发布案例的第 ${index+1} 张图" src="${esc(info.preview)}">`:'';
    const controls= mode==='open' && c.image_count>1 ?
      `<p>${index+1}/${c.image_count} <button class="btn small" data-action="page-pa-reference" data-index="${index-1}" ${index===0?'disabled':''}>上一张</button> <button class="btn small" data-action="page-pa-reference" data-index="${index+1}" ${index+1>=c.image_count?'disabled':''}>下一张</button></p>`:'';
    const body=lead+`<h3>${esc(caseTitle(c))}</h3><p>${esc(summary(c))} · ${esc(sourceLabel(c))} · ${esc(c.author)}</p><p>${esc(c.memory)}</p><p>${esc(c.keywords.join('、'))}</p>${image}${controls}
      <label>固定版本引用 <input id="pa-reference-value" style="width:100%" readonly value="${esc(info.reference)}"></label>
      <small>修订或下架后旧引用不能再打开；已经看到的内容不能追溯撤回。</small>`;
    overlayHTML(dialog('团队案例 · 只读',body,'<button class="btn" data-action="select-pa-reference">选中引用以复制</button><button class="btn" data-action="close-overlay">关闭</button>'),'team-reference');
  }
  function closeOverlay(force = false) {
    if (S.saving && !force) return false;
    if (S.overlay === 'capture' && S.pending.length && !force) {
      captureMetadata();
      if (!window.confirm('这些截图尚未保存。放弃本次收录？')) return false;
      const tokens = S.pending.map(p => p.token);
      api('discard_capture',tokens).catch(() => {});
      S.pending = []; S.captureMetadata = {}; S.captureError = ''; S.captureCaseId = null; S.duplicateAllowed = false;
    }
    if (['metadata','trial-setup'].includes(S.overlay) && S.dirtyMetadata && !force) {
      if (!window.confirm('资料尚未保存。放弃修改？')) return false;
      S.dirtyMetadata = false;
    }
    S.caseSeq++;
    S.overlay = null; S.original = null; S.editSession = null;
    $('#overlay-root').innerHTML = '';
    const context=S.actionContext;S.actionContext=null;
    if(context){
      S.case=context.previousCase?.id===context.case.id?(context.deleted?null:context.updated||context.case):context.previousCase;
      if(context.viewer&&!context.deleted){S.original={...context.viewer,case:context.updated||context.case};renderOriginal();}
    }
    return true;
  }
  function captureMetadata() {
    if (!$('#capture-form')) return;
    S.captureMetadata = readMetadata($('#capture-form'));
    S.captureGroup = !!$('#capture-group')?.checked;
    S.duplicateAllowed = !!$('#capture-duplicate')?.checked;
  }
  function readMetadata(form) {
    const result = {};
    $$('[data-meta]',form).forEach(field => { result[field.dataset.meta] = field.value.trim(); });
    result.keywords = String(result.keywords || '').split(/[,，;；\n]+/).map(v => v.trim()).filter(Boolean);
    result.tags = String(result.tags || '').split(/[,，;；\n]+/).map(v => v.trim()).filter(Boolean);
    result.topic_ids = $$('[data-topic-select]:checked',form).map(field => field.dataset.topicSelect);
    return result;
  }
  function termPicker(metadata) {
    return `<label class="field-label">Brooks terms</label><input class="field" data-term-search placeholder="Search · H2, Breakout…" aria-label="Search Brooks terms"><div class="term-picker">${S.terms.map(t=>`<label data-term-option data-match="${esc([t.name,...t.aliases].join(' ').toLowerCase())}"><input type="checkbox" data-topic-select="${esc(t.id)}" ${(metadata.topic_ids||[]).includes(t.id)?'checked':''}><i style="background:${t.color}"></i>${esc(t.name)}</label>`).join('')}</div>`;
  }
  function metadataForm(metadata = {}, id = 'capture-form') {
    const keywords = Array.isArray(metadata.keywords) ? metadata.keywords.join('，') : metadata.keywords || '';
    const tags = Array.isArray(metadata.tags) ? metadata.tags.join('，') : metadata.tags || '';
    return `<div id="${id}" class="capture-form">${termPicker(metadata)}<label class="field-label" for="${id}-memory">一句记忆（可选）</label><textarea id="${id}-memory" class="field" data-meta="memory" placeholder="当时最想记住什么？">${esc(metadata.memory || '')}</textarea><label class="field-label" for="${id}-keywords">关键词（可选）</label><input id="${id}-keywords" class="field" data-meta="keywords" value="${esc(keywords)}" placeholder="如 microDB，ETHUSD，锦和商业"><details class="advanced-fields"><summary>补充资料</summary><label class="field-label" for="${id}-title">标题</label><input id="${id}-title" class="field" data-meta="title" value="${esc(metadata.title || '')}"><div class="metadata-grid" style="margin-top:13px"><label class="field-label">品种<input class="field" data-meta="symbol" value="${esc(metadata.symbol || '')}" placeholder="代码或名称"></label><label class="field-label">周期<input class="field" data-meta="timeframe" value="${esc(metadata.timeframe || '')}" placeholder="如 日线、5m"></label><label class="field-label">市场<input class="field" data-meta="market" value="${esc(metadata.market || '')}" placeholder="如 A股、加密"></label><label class="field-label">资料来源<select class="field" data-meta="data_kind"><option value="imported" ${metadata.data_kind !== 'test' ? 'selected' : ''}>个人导入</option><option value="test" ${metadata.data_kind === 'test' ? 'selected' : ''}>测试样本</option></select></label></div><label class="field-label">已确认的 PA 标签</label><input class="field" data-meta="tags" value="${esc(tags)}" placeholder="多个标签用逗号分隔"><label class="field-label">关联知识主题</label><div class="topic-selector">${S.topics.filter(topic => topic.parent_id && (metadata.topic_ids || []).includes(topic.id)).map(topic => `<label><input type="checkbox" data-topic-select="${esc(topic.id)}" ${(metadata.topic_ids || []).includes(topic.id) ? 'checked' : ''}>${esc(topic.name)}</label>`).join('')}</div></details></div>`;
  }
  function renderCapture() {
    const hasDuplicates = S.pending.some(p => p.duplicate_cases?.length);
    const append = !!S.captureCaseId;
    const body = `<div class="save-error">${esc(S.captureError)}</div><div class="capture-layout"><div><div class="pending-list">${S.pending.map((pending,index) => `<div class="pending-photo"><img src="${esc(imageUrl(pending))}" alt="待保存截图 ${index + 1}"><div><span>${esc(pending.name || `截图 ${index + 1}`)}</span><span>未保存</span></div>${pending.duplicate_cases?.length ? `<p>已收录过相同图片：${esc(pending.duplicate_cases.map(c => typeof c === 'string' ? c : caseTitle(c)).join('、'))}</p>` : ''}</div>`).join('')}</div><div class="button-group" style="margin-top:11px"><button class="btn small" data-action="import">${icon('plus')} 继续导入</button><button class="btn ghost small" data-action="paste">${icon('paste')} 粘贴</button></div></div><div>${append ? `<div class="memory">追加到 · ${esc(caseTitle(S.case))}<br>新图保存后会与原图并列保留。</div>` : metadataForm(S.captureMetadata)}${!append && S.pending.length > 1 ? `<div class="grouping"><label><input type="radio" name="capture-grouping" ${!S.captureGroup ? 'checked' : ''}>每张图保存为独立案例</label><label><input id="capture-group" type="radio" name="capture-grouping" ${S.captureGroup ? 'checked' : ''}>组成同一个研究案例</label></div>` : ''}${hasDuplicates ? `<div class="alert-line">图片重复。原有案例会保留。</div><label class="field-label row"><input id="capture-duplicate" type="checkbox" ${S.duplicateAllowed ? 'checked' : ''}>我知道图片重复，仍${append ? '追加原图' : '保存新案例'}</label>` : ''}</div></div>`;
    const foot = `<span class="micro">${icon('lock')} 本机私密草稿 · ${S.pending.length} 张待保存</span><div class="button-group"><button class="btn ghost" data-action="close-overlay">取消</button>${!append?'<button class="btn" data-action="save-draft">存草稿</button>':''}<button id="capture-save" class="btn primary" data-action="save-capture" ${S.saving ? 'disabled' : ''}>${S.saving ? '正在保存…' : append ? '保存追加图片' : '保存案例'}</button></div>`;
    overlayHTML(dialog(append ? '追加图片' : '收录截图',body,foot,true),'capture');
    if (!append && !S.captureMetadata.memory) setTimeout(() => $('#capture-form-memory')?.focus(),0);
  }
  let stageQueue = Promise.resolve();
  function queuePending(action) {
    S.staging++;
    stageQueue = stageQueue.then(async () => {
      if (S.overlay === 'capture') captureMetadata();
      try {
        const result = await action();
        const pending = result.pending || [];
        if (!pending.length) return;
        S.pending.push(...pending);
        S.captureError = '';
        renderCapture();
      } catch (error) { toast(error.message,true); }
      finally { S.staging--; }
    });
    return stageQueue;
  }
  function importFiles() { return queuePending(() => api('import_files',S.captureCaseId)); }
  function pasteNative() { return queuePending(() => api('paste_image',S.captureCaseId)); }
  async function stageFiles(files) {
    const images = Array.from(files).filter(file => /^image\/(png|jpeg|webp)$/i.test(file.type) || /\.(png|jpe?g|webp)$/i.test(file.name));
    if (!images.length) { toast('请选择 PNG、JPEG 或 WebP 图片。',true); return; }
    if (images.length > 100 || images.reduce((sum,file) => sum + file.size,0) > 128 * 1024 * 1024) { toast('每批最多 100 张、合计 128 MB，请分批导入。',true); return; }
    S.staging++;
    try {
    const values = [];
    for (const file of images) {
      if (file.size > 32 * 1024 * 1024) { toast(`${file.name} 超过 32 MB，请使用较小图片。`,true); continue; }
      const data = await new Promise((resolve,reject) => {
        const reader = new FileReader(); reader.onload = () => resolve(reader.result); reader.onerror = () => reject(new Error(`读取 ${file.name} 失败`)); reader.readAsDataURL(file);
      });
      values.push({name:file.name || `剪贴板截图-${new Date().toISOString().replace(/[:.]/g,'-')}.png`,data_url:data});
    }
    if (values.length) return queuePending(() => api('stage_images',values,S.captureCaseId));
    } finally { S.staging--; }
  }
  async function saveCapture(formal = false) {
    if (S.saving || !S.pending.length) return;
    captureMetadata();
    if (S.pending.some(p => p.duplicate_cases?.length) && !S.duplicateAllowed) {
      S.captureError = '这批图片中有重复文件。确认上方选项后才能继续保存。'; renderCapture(); return;
    }
    const tokens = S.pending.map(p => p.token);
    S.saving++; renderCapture();
    let committed = false;
    try {
      const result = await api('save_capture',tokens,S.captureMetadata,{allow_duplicates:S.duplicateAllowed,case_id:S.captureCaseId,group:S.captureGroup,formal:formal&&!S.captureCaseId});
      if (result.duplicates?.length && !result.cases?.length) {
        S.captureError = '发现重复图片。请确认仍要保存。';
        S.pending[0].duplicate_cases = result.duplicates;
        result.duplicates.forEach(duplicate => {
          const pending = S.pending.find(p => p.token === duplicate.token);
          if (pending) pending.duplicate_cases = duplicate.cases || duplicate.duplicate_cases || [duplicate];
        });
        return;
      }
      if (!result.cases?.length) throw new Error('未收到保存确认，请重新打开案例库核对。');
      committed = true;
      const appended = S.captureCaseId;
      S.scope='private';
      const savedCount = S.pending.length;
      S.pending = []; S.captureMetadata = {}; S.captureError = ''; S.captureGroup = false; S.captureCaseId = null; S.duplicateAllowed = false;
      $('#overlay-root').innerHTML = ''; S.overlay = null;
      toast(`已保存 ${savedCount} 张原图 · 本机私密草稿`);
      await refreshData();
      if (appended) {
        const data = await api('get_case',appended); S.case = data.case; render();
      } else if (S.page === 'library') {render();await search(false);}
      else if (['study','universe'].includes(S.page)) render();
      else { S.page = 'library'; render(); }
    } catch (error) {
      if (committed) toast(`案例已保存，列表暂时无法刷新。${error.message}`,true);
      else S.captureError = error.message;
    }
    finally {
      S.saving--;
      if (S.pending.length) renderCapture();
    }
  }
  function editCase() {
    S.editSession = {caseId:S.case.id};
    S.dirtyMetadata = false;
    S.editVersion = S.case.revision_version;
    const form = S.case.status==='shared' ? `<div id="metadata-form" class="capture-form"><label class="field-label">标题</label><input class="field" data-meta="title" value="${esc(S.case.title||'')}"><label class="field-label">案例描述</label><textarea class="field" data-meta="memory">${esc(S.case.memory||'')}</textarea><label class="field-label">关键词</label><input class="field" data-meta="keywords" value="${esc((S.case.keywords||[]).join('，'))}">${termPicker(S.case)}</div>` : metadataForm(S.case,'metadata-form');
    const body = `<div id="metadata-error" class="save-error"></div>${form}`;
    overlayHTML(dialog('编辑案例资料',body,`${S.case.status==='shared'?'<button class="btn ghost" data-action="reload-case">重新加载</button>':'<span class="micro">本机私密草稿</span>'}<button class="btn primary" data-action="save-metadata">保存资料</button>`),'metadata');
  }
  async function saveMetadata() {
    if (S.saving) return;
    const metadata = readMetadata($('#metadata-form'));
    S.saving++;
    const button = $('[data-action="save-metadata"]'); button.disabled = true; button.textContent = '正在保存…';
    try {
      const shared = S.case.status==='shared';
      const result = shared ? await api('revise_public_case',S.case.id,S.editVersion,{title:metadata.title,memory:metadata.memory,keywords:metadata.keywords,term_ids:metadata.topic_ids}) : await api('update_case',S.case.id,metadata);
      if (result.case) applyCaseUpdate(result.case);
      if(shared)S.sharedChanged=true;
      S.dirtyMetadata = false; closeOverlay(true); render(); toast('资料已保存');
      try{await refreshData();if(S.page==='library')await search(false);render();}catch(e){toast('资料已保存，列表尚未刷新：'+e.message,true);}
    } catch (error) { $('#metadata-error').textContent = error.message; }
    finally { S.saving--; if (S.overlay === 'metadata') { button.disabled = false; button.textContent = '保存资料'; } }
  }
  async function reloadCase() {
    const id=S.case.id, pane=S.studyPane, index=S.imageIndex;
    if(!S.actionContext&&S.overlay&&!closeOverlay())return;
    if(S.actionContext){
      const context=S.actionContext, session=S.editSession, seq=S.caseSeq;
      const current=()=>S.overlay==='metadata'&&S.actionContext===context&&S.editSession===session&&S.caseSeq===seq&&S.case?.id===id;
      if(!current())return;
      if(S.dirtyMetadata&&!window.confirm('资料尚未保存。放弃修改并重新加载？'))return;
      await api('refresh_shared');
      if(!current())return;
      const result=await api('get_case',id);
      if(!current())return;
      S.case=result.case;context.updated=S.case;editCase();return;
    }
    await api('refresh_shared');
    await refreshData();
    await openCase(id,false);
    S.sharedChanged=true;S.studyPane=pane;S.imageIndex=Math.min(index,(S.case.images?.length||1)-1);render();
  }
  async function saveComment() {
    const submitted=$('#public-comment')?.value, text=submitted?.trim();
    if(!text||S.saving)return;
    const caseId=S.case.id, draftKey='public-comment:'+caseId;
    const pending=S.commentRequests[caseId];
    if(!pending||pending.text!==text)S.commentRequests[caseId]={id:crypto.randomUUID(),text};
    const request=S.commentRequests[caseId];
    S.saving++;
    try {
      const result=await api('comment_public_case',caseId,text,request.id);
      delete S.commentRequests[caseId];
      if((S.draftText[draftKey]??submitted)===submitted)S.draftText[draftKey]='';
      S.case=result.case;S.sharedChanged=true;render();toast('公共留言已发表');
    } catch(e){toast(e.message,true);} finally{S.saving--;}
  }
  async function changeVisibility() {
    const c=S.case;if(!c)return;const hidden=!c.hidden,expected=c.visibility_version;
    if(cloudFor(c.id))return;
    if(!window.confirm(`${hidden?'下架':'恢复'}“${caseTitle(c)}”？${hidden?'原图、历史与留言会保留。':''}`)){closeOverlay(true);render();return;}
    const work=runCloud(c,'visibility',()=>api('set_public_visibility',c.id,expected,hidden));
    closeOverlay(true);render();return work;
  }
  async function saveNote() {
    const text = $('#case-note')?.value.trim();
    if (!text) { toast('先写下一句研究笔记。'); return; }
    if (S.saving) return;
    S.saving++;
    let committed = false;
    const button = $('[data-action="save-note"]'); button.disabled = true; button.textContent = '正在保存…';
    try {
      const result = await api('add_note',S.case.id,text);
      committed = true;
      S.draftText['case-note:' + S.case.id] = '';
      if (result.note) S.case.notes = [...notesOf(S.case),result.note];
      render(); toast('研究笔记已保存');
      await refreshData();
    } catch (error) { toast(committed ? `笔记已保存，列表暂时无法刷新。${error.message}` : error.message,true); button.disabled = false; button.textContent = '保存研究笔记'; }
    finally { S.saving--; }
  }
  function openOriginal(fromStudy = true, fromTrial = false) {
    const c = fromTrial ? S.trialCase : S.case;
    if (!c || !imageOf(c,S.imageIndex)) return;
    S.imageError = null;
    const index = S.imageIndex;
    S.original = {case:c,index,zoom:1,x:0,y:0,drag:null,fromStudy,fromTrial};
    renderOriginal();
  }
  function renderOriginal() {
    const original = S.original;
    const c = original.case;
    const image = imageOf(c,original.index);
    // Detach the covered original so it cannot outlive eviction from the cache.
    const background = S.page === 'study' ? $('.study-image') : S.page === 'trial' ? $('#trial-image-wrap') : null;
    if (background) background.innerHTML = '';
    const canBrowse = c.images.length > 1 && !original.fromTrial;
    const html = `<div class="overlay original-overlay"><section class="original-dialog" role="dialog" aria-modal="true" aria-label="原图速览"><div class="original-toolbar"><span class="image-name">${original.fromTrial&&!S.trialRecord?'当前阶段':esc(caseTitle(c))}${c.data_kind === 'test' ? ' · 测试样本' : ''} · ${c.status==='shared'?'公共案例':'私密'}</span><div class="button-group"><button class="btn ghost icon-button" data-action="zoom-out" aria-label="缩小">${icon('minus')}</button><span class="zoom-label">${Math.round(original.zoom * 100)}%</span><button class="btn ghost icon-button" data-action="zoom-in" aria-label="放大">${icon('plus')}</button><button class="btn small" data-action="zoom-fit">适应</button><button class="btn small" data-action="zoom-native">1:1</button>${caseAction(c,'edit','编辑',!(original.fromTrial&&!S.trialRecord)&&(c.status!=='shared'||S.boot.shared_status?.writable),original.fromTrial&&!S.trialRecord?'完成当前判断后可管理案例':'需要公共库写入权限')}${caseActions(c,original.fromTrial&&!S.trialRecord)}${!original.fromStudy && !original.fromTrial ? '<button class="btn primary small" data-action="quick-study">研究此案例</button>' : ''}<button class="btn ghost icon-button" data-action="close-original" aria-label="返回">${icon('close')}</button></div></div><div class="original-stage" id="original-stage">${imageUrl(image) ? (original.fromTrial?trialMarkup(image,'original-image'):`<img id="original-image" src="${esc(imageUrl(image))}" alt="${esc(image?.name || caseTitle(c))}" draggable="false">`) : `<div class="loading"><p>${esc(imageMessage(image))}</p>${S.imageError?.id === image?.id ? '<button class="btn" data-action="retry-image">重新读取原图</button>' : ''}</div>`}</div><div class="original-footer"><span>${original.index + 1} / ${c.images.length} · ${image?.width || ''}${image?.height ? ' × ' + image.height : ''}</span><span class="pan-hint">滚轮缩放 · 拖动平移 · Esc 返回</span><div class="button-group">${canBrowse ? `<button class="btn ghost small" data-action="original-prev" ${original.index <= 0 ? 'disabled' : ''}>上一张</button><button class="btn ghost small" data-action="original-next" ${original.index >= c.images.length - 1 ? 'disabled' : ''}>下一张</button>` : ''}</div></div></section></div>`;
    S.overlay = 'original'; $('#overlay-root').innerHTML = html;
    applyOriginalTransform();
    requestVisibleImage(); paintMask();
  }
  function applyOriginalTransform() {
    const image = $('#original-image');
    if (image && S.original) image.style.transform = `translate(${S.original.x}px,${S.original.y}px) scale(${S.original.zoom})`;
    const label = $('.zoom-label'); if (label && S.original) label.textContent = `${Math.round(S.original.zoom * 100)}%`;
  }
  function zoomOriginal(factor) {
    if (!S.original) return;
    S.original.zoom = Math.min(12,Math.max(.25,S.original.zoom * factor)); applyOriginalTransform();
  }
  function closeOriginal() {
    const original = S.original;
    if(original?.returnState){
      const back=original.returnState;
      S.case=back.case;S.page=back.page;S.imageIndex=back.imageIndex;
      S.returnPage=back.returnPage;S.returnScroll=back.returnScroll;
      S.original=back.original;S.overlay=null;$('#overlay-root').innerHTML='';
      if(S.original)renderOriginal();else render();
      $('#main').scrollTop=back.scroll;
      return;
    }
    S.imageIndex = original?.index || 0;
    S.original = null; S.overlay = null; $('#overlay-root').innerHTML = '';
    if (S.page === 'study' || S.page === 'trial') render();
  }
  async function chooseTrial() {
    if(S.saving)return;
    if((S.trialThought.trim()||Object.values(S.trialReview).some(Boolean))&&!window.confirm('当前试炼有未保存文字，确定更换？'))return;
    const result=await api('random_trial',S.scope);
    if(!result.case_id){toast('暂无可用试炼。先为案例设置前后截图或入场分界。');return;}
    S.trialThought='';S.trialReview={};
    await startTrial(result.case_id);
  }
  async function startTrial(id) {
    if ((S.trialThought.trim() || Object.values(S.trialReview).some(Boolean)) && !window.confirm('当前试炼还有未保存的文字。更换案例？')) return;
    const seq = ++S.caseSeq;
    const data = await api('get_case',id);
    if (seq !== S.caseSeq) return;
    closeOverlay(true);
    if(data.case.hidden) {toast('此案例已下架，不能开始试炼。',true);return;}
    if(!data.case.trial_setup) {openTrialSetup(data.case,true);return;}
    S.trialStep=0;S.trialReveal=0;
    S.trialCase = data.case; S.trialRecord = null; S.judgment = ''; S.trialThought = ''; S.trialReview = {}; S.marks = []; S.imageIndex = 0; S.marking = false;
    S.imageIndex=S.trialCase.images.findIndex(i=>i.id===S.trialCase.trial_setup.image_ids[0]);
    S.page = 'trial'; render(); $('#main').scrollTop = 0;
  }
  function renderMarks() {
    const layer = $('#trial-mark-layer'), image = $('#trial-image');
    if (!layer || !image || !image.complete) { if (image) image.onload = renderMarks; return; }
    const wrapRect = $('#trial-image-wrap').getBoundingClientRect(), imageRect = image.getBoundingClientRect();
    layer.innerHTML = S.marks.filter(mark => mark.image_id === imageOf(S.trialCase,S.imageIndex)?.id).map(mark => `<span class="price-mark" style="left:${imageRect.left - wrapRect.left + mark.x * imageRect.width}px;top:${imageRect.top - wrapRect.top + mark.y * imageRect.height}px"></span>`).join('');
  }
  function markPosition(event) {
    if (!S.marking || S.trialRecord) return;
    const image = $('#trial-image');
    if (!image || !image.complete) return;
    const rect = image.getBoundingClientRect();
    if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) return;
    S.marks.push({image_id:imageOf(S.trialCase,S.imageIndex)?.id,x:(event.clientX - rect.left) / rect.width,y:(event.clientY - rect.top) / rect.height}); renderMarks();
  }
  async function saveJudgment() {
    if (!S.judgment || S.saving || S.trialRecord) return;
    if (!imageUrl(imageOf(S.trialCase,S.imageIndex))) { toast('请等待原图读取完成，再记录判断。'); return; }
    if(S.trialCase.trial_setup?.mode==='mask'&&!$('#trial-image')?.complete) {toast('请等待遮挡图绘制完成。');return;}
    S.trialThought = $('#trial-thought')?.value || S.trialThought;
    const value = {judgment:S.judgment,depth:S.trialDepth,details:{thought:S.trialThought,marks:S.marks,source:'progressive-screenshot',presentation:S.trialCase.trial_setup,image_id:imageOf(S.trialCase,S.imageIndex)?.id}};
    S.saving++;
    let committed = false;
    const button = $('[data-action="save-judgment"]'); button.disabled = true; button.textContent = '正在保存…';
    try {
      const data = await api('save_trial',S.trialCase.id,value);
      S.trialRecord = data.trial || data.record;
      if (!S.trialRecord) throw new Error('未收到判断记录，请重新打开案例核对。');
      committed = true;
      S.marking = false; S.trialThought = '';
      render(); toast('判断已保存');
      await refreshData(); render();
    } catch (error) { toast(committed ? `判断已保存，记录列表暂时无法刷新。${error.message}` : error.message,true); button.disabled = false; button.textContent = '记录判断'; }
    finally { S.saving--; }
  }
  async function saveTrialReview() {
    if (S.saving || !S.trialRecord) return false;
    const parts = [['evidence','证据'],['invalidation','失效条件'],['reflection','后续推演']].filter(([key]) => S.trialReview[key]?.trim()).map(([key,label]) => `${label}：${S.trialReview[key].trim()}`);
    if (!parts.length) { toast('先写下研究内容。'); return false; }
    S.saving++;
    let committed = false;
    try {
      await api('add_note',S.trialCase.id,`[试炼事后研究 · ${S.trialRecord.id || ''} · ${date(S.trialRecord.created)}]\n${parts.join('\n')}`);
      committed = true;
      S.trialReview = {}; render(); toast('事后研究已保存');
      await refreshData(); return true;
    } catch (error) { toast(committed ? `事后研究已保存，列表暂时无法刷新。${error.message}` : error.message,true); return committed; }
    finally { S.saving--; }
  }
  async function finishTrial() {
    if (Object.values(S.trialReview).some(value => value.trim())) {
      const saved = await saveTrialReview(); if (!saved) return;
    }
    S.trialCase = null; S.trialRecord = null; S.judgment = ''; S.trialThought = ''; S.marks = []; S.trialReview = {};
    await refreshData(); render(); toast('本次试炼已记录');
  }
  async function selectTopic(id,enter = false) {
    if (id === 'root') return;
    const previous = $('#topic-note');
    if (previous?.dataset?.draft?.startsWith('topic-note:')) S.draftText[previous.dataset.draft] = previous.value;
    const seq = ++S.topicSeq;
    S.topicId = id;
    if (enter) { S.topicParent = id; S.atlasView={x:0,y:0,zoom:1}; }
    S.topicCases = []; S.topicLoading = true;
    render();
    try {
      const result = await api('search_cases','',{topic_id:id,scope:'public'});
      if (seq !== S.topicSeq || S.topicId !== id || S.page !== 'universe') return;
      const field = $('#topic-note');
      const key = 'topic-note:' + id;
      const currentField = field?.dataset?.draft === key;
      const focused = currentField && document.activeElement === field;
      const start = focused ? field.selectionStart : null;
      const end = focused ? field.selectionEnd : null;
      if (currentField) S.draftText[key] = field.value;
      S.topicCases = result.cases || []; S.topicLoading = false;
      render();
      if (focused) {
        const updated = $('#topic-note'); updated?.focus({preventScroll:true});
        updated?.setSelectionRange(start,end);
      }
    } catch (error) {
      if (seq !== S.topicSeq || S.topicId !== id || S.page !== 'universe') return;
      S.topicLoading = false; render(); toast(error.message,true);
    }
  }
  async function openTopic(id) {
    S.page = 'universe'; S.topicId = id;
    S.topicParent = S.topics.find(topic => topic.id === id)?.parent_id || null;
    await selectTopic(id,false);
  }
  async function saveTopicNote() {
    const field = $('#topic-note');
    const topicId = S.topicId;
    const text = field?.value.trim();
    if (!text || !topicId || field.dataset.draft !== 'topic-note:' + topicId) { toast('先写下个人研究。'); return; }
    if (S.saving) return;
    S.saving++;
    let committed = false;
    const button = $('[data-action="save-topic-note"]'); button.disabled = true; button.textContent = '正在保存…';
    try {
      await api('add_topic_note',topicId,text); committed = true; S.draftText['topic-note:' + topicId] = '';
      render(); toast('主题研究已保存');
      await refreshData();
    } catch (error) { toast(committed ? `主题研究已保存，列表暂时无法刷新。${error.message}` : error.message,true); button.disabled = false; button.textContent = '保存记录'; }
    finally { S.saving--; }
  }
  function backupDialog() {
    overlayHTML(dialog('备份与恢复',`<div class="save-error" id="backup-error"></div><div class="backup-options"><section class="backup-option"><h3>导出私密备份</h3><p>保存本机私密案例、原图及原有研究和判断。账号学习记录单独备份。</p><button class="btn primary" data-action="export-backup">导出备份</button></section><section class="backup-option"><h3>恢复案例资料</h3><p>从成长空间备份恢复。不会覆盖现有交易记录。</p><button class="btn" data-action="restore-backup">选择备份</button></section></div>${S.boot.shared_status?.connected?'<div class="rule"></div><h3>账号个人学习</h3><p class="micro">加密备份仅可在本机同一 Windows 用户下、登录同一 Google 账号后恢复。</p><div class="button-group"><button class="btn small" data-action="export-learning">备份个人学习</button><button class="btn small" data-action="restore-learning">恢复个人学习</button></div>':''}<div id="backup-result" class="micro" style="margin-top:16px"></div>`,null),'backup');
  }
  async function backupAction(restore) {
    if (S.saving) return;
    S.saving++;
    $$('[data-action="export-backup"],[data-action="restore-backup"]').forEach(button => { button.disabled = true; });
    try {
      const result = await api(restore ? 'restore_backup' : 'export_backup');
      if (result.cancelled || result.canceled) return;
      const restored = result.cases_restored ?? result.count ?? result.cases?.length ?? result.result?.cases;
      $('#backup-result').textContent = restore ? (restored === undefined ? '恢复完成。' : `恢复完成 · ${restored} 个案例`) : '备份已保存到所选位置。';
      const warnings = result.result?.warnings || result.warnings || [];
      const notice = warnings.length ? `已单独保留 ${warnings.length} 个案例的异常试炼设置，请检查相关案例。原图和研究记录已${restore ? '恢复' : '备份'}。` : '';
      $('#backup-result').className = warnings.length ? 'alert-line' : 'micro';
      if (notice) $('#backup-result').textContent += ' ' + notice;
      if(restore)S.scope='private';
      await refreshData(); render(); toast(notice || (restore ? '案例资料已恢复' : '备份已保存'));
    } catch (error) { $('#backup-error').textContent = error.message; }
    finally { S.saving--; $$('[data-action="export-backup"],[data-action="restore-backup"]').forEach(button => { button.disabled = false; }); }
  }
  async function cloudAction(method) {
    if(S.saving) return;
    if(cloudPending()&&['connect_google','disconnect_google'].includes(method)){toast('云端操作尚未完成，请稍后切换或断开账号。');return;}
    S.saving++;
    if(method==='connect_google')$$('[data-action="connect-google"]').forEach(button=>{button.disabled=true;button.textContent='等待浏览器授权…';});
    try {
      if(method==='refresh_shared')clearThumbnails();
      const result=await api(method);
      if(result.cancelled)return;
      if(['disconnect_google','connect_google'].includes(method)) {clearThumbnails();cancelSearch();S.caseSeq++;originalCache.clear();originalCacheBytes=0;imageWanted=null;S.case=null;S.trialCase=null;S.trialRecord=null;S.original=null;S.draftText={};S.commentRequests={};S.actionContext=null;S.publishedCaseId=null;S.trials=[];S.records=[];S.topicCases=[];S.topicId=null;S.topicSeq++;S.page='library';closeOverlay(true);}
      await refreshData();
      if(method==='refresh_shared'&&S.page==='study'&&S.case?.status==='shared') {
        try{S.case=(await api('get_case',S.case.id)).case;}catch(e){S.case=null;S.page='library';toast(e.message,true);}
        S.sharedChanged=true;
      }
      if(S.page==='library'){render();await search(false);}else render();
      if(result.refresh_error){toast('账号已连接，公共案例尚未刷新：'+result.refresh_error,true);return;}
      toast(method==='refresh_shared'?'公共案例已刷新':method==='connect_google'?'Google 账号已连接':'已断开连接');
    } catch(e){toast(e.message,true);try{await refreshData();if(!S.boot.shared_status?.cached&&S.scope==='public'){cancelSearch();S.caseSeq++;S.case=null;S.trialCase=null;S.original=null;S.topicCases=[];S.page='library';clearThumbnails();originalCache.clear();originalCacheBytes=0;closeOverlay(true);render();}}catch(_){} }finally{S.saving--;if(method==='connect_google')$$('[data-action="connect-google"]').forEach(button=>{button.disabled=false;const a=S.boot.shared_status;button.textContent=a?.connected?(a.reconnect_required?'重新授权':'切换账号'):'连接 Google 账号';});}
  }
  function publishPreview() {
    const c=S.case;
    overlayHTML(dialog('提交公共案例',`<p>${esc(caseTitle(c))}</p><div class="memory">${esc(c.memory||'')}</div><p class="micro">${esc([c.symbol,c.timeframe,c.market,...(c.keywords||[]),...(c.tags||[])].filter(Boolean).join(' · '))}</p><p class="micro">将共享 ${c.images.length} 张原图、案例描述和标准术语。个人研究与判断留在本机。</p><div class="topic-list">${(c.topic_ids||[]).filter(id=>S.terms.some(t=>t.id===id)).map(id=>`<span class="tag">${esc(topicName(id))}</span>`).join('')}</div><div id="publish-result" class="save-error"></div>`,`<button class="btn" data-action="close-overlay">返回</button><button class="btn primary" data-action="publish-case">确认提交</button>`),'publish');
  }
  async function publishCase() {
    const c=S.case;if(!c||S.saving||cloudFor(c.id))return;
    const work=runCloud(c,'publish',()=>api('publish_case',c.id));
    closeOverlay(true);render();return work;
  }
  async function dispatch(action,element,event) {
    if (S.saving && !['zoom-in','zoom-out','zoom-fit','zoom-native'].includes(action)) return;
    switch (action) {
      case 'navigate': return navigate(element.dataset.page);
      case 'case-menu': {
        const host=element.closest('.case-menu-host'),menu=host.querySelector('.case-menu'),opening=menu.hidden;
        closeCaseMenus();
        menu.hidden=!opening;element.setAttribute('aria-expanded',String(opening));return;
      }
      case 'case-command': return caseCommand(element.dataset.command,element.dataset.id);
      case 'enter-pa-reference': return teamReferenceInput();
      case 'open-pa-reference': return viewTeamReference('open',$('#pa-reference-input').value.trim());
      case 'select-pa-reference': {const el=$('#pa-reference-value');el.focus();el.select();return;}
      case 'page-pa-reference': return viewTeamReference('open',$('#pa-reference-value').value,Number(element.dataset.index));
      case 'cloud-view': {
        const id=element.dataset.id,task=[...cloudTasks.values()].find(t=>t.publicId===id);
        if(S.overlay&&S.overlay!=='original'&&!closeOverlay())return;
        const back={case:S.case,page:S.page,imageIndex:S.imageIndex,returnPage:S.returnPage,returnScroll:S.returnScroll,scroll:$('#main').scrollTop,original:S.original?{...S.original}:null};
        const generation=securitySeq,seq=++S.caseSeq;
        if(task?.needsRefresh)await api('refresh_shared');
        if(generation!==securitySeq||seq!==S.caseSeq)return;
        await openCase(id,true);
        if(generation===securitySeq&&S.caseSeq===seq+1&&S.original?.case.id===id)S.original.returnState=back;
        return;
      }
      case 'view-published': {
        const id=S.publishedCaseId;closeOverlay(true);if(S.original)closeOriginal();S.scope='public';S.filters={};S.query='';await api('refresh_shared');await refreshData();await navigate('library');return openCase(id,true);
      }
      case 'export-learning': case 'restore-learning': {if(S.saving)return;S.saving++;try{const result=await api('learning_backup',action==='restore-learning');if(!result.cancelled){$('#backup-result').textContent=action==='restore-learning'?`个人学习已恢复 · ${result.result.restored} 条新增${result.result.isolated_unreadable?' · 原异常记录已单独保留':''}`:'个人学习加密备份已保存';await refreshData();}}catch(e){$('#backup-error').textContent=e.message;}finally{S.saving--;}return;}
      case 'set-scope': S.scope=element.dataset.scope;S.filters={};S.query='';cancelSearch();S.page='library';render();return search(false);
      case 'connect-google': if(!canLeaveDraft()){toast('先保存当前图片或研究文字，再连接账号。');return;}return cloudAction('connect_google');
      case 'disconnect-google': if(!canLeaveDraft()||!window.confirm('断开当前 Google 账号？'))return;return cloudAction('disconnect_google');
      case 'refresh-shared': return cloudAction('refresh_shared');
      case 'publish-preview': return publishPreview();
      case 'publish-case': return publishCase();
      case 'mark-studied': await api('mark_studied',S.case.id);toast('已记录本次研究');await refreshData();return;
      case 'retry-boot': return boot();
      case 'search-now': S.query = $('#search-input')?.value.trim() || ''; if (S.page !== 'library') { S.page = 'library'; render(); } return search();
      case 'load-more': return search(true,true);
      case 'toggle-filters': S.filterOpen = !S.filterOpen; render(); break;
      case 'clear-filters': S.filters = {symbol:'',timeframe:'',market:'',data_kind:''}; render(); return search(false);
      case 'reset-search': S.query = ''; S.filters = {symbol:'',timeframe:'',market:'',data_kind:''}; render(); return search(false);
      case 'quick-open': return openCase(element.dataset.id,true);
      case 'study-open': return openCase(element.dataset.id,false);
      case 'study-back': return backToSearch();
      case 'study-pane': S.studyPane = element.dataset.pane; render(); break;
      case 'case-image': S.imageIndex = Number(element.dataset.index); render(); break;
      case 'import': return importFiles();
      case 'paste': return pasteNative();
      case 'append-images': S.captureCaseId = S.case.id; S.captureMetadata = {}; await importFiles(); if (!S.pending.length) S.captureCaseId = null; return;
      case 'save-capture': return saveCapture(true);
      case 'save-draft': return saveCapture(false);
      case 'capture-separate': S.captureGroup = false; break;
      case 'close-overlay': return closeOverlay();
      case 'edit-case': return editCase();
      case 'save-metadata': return saveMetadata();
      case 'save-note': return saveNote();
      case 'save-comment': return saveComment();
      case 'visibility-case': return changeVisibility();
      case 'reload-case': return reloadCase();
      case 'original': return openOriginal(true,false);
      case 'trial-original': return openOriginal(false,true);
      case 'close-original': return closeOriginal();
      case 'zoom-in': return zoomOriginal(1.25);
      case 'zoom-out': return zoomOriginal(.8);
      case 'zoom-fit': S.original.zoom = 1; S.original.x = 0; S.original.y = 0; return applyOriginalTransform();
      case 'zoom-native': {
        const image = $('#original-image');
        if (image?.width && image.naturalWidth) { S.original.zoom = image.naturalWidth / image.width; S.original.x = 0; S.original.y = 0; applyOriginalTransform(); }
        break;
      }
      case 'original-prev': case 'original-next': {
        if (!S.original || S.original.fromTrial) return;
        S.original.index = Math.max(0,Math.min(S.original.case.images.length - 1,S.original.index + (action === 'original-next' ? 1 : -1)));
        S.original.zoom = 1; S.original.x = 0; S.original.y = 0;
        return renderOriginal();
      }
      case 'retry-image': S.imageError = null; if (S.original) renderOriginal(); else render(); return;
      case 'quick-study': { const id = S.original.case.id; closeOriginal(); return openCase(id,false); }
      case 'choose-trial': return chooseTrial();
      case 'trial-next': return revealNext();
      case 'configure-trial': return openTrialSetup(S.case);
      case 'save-trial-setup': return saveTrialSetup();
      case 'setup-add-step': {const id=S.setupCase.images.find(i=>!S.setupDraft.image_ids.includes(i.id))?.id;if(id){S.setupDraft.image_ids.push(id);S.dirtyMetadata=true;renderTrialSetup();}return;}
      case 'start-trial': return startTrial(element.dataset.id);
      case 'trial-depth': S.trialDepth = element.dataset.depth; render(); break;
      case 'judgment': S.judgment = element.dataset.value; render(); break;
      case 'toggle-mark': if (S.trialRecord) { toast('判断位置已随原判断保存。'); return; } S.marking = !S.marking; render(); break;
      case 'save-judgment': return saveJudgment();
      case 'save-trial-review': return saveTrialReview();
      case 'finish-trial': return finishTrial();
      case 'trial-image': return; // Reveal only through the explicit next-stage action.
      case 'legacy-trial-image': if (!S.trialRecord) return; S.imageIndex = Number(element.dataset.index); render(); break;
      case 'select-topic': return selectTopic(element.dataset.id,false);
      case 'universe-enter': return selectTopic(element.dataset.id,true);
      case 'atlas-in': return atlasZoom(1.2);
      case 'atlas-out': return atlasZoom(1/1.2);
      case 'atlas-reset': S.atlasView={x:0,y:0,zoom:1}; return paintAtlas();
      case 'universe-back': S.topicParent=S.topics.find(t=>t.id===S.topicParent)?.parent_id||null; S.topicId=null; S.topicCases=[]; S.atlasView={x:0,y:0,zoom:1}; return render();
      case 'universe-root': S.atlasView={x:0,y:0,zoom:1}; S.topicSeq++; S.topicParent = null; S.topicId = null; S.topicCases = []; S.topicLoading = false; render(); break;
      case 'open-topic': return openTopic(element.dataset.id);
      case 'save-topic-note': return saveTopicNote();
      case 'backup': return backupDialog();
      case 'export-backup': return backupAction(false);
      case 'restore-backup': return backupAction(true);
      case 'return-chart': return api('return_chart');
      case 'compare': return api('compare_case',S.case.id);
      case 'shape-similar': return api('find_similar',S.case.id);
      default: break;
    }
  }
  document.addEventListener('click', event => {
    const element = event.target.closest('[data-action]');
    if(element?.dataset.action!=='case-menu')closeCaseMenus();
    if (element) { event.preventDefault(); if(['case-menu','case-command'].includes(element.dataset.action))event.stopPropagation(); dispatch(element.dataset.action,element,event).catch(error => toast(error.message,true)); }
    else if(event.target.closest('#setup-chart')){const rect=$('#setup-image').getBoundingClientRect();S.setupDraft.cutoff=Math.min(.95,Math.max(.05,(event.clientX-rect.left)/rect.width));$('#setup-line').style.left=(S.setupDraft.cutoff*100)+'%';$('#setup-cutoff').value=Math.round(S.setupDraft.cutoff*100);$('#cutoff-value').textContent=Math.round(S.setupDraft.cutoff*100)+'%';S.dirtyMetadata=true;}
    else if (event.target.closest('#trial-image-wrap')) markPosition(event);
  });
  document.addEventListener('input', event => {
    const target = event.target;
    if (target.hasAttribute('data-term-search')) {const q=target.value.toLowerCase().replace(/\s/g,'');$$('[data-term-option]',target.parentElement).forEach(n=>{n.hidden=!n.dataset.match.replace(/\s/g,'').includes(q);});}
    if (target.id === 'search-input') { S.query = target.value; if(!event.isComposing&&!S.composing)scheduleSearch(); }
    if (target.dataset.filter) { S.filters[target.dataset.filter] = target.value; scheduleSearch(); }
    if (target.dataset.draft) S.draftText[target.dataset.draft] = target.value;
    if(target.id==='setup-cutoff'){S.setupDraft.cutoff=Number(target.value)/100;$('#setup-line').style.left=target.value+'%';$('#cutoff-value').textContent=target.value+'%';S.dirtyMetadata=true;}
    if (target.id === 'trial-thought') S.trialThought = target.value;
    if (target.dataset.review) S.trialReview[target.dataset.review] = target.value;
    if (target.closest('#metadata-form')) S.dirtyMetadata = true;
  });
  document.addEventListener('change', event => {
    if(event.target.id==='setup-mode'){const d=S.setupDraft;d.mode=event.target.value;d.image_ids=S.setupCase.images.slice(0,d.mode==='mask'?1:2).map(i=>i.id);d.cutoff=d.cutoff||.6;S.dirtyMetadata=true;renderTrialSetup();}
    if(event.target.dataset.setupStep!==undefined){S.setupDraft.image_ids[Number(event.target.dataset.setupStep)]=event.target.value;S.dirtyMetadata=true;if(S.setupDraft.mode==='mask')renderTrialSetup();}
    if (event.target.dataset.filter) { S.filters[event.target.dataset.filter] = event.target.value; search(false); }
    if (event.target.name === 'capture-grouping') S.captureGroup = !!$('#capture-group')?.checked;
    if (event.target.id === 'capture-duplicate') S.duplicateAllowed = event.target.checked;
    if (event.target.closest('#metadata-form')) S.dirtyMetadata = true;
  });
  document.addEventListener('compositionstart', event => {if(event.target.id==='search-input'){S.composing=true;cancelSearch();}});
  document.addEventListener('compositionend', event => {if(event.target.id==='search-input'){S.composing=false;S.query=event.target.value;scheduleSearch();}});
  document.addEventListener('keydown', event => {
    if(event.isComposing || event.keyCode===229 || S.composing)return;
    if (event.key === 'Escape') {
      if($$('.case-menu').some(n=>!n.hidden)){closeCaseMenus();event.preventDefault();return;}
      event.preventDefault();
      if (S.overlay === 'original') closeOriginal(); else if (S.overlay) closeOverlay(); else if (S.page === 'study') backToSearch();
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
      event.preventDefault();
      if (S.overlay) return;
      if (S.page === 'library') $('#search-input')?.focus();
      else navigate('library').then(() => $('#search-input')?.focus());
    }
    if (event.key === 'Enter' && event.target.id==='search-input') {
      event.preventDefault(); S.query = event.target.value.trim(); cancelSearch(); search(false);
    }
    if (event.key === 'Enter' && event.target.matches('.drop-box,[role="button"]')) {
      const element = event.target.closest('[data-action]'); if (element) dispatch(element.dataset.action,element,event).catch(error => toast(error.message,true));
    }
  });
  document.addEventListener('paste', event => {
    const files = Array.from(event.clipboardData?.items || []).filter(item => item.kind === 'file' && item.type.startsWith('image/')).map(item => item.getAsFile()).filter(Boolean);
    if (!files.length) return;
    event.preventDefault();
    if (S.saving) { toast('正在保存，请稍后再粘贴。'); return; }
    if (S.overlay && !['capture'].includes(S.overlay)) { toast('先关闭当前窗口，再收录截图。'); return; }
    stageFiles(files).catch(error => toast(error.message,true));
  });
  let dragDepth = 0;
  document.addEventListener('dragenter', event => {
    if (!Array.from(event.dataTransfer?.types || []).includes('Files')) return;
    event.preventDefault(); dragDepth++; $('#drop-cover').hidden = false;
  });
  document.addEventListener('dragover', event => { if (Array.from(event.dataTransfer?.types || []).includes('Files')) { event.preventDefault(); event.dataTransfer.dropEffect = 'copy'; } });
  document.addEventListener('dragleave', event => { event.preventDefault(); dragDepth = Math.max(0,dragDepth - 1); if (!dragDepth) $('#drop-cover').hidden = true; });
  document.addEventListener('drop', event => {
    event.preventDefault(); dragDepth = 0; $('#drop-cover').hidden = true;
    if (S.saving || (S.overlay && S.overlay !== 'capture')) { toast('先完成当前操作，再收录截图。'); return; }
    stageFiles(event.dataTransfer?.files || []).catch(error => toast(error.message,true));
  });
  document.addEventListener('wheel', event => {
    if(event.target.closest('#atlas-map')) { event.preventDefault(); return atlasZoom(event.deltaY<0?1.08:1/1.08); }
    if (!event.target.closest('#original-stage') || !S.original) return;
    event.preventDefault(); zoomOriginal(event.deltaY < 0 ? 1.12 : 1 / 1.12);
  },{passive:false});
  document.addEventListener('pointerdown', event => {
    if(event.target.closest('#atlas-map')&&!event.target.closest('[data-action]')) { const svg=$('#atlas-map'); svg.setPointerCapture(event.pointerId); S.atlasDrag={x:event.clientX,y:event.clientY,vx:S.atlasView.x,vy:S.atlasView.y,scale:1000/svg.getBoundingClientRect().width}; return; }
    if (!event.target.closest('#original-stage') || !S.original) return;
    const stage = $('#original-stage'); stage.setPointerCapture(event.pointerId); stage.classList.add('dragging');
    S.original.drag = {x:event.clientX,y:event.clientY,startX:S.original.x,startY:S.original.y};
  });
  document.addEventListener('pointermove', event => {
    if(S.atlasDrag) { const d=S.atlasDrag; S.atlasView.x=Math.max(-900,Math.min(900,d.vx+(event.clientX-d.x)*d.scale)); S.atlasView.y=Math.max(-700,Math.min(700,d.vy+(event.clientY-d.y)*d.scale)); paintAtlas(); return; }
    const original = S.original;
    if (!original?.drag) return;
    original.x = original.drag.startX + event.clientX - original.drag.x;
    original.y = original.drag.startY + event.clientY - original.drag.y; applyOriginalTransform();
  });
  document.addEventListener('pointerup', () => { S.atlasDrag=null; if (S.original) S.original.drag = null; $('#original-stage')?.classList.remove('dragging'); });
  document.addEventListener('pointercancel', () => { S.atlasDrag=null; if (S.original) S.original.drag = null; });
  window.addEventListener('resize', () => { if (S.page === 'trial') renderMarks(); });
  navigation();
  const bridgeTimeout = setTimeout(() => {
    if (!S.ready && !S.bootFailed) $('#main').innerHTML = '<div class="failure-screen"><h1>尚未连接成长空间</h1><p>请从 Aplus 的「成长空间」入口打开。</p><button class="btn" data-action="retry-boot">重试连接</button></div>';
  },12000);
  bridgeReady.then(() => clearTimeout(bridgeTimeout));
  boot();
  setInterval(pollSecurity,1000);
  document.addEventListener('visibilitychange',pollSecurity);
})();
