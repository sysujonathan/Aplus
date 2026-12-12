const fs=require('fs'),vm=require('vm'),path=require('path'),c=vm.createContext({});
for(const f of ['chart-volume-profile','chart-session-profile'])vm.runInContext(fs.readFileSync(path.join(__dirname,'../docs/prototypes/tv-workspace/'+f+'.js'),'utf8'),c);
const result=JSON.parse(fs.readFileSync(0,'utf8')).map(p=>{
  const rows=p.rows.map(([date,open,high,low,close,volume])=>({date,open,high,low,close,volume}));
  const v=c.AplusSessionProfile.footprint(rows,p.bins,p.area,p.ratio/100),stack=new Set();
  if(p.stacks)for(const t of c.AplusSessionProfile.stackedImbalances(v.levels,p.stacks))
    for(let j=t.first;j<=t.last;j++)stack.add(t.side+j);
  return {...v,levels:v.levels.map((r,i)=>({...r,delta:r.up-r.down,poc:i===v.peak,va:i>=v.first&&i<=v.last,stackUp:stack.has('up'+i),stackDown:stack.has('down'+i)}))};
});process.stdout.write(JSON.stringify(result));
