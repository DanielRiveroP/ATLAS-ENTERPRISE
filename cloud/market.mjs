// Public evidence only. Never fetch a location supplied by a lead, a client request or an LLM.
const INE='https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/2039?nult=13';
const DIRECTORY={
 'xplore tenerife':'www.xploretenerife.com',
 'blue bottom diving':'www.bluebottomdiving.es',
 'kayaking atlantis':'kayaking-tenerife.com',
 'aqua marina':'aqua-marina.com',
 'goodiving':'www.goodiving.com',
 'airsports tenerife paragliding':'www.airsportstenerife.com',
 'tenerfly':'www.tenerfly.com',
 'overfly tenerife':'overflytenerife.com',
 'click and quads':'www.clickandquads.com',
 'canary kayak tenerife':'canarykayaktenerife.com',
 'tenerife diving academy':'tenerifedivingacademy.com',
 'amarilla divers':'www.amarilladivers.com',
 'brisa paragliding tenerife':'paraglidingtenerifebrisa.com',
 'quad excursions tenerife':'quadexcursionstenerife.com',
 'trip tenerife':'www.triptenerife.com',
 'tenerife top paragliding':'tenerifetopparagliding.com',
 'somos paragliding tenerife':'somosparaglidingtenerife.com',
 'ocean dreams tenerife':'oceandreamstenerife.com',
 'patea tus montes senderismo y aventura':'pateatusmontes.com'
};
const PRODUCTS={
 revision:{title:'Revisión de reservas',price:300,hours:8,direct:20},
 pagina:{title:'Mejora de página',price:600,hours:18,direct:40},
 integracion:{title:'Integración de reservas',price:950,hours:30,direct:65},
 promocion:{title:'Campaña piloto',price:450,hours:12,direct:35}
};
const INTEREST={unknown:'sin validar',interview:'entrevista realizada',requested:'presupuesto solicitado',declined:'rechazo'};
const TOOLS={'Tourtify':'https://docs.tourtify.com/get-started/plans-and-billing',
 'FareHarbor':'https://fareharbor.com/solutions/tours/','Bókun':'https://www.bokun.io/pricing'};
