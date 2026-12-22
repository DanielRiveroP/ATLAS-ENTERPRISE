// Public business names only. Search results are evidence, never automatic HTTP destinations.
const presenceLabels={candidate:'Web candidata',social:'Solo redes encontradas',missing:'Web no localizada',
 pending:'Búsqueda pendiente',review:'Pendiente de contraste',none:'Sin web confirmado',yes:'Tiene web confirmado'};
function presence(id,market,settings){
 const found=market.search?.rows?.[id],manual=settings[id]?.web;
 if(manual==='yes'||manual==='none')return manual;
 if(found?.conflict)return 'review';
 if(market.sites[id]||found?.web||Object.hasOwn(DIRECTORY,id))return 'candidate';
 if(!found?.passes)return 'pending';
 if(found.passes<2)return 'review';
 return found.social?'social':'missing';
}
function resultFor(l,results){
 const label=normalize(l.name),out={},brand=label.replace(/ /g,'');
 const words=label.split(' ').filter(w=>w.length>=4&&!/^(tenerife|canarias|spain|teneriffa|islas|canary|islands|club|centro)$/.test(w));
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
  const place=normalize(host+' '+title+' '+snippet).replace(/ /g,'');
  const local=place.includes(normalize(l.island||'Tenerife').replace(/ /g,''))||((l.island||'Tenerife')==='Tenerife'&&place.includes('teneriffa'));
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
function domainOf(link){
 return new URL(link.url).hostname.replace(/^www\./,'');
}
function evidence(results,host){
 const pages=new Map();
 for(const item of results){
  try{
   const url=new URL(item.url);
   if(url.protocol!=='https:'||url.port||url.username||url.password||url.href.length>500||
      url.hostname.replace(/^www\./,'')!==host)continue;
   const text=String(item.content||'').slice(0,2000);
   if(!text.trim())continue;
   const path=url.origin+url.pathname;
   const {booking,prices,whatsapp}=inspect(text);
   pages.set(path,{url:path,booking,prices,contact:whatsapp||/contact|teléfono|whatsapp|e-mail/i.test(text),
    terms:/cancelaci[oó]n|cancellation|refund|reembolso/i.test(text)});
  }catch{}
 }
 return [...pages.values()].slice(0,5);
}
async function lookup(env,query,host){
 const res=await fetch('https://api.tavily.com/search',{method:'POST',redirect:'error',
  headers:{Authorization:'Bearer '+env.TAVILY_KEY,'Content-Type':'application/json'},
  signal:AbortSignal.timeout(10000),body:JSON.stringify({query,search_depth:'basic',auto_parameters:false,
   ...(host?{include_domains:[host]}:{}),max_results:8,include_answer:false,include_raw_content:false})});
 if(!res.ok)throw Error('HTTP '+res.status);
 const data=await res.json();
 if(!Array.isArray(data?.results))throw Error();
 return data.results;
}
async function discover(env,leads,date){
 const prior=await env.RADAR.get('web-search','json')||{};
 const month=date.slice(0,7),state={month,used:prior.month===month?prior.used:0,rows:prior.rows||{},status:'disabled',
  day:date,attempts:prior.day===date?prior.attempts:0};
 if(!env.TAVILY_KEY)return state;
 const now=Date.parse(date);
 if(prior.day!==date){
  const active=new Set(leads.map(l=>l.id));
  for(const [id,r] of Object.entries(state.rows)){
   if(!active.has(id)&&now-Date.parse(r.date||r.failed)>=90*86400000)delete state.rows[id];
  }
 }
 const queue=leads.filter(l=>{
  const r=state.rows[l.id];
  return r?.failed!==date&&(!r?.deep||now-Date.parse(r.date)>=28*86400000);
 }).sort((a,b)=>(state.rows[a.id]?.date||'').localeCompare(state.rows[b.id]?.date||''));
 const l=choose(queue,state);
 if(!l||state.attempts>=8||state.used+3>800){
  state.status=!l?'done':state.attempts>=8?'daily':'budget';
  return state;
 }
 state.used+=3;state.attempts++;
 state.status='running';
 await env.RADAR.put('web-search',JSON.stringify(state));
 const start=Date.now();
 const previous=state.rows[l.id]||{};
 try{
  const place=[l.town,l.island||'Tenerife'].filter(Boolean).join(' ');
  const a=await lookup(env,'"'+l.name.replace(/"/g,'')+'" '+place+' sitio web oficial');
  const b=await lookup(env,l.name+' '+l.activities.join(' ')+' '+place+' reservas contacto');
  const matches=[resultFor(l,a),resultFor(l,b)];
  const first=matches.find(m=>m.web)?.web;
  const host=directory(env)[l.id]||(first&&domainOf(first));
  const c=await lookup(env,host?place+(l.feed>=2?' carta menú mesas precios teléfono reservas':' reservar precios contacto política de cancelación'):
   l.name+' '+place+' '+l.activity+' official website Instagram',host);
  matches.push(resultFor(l,c));
  const links=matches.map(m=>m.web).filter(Boolean);
  const web=links.find(w=>w.exact)||links[0];
  const social=matches.find(m=>m.social)?.social;
  const target=host||(web&&domainOf(web));
  const pages=target?evidence([...c,...a,...b],target):[];
  const domains=new Set(links.map(domainOf));
  if(target)domains.add(target);
  if(previous.web)domains.add(domainOf(previous.web));
  const conflict=domains.size>1||!!(previous.web&&!web&&!host)||!(a.length+b.length+c.length);
  state.rows[l.id]={web,social,passes:3,date,deep:true,pages,conflict,
   domains:[...domains],matches:matches.slice(0,2).filter(m=>m.web&&domainOf(m.web)===target).length};
 }catch(e){
  state.rows[l.id]={...previous,failed:date};
  state.status=/^HTTP \d+$/.test(e.message)?e.message:'retry';
 }
 const delay=1100-(Date.now()-start);
 if(delay>0)await new Promise(resolve=>setTimeout(resolve,delay));
 await env.RADAR.put('web-search',JSON.stringify(state));
 return state;
}
function briefing(batch,settings,date){
 if(!batch?.market||!batch.leads?.length)return {text:'Buenas tardes. Todavía no tengo datos del registro para el informe de hoy.'};
 const {market,leads}=batch,search=market.search,rows=search?.rows||{};
 const done=leads.filter(l=>rows[l.id]?.deep);
 const today=done.filter(l=>rows[l.id].date===date);
 const count=k=>today.filter(l=>presence(l.id,market,settings)===k).length;
 const problems=leads.filter(l=>rows[l.id]?.failed===date).length;
 const focus=today.filter(l=>['none','missing','social'].includes(presence(l.id,market,settings))&&
  profitable({market:{params:inputs(l,market.sites[l.id],settings[l.id])}}))
  .sort((a,b)=>(b.review?.score??-1)-(a.review?.score??-1))[0];
 const status=batch.date!==date?'Últimos datos del '+batch.date+'. ':search?.status==='disabled'?'Falta activar el buscador. ':
  search?.status==='budget'?'Cuota mensual reservada. ':'';
 const added=leads.filter(l=>l.added===date).length;
 const summary=today.length?'Hoy revisé '+today.length+' empresas. '+count('candidate')+' con web candidata, '+count('social')+
  ' solo con redes localizadas, '+count('missing')+' sin web localizada y '+count('review')+' con dudas de identidad. '+
  (count('none')||count('yes')?'Confirmaste '+count('none')+' sin web y '+count('yes')+' con web. ':''):'Hoy aún no hay nuevas revisiones completas. ';
 return {leadId:focus?.id,text:'Buenas tardes. '+status+(added?'Incorporé '+added+' fichas de Canarias. ':'')+summary+(problems?problems+' pendientes por errores. ':'')+
  'En cartera, '+done.length+' de '+leads.length+' revisadas. '+(focus?'Revisaría '+focus.name.slice(0,45)+' en '+(focus.island||'Tenerife')+'.':'¿Quieres repasar el radar?')};
}
