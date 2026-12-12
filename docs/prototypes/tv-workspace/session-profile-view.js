(() => {
  const model=AplusSessionProfile, volume=AplusVolumeProfile;
  let advancedCache=null;
  const colors={up:'#2dafa4',down:'#e17479',poc:'#e7b562',area:'#8797c1'};

  function line(ctx,x1,y1,x2,y2,color) {
    ctx.strokeStyle=color;
    ctx.beginPath();ctx.moveTo(x1,y1);ctx.lineTo(x2,y2);ctx.stroke();
  }

  function levelRect(view,level) {
    const a=view.y(level.low), b=view.y(level.high);
    return [a===b ? a-2 : Math.min(a,b),Math.max(1,Math.abs(a-b)||4)];
  }

  function levelsGuide(ctx,view,profile,left,right,guides={}) {
    ctx.save();
    ctx.setLineDash([2,3]);
    if(guides.high!==false)line(ctx,left,view.y(profile.vah),right,view.y(profile.vah),colors.area);
    if(guides.low!==false)line(ctx,left,view.y(profile.val),right,view.y(profile.val),colors.area);
    ctx.setLineDash([]);
    if(guides.poc!==false)line(ctx,left,view.y(profile.poc),right,view.y(profile.poc),colors.poc);
    ctx.restore();
  }

  function drawSessionVolume(ctx,view,profile,left,right,mode,guides) {
    const value = row => mode==='delta' ? Math.abs(row.up-row.down) : row.total;
    const max = Math.max(...profile.levels.map(value));
    if (!max) {levelsGuide(ctx,view,profile,left,right,guides);return;}
    profile.levels.forEach((level,index)=>{
      const [top,height]=levelRect(view,level);
      const width=value(level)/max*(right-left);
      ctx.globalAlpha = index>=profile.first && index<=profile.last ? .65 : .32;
      ctx.fillStyle=mode==='delta' && level.down>level.up ? colors.down : colors.up;
      if (mode==='split') {
        const down=level.down/max*(right-left);
        ctx.fillRect(right-width,top,width-down,height);
        ctx.fillStyle=colors.down;
        ctx.fillRect(right-down,top,down,height);
      } else ctx.fillRect(right-width,top,width,height);
    });
    ctx.globalAlpha=1;
    levelsGuide(ctx,view,profile,left,right,guides);
  }

  function drawTpo(ctx,view,profile,left,right,style='both',guides={}) {
    const count=Math.max(...profile.levels.map(row=>row.blocks.size));
    const cell=Math.min(12,(right-left-5)/count);
    if (!(cell>0)) return;
    ctx.font='10px Consolas, monospace';
    ctx.textAlign='center';
    profile.levels.forEach((level,index)=>{
      const [top,height]=levelRect(view,level);
      const active=index>=profile.first && index<=profile.last;
      let x=left+4;
      for (const block of level.blocks) {
        ctx.fillStyle=active ? '#6173ad88' : '#4f587c66';
        const fits=cell>=8&&height>=11;
        if(style!=='letters'||!fits)ctx.fillRect(x,top,Math.max(1,cell-1),Math.max(1,height-1));
        if(style!=='blocks'&&fits){
          ctx.fillStyle='#e1e7f8';
          ctx.fillText(model.letters[block%model.letters.length],x+cell/2,top+height/2+3);
        }
        x+=cell;
      }
    });
    levelsGuide(ctx,view,profile,left,right,guides);
    if (guides.ib!==false && Number.isFinite(profile.firstLow)) {
      line(ctx,left+1,view.y(profile.firstLow),left+1,view.y(profile.firstHigh),'#a9b5df');
    }
  }

  function drawFootprint(ctx,view,profile,center,digits,sourceSize) {
    const half=view.candleWidth*.42;
    const peak=profile.levels[profile.peak].total;
    ctx.font='10px Consolas, monospace';
    profile.levels.forEach((level,index)=>{
      if (!level.total) return;
      const [top,height]=levelRect(view,level);
      const inArea=index>=profile.first && index<=profile.last;
      const downWidth=level.down/peak*half, upWidth=level.up/peak*half;
      ctx.globalAlpha=inArea ? .67 : .38;
      ctx.fillStyle=colors.down;
      ctx.fillRect(center-downWidth,top,downWidth,height);
      ctx.fillStyle=colors.up;
      ctx.fillRect(center,top,upWidth,height);
      ctx.globalAlpha=1;
      if (height>=11 && half>=18) {
        ctx.fillStyle='#e1e7f8';
        ctx.textAlign='right';
        if (level.down)ctx.fillText(digits(level.down),center-3,top+height/2+3,half-3);
        ctx.textAlign='left';
        if (level.up)ctx.fillText(digits(level.up),center+3,top+height/2+3,half-3);
      }
      if (level.upImbalance)line(ctx,center+half,top,center+half,top+height,colors.up);
      if (level.downImbalance)line(ctx,center-half,top,center-half,top+height,colors.down);
      if (index===profile.peak)line(ctx,center-half,top+height/2,center+half,top+height/2,colors.poc);
    });
    if (half>=18) {
      ctx.textAlign='center';
      ctx.fillStyle=colors.area;
      ctx.fillText('Δ '+digits(profile.delta)+' · '+sourceSize+'分',center,view.y(profile.levels.at(-1).high)-5,half*2);
    }
  }

  function drawStacks(ctx,view,stacks,center) {
    const half=view.candleWidth*.46, width=Math.min(6,half,Math.max(1,half*.35));
    for (const stack of stacks) {
      const [top,height]=levelRect(view,stack);
      const up=stack.side==='up';
      ctx.fillStyle=up ? '#35dac7' : '#ff838d';
      ctx.fillRect(up ? center+half-width : center-half,top,width,height);
    }
  }

  window.aplusDrawSessionStudies = (ctx,view,options) => {
    const {settings,rows,unit,latest,clock,replayAt,source}=options;
    const config=settings.session_profile || {};
    const inspector=window.AplusProfileInspector;inspector?.clear();
    const advanced=config.advanced;
    const showVolume=settings.indicators_visible!==false && config.volume;
    const showTpo=settings.indicators_visible!==false && config.tpo;
    const showFootprint=settings.chart_type==='footprint';
    // Only legacy/footprint consumers need the uncached minute index. The advanced chart
    // reads the complete sources from options and indexes them once per data revision.
    const {series,history}=advanced?.enabled===true&&!showFootprint ? {} : options;
    if (!showVolume && !showTpo && !showFootprint) return;
    const names=[showVolume && '会话量分布',showTpo && 'TPO',showFootprint && '成交量足迹'].filter(Boolean).join(' / ');
    const size=Number(/^m(1|5|15|30|60)$/.exec(unit)?.[1]);
    const sessions=clock?.sessions;
    const notice=text=>{
      ctx.save();ctx.fillStyle='#b3bdcd';ctx.font='11px Segoe UI';ctx.textAlign='left';
      ctx.fillText(names+' · '+text,view.left+4,view.height-view.bottom+13,Math.max(1,view.plotWidth-8));
      ctx.restore();
    };
    if(showFootprint && window.aplusOfficialFootprint?.available()){
      window.aplusOfficialFootprint.draw(ctx,view,options,notice);
      return;
    }
    if (!sessions?.length || !/^腾讯/.test(source || '')) {
      inspector?.error('此图格没有已核对的 A 股腾讯分钟行情。');
      notice('需要 A 股腾讯分钟行情');
      return;
    }
    if (!size) {inspector?.error('请选择有来源的分钟周期');notice('请选择分钟周期');return;}
    const cutoff=model.cutoffMinute(Date.now(),replayAt,sessions);
    const replayEnd=volume.minuteStamp(rows[latest]?.date);
    const candidates=model.sources(series,history,replayAt && Number.isFinite(replayEnd)
      ? Math.min(cutoff,replayEnd) : replayAt ? cutoff : Infinity);
    const bins=Number(config.bins)||24, area=Number(config.area)||70;
    const finest=new Set();
    let gaps=false, forming=false, missingTpo=false, footprintCount=0;
    const plotRight=view.width-view.right;
    ctx.save();
    ctx.beginPath();ctx.rect(view.left,view.top,view.plotWidth,view.plotHeight);ctx.clip();
    let advancedNote='';
    if ((showVolume||showTpo)&&advanced?.enabled===true) {
      try {
        const cfg=AplusCustomProfiles.config(advanced,sessions,size,Number(advanced.block)||30);
        // A linked follower may have no visible bar yet; never reuse its prior live bounds.
        const linked=typeof linkedReplayCutoff!=='undefined'?linkedReplayCutoff:null;
        const rawReplay=linked||replayAt;
        let asOf=cutoff;
        if(rawReplay){
          const val=String(rawReplay);
          const label=/^\d{4}-\d{2}-\d{2}$/.test(val)?val:
            /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?$/.test(val)?val.slice(0,16):'';
          if(!label)throw Error('无法核对该回放时刻，不显示分布');
          asOf=model.cutoffMinute(Date.now(),label,sessions);
        }
        const tick=typeof chartBoot!=='undefined'?chartBoot.priceStep:null;
        advancedCache??=AplusCustomProfiles.calculationCache();
        const groups=advancedCache({rows,history:options.history,series:options.series,latest,size,unit,asOf,cfg,sessions,bins,area,tick,
          calendar:clock?.days,identity:typeof chartBoot!=='undefined'?[chartBoot.identity,chartBoot.sessionToken]:null,
          begin:view.begin,end:view.end});
        let zeroCount=0,rendered=0;
        for(const entry of groups){
          const group=entry.group;
          let note='已见 '+group.days.size+' 个交易日，区间分钟柱 '+group.observed+' / '+group.expected;
          if(group.multi)note+='；多日仅统计已载入日，不推断缺日';
          if(group.forming)note+='；进行中';
          if(group.missing)note+='；分钟有缺口';
          if(group.calDays.length)note+='；已确认开市但无样本：'+group.calDays.join('、');
          try{
            if(entry.error)throw Error(entry.error);
            const data=entry.value;
            gaps||=group.missing||data.bad>0;forming||=group.forming;zeroCount+=data.zero;
            if(data.empty){note+='；没有可确认的正量价格访问';inspector?.add({label:group.label,note,value:data});continue;}
            data.source.forEach(x=>finest.add(x));note+='；实际使用 '+data.source.join('/')+' 分钟 OHLCV';
            inspector?.add({label:group.label,note,value:data});
            const left=Math.max(view.left,view.xGlobal(entry.first)-view.candleWidth/2);
            const right=Math.min(plotRight,view.xGlobal(entry.last)+view.candleWidth/2);
            if(right-left<9)continue;
            if(showVolume)drawSessionVolume(ctx,view,data.vp,right-Math.min(170,(right-left)*.42),right,config.mode,cfg.guides);
            if(showTpo)drawTpo(ctx,view,data.tpo,left,left+Math.min(215,(right-left)*(showVolume?.52:.85)),cfg.style,cfg.guides);
            rendered++;
          }catch(e){gaps=true;inspector?.add({label:group.label,note:note+'；'+e.message});advancedNote=e.message;}
        }
        if(!advancedNote)advancedNote='高级会话 '+rendered+' 组'+(zeroCount?' · '+zeroCount+' 个零量分钟不计访问':'');
      }catch(e){inspector?.error(e.message);advancedNote=e.message;}
    } else if (showVolume || showTpo) {
      const groups=model.sessionGroups(rows,view.begin,view.end,latest,size,sessions,cutoff,config.split);
      for (const group of groups) {
        gaps ||= group.gaps;
        forming ||= group.forming;
        if (group.ambiguous) continue;
        const sample=model.bestFiner(group.rows,size,candidates,sessions[0][0]) || {rows:group.rows,size};
        const left=Math.max(view.left,view.xGlobal(group.first)-view.candleWidth/2);
        const right=Math.min(plotRight,view.xGlobal(group.last)+view.candleWidth/2);
        if (right-left<9) continue;
        finest.add(sample.size);
        if (showVolume) {
          const profile=sample.rows.some(row=>row.volumePartial) ? null
            : volume.estimateVolumeProfile(sample.rows,bins,area);
          if (profile)drawSessionVolume(ctx,view,profile,right-Math.min(170,(right-left)*.42),right,config.mode);
          else gaps=true;
        }
        if (showTpo) {
          const profile=model.tpo(sample.rows,sample.size,group.sessions,Number(config.block)||30,bins,area);
          if (profile)drawTpo(ctx,view,profile,left,left+Math.min(215,(right-left)*(showVolume ? .52 : .85)));
          else missingTpo=true;
        }
      }
    }
    const compact=view.candleWidth<18;
    const stackSize=showFootprint && config.stacked===true ? model.stackSize(config.stack_levels) : 0;
    if (showFootprint) {
      window.AplusEstimatedFootprint?.begin(view,options,cutoff);
      const digits=new Intl.NumberFormat('zh-CN',{notation:'compact',maximumFractionDigits:1}).format;
      view.rows.forEach((row,i)=>{
        const stamp=volume.minuteStamp(row.date);
        if (view.begin+i>latest || !(stamp<=cutoff) || model.sessionIndex(stamp,size,sessions)<0) return;
        const sample=model.bestFiner([row],size,candidates,sessions[0][0]);
        if (!sample) {gaps=true;return;}
        const profile=model.footprint(sample.rows,bins,area,(Number(config.imbalance)||300)/100);
        if (!profile) {gaps=true;return;}
        window.AplusEstimatedFootprint?.capture(row,sample,profile,config,stackSize);
        footprintCount++;
        finest.add(sample.size);
        const center=view.xGlobal(view.begin+i);
        if (!compact) drawFootprint(ctx,view,profile,center,digits,sample.size);
        if (stackSize) drawStacks(ctx,view,model.stackedImbalances(profile.levels,stackSize),center);
      });
      window.AplusEstimatedFootprint?.finish();
    }
    ctx.restore();
    const details=[...finest].sort((a,b)=>a-b).map(value=>value+'分').join('/');
    notice([advancedNote,details && details+'行情估算', gaps && '部分数据缺失', forming && '会话进行中',
      missingTpo && 'TPO 需要等于或短于区块的分钟行情',
      showFootprint && (!footprintCount ? '足迹缺少可核对的低周期数据' : compact ? '放大查看足迹' : '左跌量 / 右涨量'),
      stackSize && footprintCount && '本柱连续失衡 ≥'+stackSize+' 档'
    ].filter(Boolean).join(' · ') || '当前视图暂无已收盘样本');
  };
})();