const money=n=>Math.round(n*100)/100;
function economics(input){
 const {price,hours,rate,direct,sales,close}=input;
 if(![price,hours,rate,direct,sales].every(n=>Number.isFinite(n)&&n>=0&&n<=100000)||
    (close!==null&&(!Number.isFinite(close)||close<0||close>100)))throw Error('Supuestos inválidos');
 const delivery=money(hours*rate+direct), acquisition=money(sales*rate);
 const contribution=money(price-delivery), won=money(contribution-acquisition);
 const value=p=>money(p/100*contribution-acquisition);
 return {delivery,acquisition,contribution,won,breakPrice:money(delivery+acquisition),
  breakRate:contribution>0?money(100*acquisition/contribution):null,
  expected:close===null?null:value(close),scenarios:[10,25,50].map(p=>({p,value:value(p)}))};
}
function demand(rows,island='Tenerife'){
 const first={'Tenerife':7643,'Gran Canaria':7623,'Lanzarote':7639,'Fuerteventura':7619,'La Gomera':7631,'La Palma':7635}[island];
 if(!first)throw Error('Sin serie');
 const groups=['EOT'+first,'EOT'+(first+1)].map(code=>{
  const series=rows.find(x=>x.COD===code);
  if(!normalize(series?.Nombre||'').includes('viajeros')||!normalize(series?.Nombre||'').includes('isla de '+normalize(island)))throw Error('Serie ausente');
  return new Map(series.Data.filter(x=>x.Secreto===false&&Number.isInteger(x.Valor)&&x.Valor>=0&&
   Number.isInteger(x.Anyo)&&Number.isInteger(x.FK_Periodo)&&x.FK_Periodo>0&&x.FK_Periodo<=12)
   .map(x=>[x.Anyo*100+x.FK_Periodo,x.Valor]));
 });
 const latest=Math.max(...[...groups[0].keys()].filter(k=>groups[1].has(k)));
 if(!Number.isFinite(latest))throw Error('Mes incompleto');
 const sum=k=>groups[0].get(k)+groups[1].get(k);
 const total=sum(latest), previous=sum(latest-100);
 return {period:Math.floor(latest/100)+'-'+String(latest%100).padStart(2,'0'),total,
  previous:Number.isFinite(previous)?previous:null,yoy:previous>0?money((total/previous-1)*100):null};
}
async function readPublic(url,limit,kind){
 const response=await fetch(url,{headers:{'User-Agent':'AtlasRadar/1.0'},redirect:'manual',signal:AbortSignal.timeout(8500)});
 if(kind==='robots'&&[404,410].includes(response.status))return {text:''};
 if(!response.ok||!response.body)throw Error('HTTP '+response.status);
 if(kind==='html'&&!/text\/html/i.test(response.headers.get('content-type')||''))throw Error('Formato');
 const reader=response.body.getReader(),decoder=new TextDecoder();
 let text='',left=limit,partial=false;
 try{
  while(true){
   const {done,value}=await reader.read();
   if(done)break;
   text+=decoder.decode(value.subarray(0,left),{stream:true});
   left-=value.length;
   if(left<=0){partial=true;break}
  }
 }finally{await reader.cancel()}
 if(partial&&kind!=='html')throw Error('Tamaño');
 return {text:text+decoder.decode(),partial};
}
function permission(text){
 let applies=false,directives=false,delay=0;
 for(const raw of text.split(/\r?\n/)){
  const [field,v]=raw.split('#')[0].trim().toLowerCase().split(/\s*:\s*/,2);
  if(field==='user-agent'){
   if(directives)applies=false;
   directives=false;applies||=v==='*'||v==='atlasradar';continue;
  }
  if(!field||v===undefined)continue;
  directives=true;
  if(!applies)continue;
  if(field==='disallow'&&v&&['/','/*','/$','/*$','*'].includes(v))return -1;
  if(field==='crawl-delay')delay=Math.max(delay,Number(v)||0);
 }
 return delay>10?-1:delay;
}
function inspect(text){
 const plain=text.replace(/<!--[\s\S]*?-->/g,' ').replace(/<(?:script|style|noscript)\b[^>]*>[\s\S]*?<\/(?:script|style|noscript)>/gi,' ')
  .replace(/<[^>]*>/g,' ').replace(/&(?:nbsp|#160);/gi,' ').replace(/&(?:euro|#8364);/gi,'€').replace(/\s+/g,' ');
 const tools=[];
 for(const [name,re] of [['FareHarbor',/fareharbor\.com/i],['Bókun',/bokun\.io/i],['Tourtify',/tourtify\.com/i],
  ['GetYourGuide',/getyourguide\.(com|es)/i],['Viator',/viator\.com/i],['Rezdy',/rezdy\.com/i]])if(re.test(text))tools.push(name);
 return {booking:/\b(reserva(?:r|s)?|book now|book online|book a|buch(?:en|ung)|réserver)\b/i.test(plain),
  prices:/\d\s*(?:€|eur\b)|€\s*\d/i.test(plain),
  whatsapp:/wa\.me\/|whatsapp\.com\//i.test(text),
  languages:/hreflang\s*=/i.test(text),tools};
}
async function checkSite(host,date){
 const url='https://'+host+'/';
 try{
  const delay=permission((await readPublic(url+'robots.txt',48000,'robots')).text);
  if(delay<0)return {url,date,status:'omitida'};
  if(delay)await new Promise(r=>setTimeout(r,delay*1000));
  const html=await readPublic(url,240000,'html');
  return {url,date,status:'leída',partial:html.partial,signals:inspect(html.text)};
 }catch(e){return {url,date,status:/^HTTP \d+$/.test(e.message)?e.message:'sin lectura'}}
}
function directory(env){
 const hosts={...DIRECTORY};
 // Optional deployment configuration controlled by the account owner, never editable via HTTP.
 try{
  for(const [name,host] of Object.entries(JSON.parse(env.ATLAS_SITES||'{}'))){
   if(typeof host==='string'&&host.length<160&&/^(?:[a-z0-9-]+\.)+[a-z]{2,}$/.test(host)&&
      !/\.(local|internal|localhost|test|invalid|arpa|lan|home)$/.test(host))hosts[normalize(name)]=host;
  }
 }catch{}
 return hosts;
}
async function market(env,leads,old,date,scheduled){
 const prior=old.market||{}, hosts=directory(env), sites={};
 let byIsland=prior.byIsland||{Tenerife:prior.tourism||null}, ineAttempt=prior.ineAttempt;
 if(scheduled&&ineAttempt!==date){
  ineAttempt=date;
  try{
   const rows=JSON.parse((await readPublic(INE,1000000,'json')).text);
   for(const island of ISLANDS)try{byIsland[island]={...demand(rows,island),checked:date}}catch{}
  }catch{}
 }
 const ids=new Set(leads.map(l=>l.id)), todo=[];
 for(const [id,host] of Object.entries(hosts)){
  if(!ids.has(id))continue;
  const site=prior.sites?.[id];
  if(site?.url==='https://'+host+'/')sites[id]=site;
  const age=sites[id]?Date.parse(date)-Date.parse(site.date):Infinity;
  if(scheduled&&age>=(site?.signals?7:2)*86400000)todo.push(id);
 }
 // Two homepages per cycle. Do not fetch any redirect or execute site scripts.
 await Promise.all(todo.sort((a,b)=>(sites[a]?.date||'').localeCompare(sites[b]?.date||'')).slice(0,2)
  .map(async id=>{sites[id]=await checkSite(hosts[id],date)}));
 const search=scheduled?await discover(env,leads,date):prior.search||null;
 return {byIsland,ineAttempt,sites,search};
}
function competition(leads,sites){
 const stats={};
 for(const l of leads)for(const a of l.activities){
  const row=stats[l.island+'|'+a]??={total:0,checked:0,booking:0,prices:0};
  row.total++;
  const s=sites[l.id]?.signals;
  if(s){row.checked++;row.booking+=Number(s.booking);row.prices+=Number(s.prices)}
 }
 return stats;
}
function rivals(l,stats,site){
 const s=site?.signals;
 return l.activities.map(activity=>{
  const r=stats[l.island+'|'+activity];
  return {activity,others:r.total-1,checked:r.checked-Number(!!s),
   booking:r.booking-Number(!!s?.booking),prices:r.prices-Number(!!s?.prices)};
 });
}
function inputs(l,site,custom){
 if(custom&&typeof custom==='object')return custom;
 const product=site?.signals?.tools.length?'revision':site?.signals?.booking?'promocion':
  site?.signals?'pagina':l.activities.length>=2?'integracion':'revision';
 const {price,hours,direct}=PRODUCTS[product];
 return {product,price,hours,direct,rate:20,sales:2,close:null,interest:'unknown'};
}
function validateInputs(x){
 if(typeof x?.product!=='string'||typeof x.interest!=='string'||!Object.hasOwn(PRODUCTS,x.product)||!Object.hasOwn(INTEREST,x.interest))throw Error('Campos');
 economics(x);
 const {product,price,hours,direct,rate,sales,close,interest}=x;
 const web=x.web??'auto';
 if(!['auto','yes','none'].includes(web))throw Error('Web');
 return {product,price,hours,direct,rate,sales,close,interest,web};
}
function attach(leads,context,settings){
 const stats=competition(leads,context.sites);
 for(const l of leads){
  const site=context.sites[l.id], params=inputs(l,site,settings[l.id]);
  const peers=rivals(l,stats,site);
  const r=context.search?.rows?.[l.id];
  const audit=r?.deep?{date:r.date,conflict:r.conflict,matched:r.matches,pages:r.pages.length,
   indications:r.conflict?[]:['booking','prices','contact','terms'].filter(k=>r.pages.some(p=>p[k]))}:null;
  l.market={peers,params,custom:!!settings[l.id],signals:site?.signals||null,presence:presence(l.id,context,settings),audit};
 }
}
function facts(l,tourism){
 const m=l.market,x=m.params,c=economics(x);
 return {isla:l.island,sector:l.sector,extractos_sin_verificar:m.audit,presencia:presenceLabels[m.presence],portada:m.signals,otras_marcas:m.peers,viajeros_hotel_isla:tourism?{mes:tourism.period,variacion_pct:tourism.yoy}:null,
  interes_declarado:INTEREST[x.interest],propuesta:PRODUCTS[x.product].title,escenario_eur_si_vendo:c.won,
  cierre_equilibrio_pct:c.breakRate,valor_esperado_supuestos:c.expected};
}
function profitable(l){
 const x=l.market.params,c=economics(x);
 return x.interest!=='declined'&&c.won>0&&(c.expected===null||c.expected>0);
}
function contrast(site,peers){
 const s=site?.signals;
 if(!s)return 'Confirma primero el dominio y comprueba cómo se reserva desde el móvil.';
 const sample=peers.filter(p=>p.checked>0).sort((a,b)=>b.checked-a.checked)[0];
 if(!s.booking&&sample?.booking)return 'En '+sample.activity+' detecté reservas en '+sample.booking+' de '+sample.checked+' portadas comparables. Comprueba si aquí se puede reservar sin llamar.';
 if(!s.prices&&sample?.prices)return 'En '+sample.activity+' vi precios en '+sample.prices+' de '+sample.checked+' portadas comparables. Pregunta si reciben muchas consultas sobre tarifas.';
 if(s.tools.length)return 'Hay referencias a '+s.tools.join(', ')+'. Pregunta qué parte de las liquidaciones sigue siendo manual antes de ofrecer otra plataforma.';
 if(s.booking&&s.prices)return 'Ya hay indicios de reservas y precios. Pregunta cuántas visitas terminan en reserva y qué fechas quedan sin cubrir.';
 return 'Prueba el recorrido de reserva y pregunta en qué paso pierden más consultas.';
}
function report(batch,l,settings){
 const site=batch.market?.sites?.[l.id]||null,others=batch.leads.filter(i=>i.id!==l.id&&i.island===l.island&&i.activities.some(a=>l.activities.includes(a)));
 const x=inputs(l,site,settings[l.id]);
 const search=batch.market.search;
 return {name:l.name,id:l.id,review:l.review||null,site,activities:l.activities,peers:l.market.peers,
  island:l.island||'Tenerife',town:l.town,sector:l.sector||ACTIVE,checks:batch.market.rotation?.checks||[],
  presence:presence(l.id,batch.market,settings),presenceLabels,found:search?.rows?.[l.id]||null,
  progress:{used:search?.used||0,status:search?.status||'pending',searched:batch.leads.filter(i=>search?.rows?.[i.id]?.passes).length},
  others:others.map(i=>({name:i.name,id:i.id,site:batch.market.sites[i.id]||null})).sort((a,b)=>Number(!!b.site?.signals)-Number(!!a.site?.signals)).slice(0,5),
  contrast:contrast(site,l.market.peers),
  tourism:batch.market.byIsland?.[l.island]||(!l.island&&batch.market.tourism)||null,source:INE,
  registry:l.added?feedUrl(l.feed,l.island,l.offset||0):registry,date:l.added||batch.market.baseDate||batch.date,
  alternatives:l.added?{}:TOOLS,products:PRODUCTS,
  x,custom:!!settings[l.id],economy:economics(x)};
}
