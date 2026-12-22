import assert from 'node:assert/strict';
import fs from 'node:fs';
const src=fs.readFileSync(new URL('../data/atlas-worker.mjs',import.meta.url),'utf8');
const {expand,choose,ISLANDS,FEEDS,attach,report,resultFor}=new Function(src.replace('export default {','const worker={')+';return {expand,choose,ISLANDS,FEEDS,attach,report,resultFor}')();
let old={},calls=0,saved;
const visited=new Set(),settings={};
globalThis.fetch=async url=>{
 const u=new URL(url),q=u.searchParams;
 assert.equal(u.hostname,'datos.canarias.es');
 const resource_id=q.get('resource_id'),offset=Number(q.get('offset'));
 const filters=JSON.parse(q.get('filters')),island=filters.direccion_isla_nombre;
 visited.add(island+resource_id+filters.establecimiento_grupo);
 calls++;
 const records=[{...filters,actividad_id:'a'+offset,actividad_tipo:'Surf',actividad_nombre_comercial:'Ocean '+offset,
  establecimiento_id:'h'+offset,establecimiento_nombre_comercial:'Hotel '+offset,establecimiento_tipologia:'Hotel'}];
 return Response.json({success:true,result:{resource_id,records,total:100}});
};
for(let day=0;day<40;day++){
 const date=new Date(Date.UTC(2027,0,1+day)).toISOString().slice(0,10),leads=[];
 const rotation=await expand(leads,old,date,true,settings);
 if(!day){saved=leads[0].id;settings[saved]={interest:'requested'}}
 assert.equal(leads.filter(l=>l.added===date).length,4);
 assert.ok(leads.some(l=>l.id===saved));
 assert.equal(new Set(leads.map(l=>l.id)).size,leads.length);
 const market={rotation,sites:{},byIsland:{Tenerife:{total:42}}};
 attach(leads,market,{});
 old={leads,market};
 const again=[];
 await expand(again,old,date,true,settings);
 assert.equal(calls,4*(day+1));
 assert.ok(again.length<=121);
}
assert.equal(visited.size,ISLANDS.length*FEEDS.length);
const l=old.leads.find(i=>i.island==='Gran Canaria'&&i.feed===1);
const detail=report(old,l,{});
assert.equal(detail.tourism,null);
assert.ok(detail.others.every(o=>old.leads.find(i=>i.id===o.id).island===l.island));
assert.equal(resultFor(l,[{url:'https://'+l.name.toLowerCase().replace(' ','')+'.es',content:'Tenerife'}]).web,undefined);
const queue=[{id:'review'},{id:'base'},l],rows={review:{deep:true}};
assert.equal(choose(queue,{rows,attempts:0}),l);
assert.equal(choose(queue,{rows,attempts:1}).id,'base');
assert.equal(choose(queue,{rows,attempts:6}).id,'review');
globalThis.fetch=async()=>new Response(null,{status:503});
const failed=await expand([],old,'2027-03-01',true,settings);
assert.deepEqual(failed.offsets,old.market.rotation.offsets);
assert.ok(failed.checks.every(c=>c.state==='pendiente'));
console.log('OK: 40 days, 28 sector/island pairs, retained settings, quotas, outage and deduplication');
