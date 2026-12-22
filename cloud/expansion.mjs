// Government of the Canary Islands, CKAN DataStore. Never follow links from records.
const ISLANDS=['Tenerife','Gran Canaria','Lanzarote','Fuerteventura','La Palma','La Gomera','El Hierro'];
const ACTIVE='Turismo activo';
const FEEDS=[
 {id:'b56bdbed-8ce8-419d-ad78-78230cf20f65',sector:ACTIVE},
 {id:'87741d75-2ce2-4a45-8131-ad8263257664',sector:'Alojamiento hotelero'},
 {id:'18573636-d975-4a1a-ac77-cfa9d8b56b12',sector:'Restaurantes',group:'Restaurante'},
 {id:'18573636-d975-4a1a-ac77-cfa9d8b56b12',sector:'Bares y cafeterías',group:'Bar-Cafeteria'}
];
function feedUrl(index,island,offset){
 const feed=FEEDS[index],filters={direccion_isla_nombre:island};
 if(feed.group)filters.establecimiento_grupo=feed.group;
 return 'https://datos.canarias.es/catalogos/general/api/3/action/datastore_search?'+
  new URLSearchParams({resource_id:feed.id,limit:16,offset,sort:'_id asc',filters:JSON.stringify(filters)});
}
function clean(v){
 return typeof v==='string'&&v.trim()!=='_U'&&v.length<=250&&!/[\x00-\x1f]/.test(v)?v.trim():'';
}
function candidate(row,index,island,date){
 const feed=FEEDS[index];
 if(!row||row.direccion_isla_nombre!==island||(feed.group&&row.establecimiento_grupo!==feed.group))return;
 const ref=clean(index?row.establecimiento_id:row.actividad_id);
 const name=clean(index?row.establecimiento_nombre_comercial:row.actividad_nombre_comercial);
 const activity=clean(index?feed.group||row.establecimiento_tipologia:row.actividad_tipo);
 const town=clean(row.direccion_municipio_nombre||row.direccion_municipio);
 if(!ref||!activity||!normalize(name)||!normalize(ref))return;
 const id=index?'reg:'+index+':'+island+':'+normalize(ref):island==='Tenerife'?normalize(name):'act:'+island+':'+normalize(name);
 return {id,name,island,town,sector:feed.sector,activity,activities:[activity],refs:[ref],feed:index,added:date};
}
function brandKey(l){
 return [l.island,l.sector,normalize(l.name),normalize(l.town||'')].join('|');
}
async function expand(leads,old,date,scheduled,settings){
 const previous=old.market?.rotation||{offsets:{},turn:0};
 const ids=new Set(leads.map(l=>l.id));
 const extra=(old.leads||[]).filter(l=>l.added&&!ids.has(l.id)).sort((a,b)=>a.added.localeCompare(b.added));
 // Keep saved work and a rolling sample. Strip volatile analysis before re-evaluation.
 const pinned=extra.filter(l=>Object.hasOwn(settings,l.id));
 const recent=extra.filter(l=>!Object.hasOwn(settings,l.id)).slice(-120);
 for(const l of [...pinned,...recent]){
  const {market,review,change,tries,before,...base}=l;
  leads.push(base);ids.add(l.id);
 }
 if(!scheduled||previous.date===date)return previous;
 const rotation={date,turn:previous.turn+1,offsets:{...previous.offsets},checks:[]};
 const brands=new Set(leads.map(brandKey));
 for(const [index,feed] of FEEDS.entries()){
  const island=ISLANDS[(previous.turn+index*2)%ISLANDS.length];
  const key=index+':'+island,offset=rotation.offsets[key]||0;
  const check={island,sector:feed.sector,state:'pendiente'};
  rotation.checks.push(check);
  try{
   const url=feedUrl(index,island,offset);
   const payload=JSON.parse((await readPublic(url,160000,'json')).text);
   const {records,total,resource_id}=payload.result;
   if(!payload.success||resource_id!==feed.id||!Array.isArray(records)||!Number.isSafeInteger(total)||total<0)continue;
   check.state='sin alta';
   let consumed=0;
   for(const row of records){
    consumed++;
    const l=candidate(row,index,island,date);
    if(!l||ids.has(l.id)||brands.has(brandKey(l)))continue;
    l.offset=offset;leads.push(l);ids.add(l.id);brands.add(brandKey(l));
    check.state='incorporada';break;
   }
   rotation.offsets[key]=!consumed||offset+consumed>=total?0:offset+consumed;
  }catch{ /* Keep the cursor for the next turn on this island. */ }
 }
 return rotation;
}
function choose(queue,state){
 // Prefer up to four rotating additions, two local names and two due reviews.
 const due=queue.filter(l=>state.rows[l.id]?.deep);
 const fresh=queue.filter(l=>!state.rows[l.id]?.deep);
 const extra=fresh.filter(l=>l.added).sort((a,b)=>a.added.localeCompare(b.added));
 const local=fresh.filter(l=>!l.added);
 const n=state.attempts;
 return (n>=6?due[0]:n===1||n===4?local[0]:extra[0])||local[0]||extra[0]||due[0];
}
