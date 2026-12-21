// Public business names only. Search results are evidence, never automatic HTTP destinations.
const presenceLabels={candidate:'Web candidata',social:'Solo redes encontradas',missing:'Web no localizada',
 pending:'Búsqueda pendiente',review:'Pendiente de contraste',none:'Sin web confirmado',yes:'Tiene web confirmado'};
function presence(id,market,settings){
 const found=market.search?.rows?.[id],manual=settings[id]?.web;
 if(manual==='yes'||manual==='none')return manual;
 if(market.sites[id]||found?.web||Object.hasOwn(DIRECTORY,id))return 'candidate';
 if(!found?.passes)return 'pending';
 if(found.passes<2)return 'review';
 return found.social?'social':'missing';
}
function resultFor(l,results){
 const out={},brand=l.id.replace(/ /g,'');
 const words=l.id.split(' ').filter(w=>w.length>=4&&!/^(tenerife|canarias|spain|teneriffa|islas|canary|islands|club|centro)$/.test(w));
 for(const item of results){
  if(typeof item?.url!=='string'||item.url.length>600)continue;
  let u;try{u=new URL(item.url)}catch{continue}
  const host=u.hostname.replace(/^www\./,'');
  if(!['http:','https:'].includes(u.protocol)||u.username||u.password||u.port||
    !/^(?:[a-z0-9-]+\.)+[a-z]{2,}$/.test(host)||/\.(local|internal|test|invalid|lan|home|localhost|arpa)$/.test(host))continue;
  const social=/(^|\.)(facebook|instagram|tiktok|linkedin|youtube|x)\.com$/.test(host);
  if(/(^|\.)(tripadvisor|getyourguide|viator|civitatis|google|yelp|booking|paginasamarillas|expedia|tui|airbnb|canarias|hellocanaryislands|webtenerife|manawa|checkyeti|padi|wikipedia|mapquest|turismodecanarias|linktr|wa|goo|bit)\./.test(host))continue;
  const snippet=String(item.content||'').slice(0,1600);
  const title=normalize(String(item.title||'').slice(0,200)+ ' '+u.pathname).replace(/ /g,'');
  const domain=normalize(host.split('.').slice(0,-1).join(' ')).replace(/ /g,'');
  const local=/tenerife|teneriffa/i.test(host+title+snippet);
  const exact=brand.length>=5&&domain.includes(brand);
  if(!local||!(exact||brand.length>=4&&title.includes(brand)&&
    (social||words.some(w=>domain.includes(w)))))continue;
  const key=social?'social':'web';
  if(out[key]&&(!exact||out[key].exact))continue;
  const signals=inspect(snippet);
  out[key]={url:u.origin+u.pathname,exact,booking:signals.booking,prices:signals.prices};
 }
 return out;
}
async function discover(env,leads,date){
 const prior=await env.RADAR.get('web-search','json')||{};
 const month=date.slice(0,7),state={month,used:prior.month===month?prior.used:0,rows:prior.rows||{},status:'disabled'};
 if(!env.TAVILY_KEY)return state;
 const now=Date.parse(date);
 const queue=[];
 for(const l of leads){
  const r=state.rows[l.id]||{};
  if(Date.parse(r.retry)>now)continue;
  const stale=now-Date.parse(r.date)>=30*86400000;
  if(!stale&&(r.web||r.passes>=2))continue;
  queue.push({l,r,rank:stale?2:r.passes||0});
 }
 queue.sort((a,b)=>a.rank-b.rank);
 const work=queue.slice(0,Math.max(0,Math.min(8,800-state.used)));
 if(!work.length){state.status=queue.length?'budget':'done';return state}
 state.used+=work.length;
 state.status='running';
 // Reserve before sending requests. KV writes are spaced out by the serial calls and final delay.
 await env.RADAR.put('web-search',JSON.stringify(state));
 const start=Date.now();
 for(const {l,r,rank} of work){
  const second=rank===1;
  const query=second?l.name+' '+l.activities.join(' ')+' Tenerife reservas contacto':
   '"'+l.name.replace(/"/g,'')+'" Tenerife sitio web oficial';
  try{
   const res=await fetch('https://api.tavily.com/search',{method:'POST',redirect:'error',
    headers:{Authorization:'Bearer '+env.TAVILY_KEY,'Content-Type':'application/json'},
    signal:AbortSignal.timeout(10000),body:JSON.stringify({query,search_depth:'basic',auto_parameters:false,
     max_results:8,include_answer:false,include_raw_content:false})});
   if(!res.ok){state.status='HTTP '+res.status;break}
   const data=await res.json();
   if(!Array.isArray(data?.results))throw Error();
   const found=resultFor(l,data.results);
   state.rows[l.id]={...(second?{social:r.social}:{}),...found,passes:second?2:1,date};
  }catch{
   state.rows[l.id]={...r,retry:new Date(now+86400000).toISOString().slice(0,10)};
   state.status='retry';break;
  }
 }
 const delay=1100-(Date.now()-start);
 if(delay>0)await new Promise(resolve=>setTimeout(resolve,delay));
 await env.RADAR.put('web-search',JSON.stringify(state));
 return state;
}
