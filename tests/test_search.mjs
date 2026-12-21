import assert from 'node:assert/strict';
import fs from 'node:fs';
const src=fs.readFileSync(new URL('../data/atlas-worker.mjs',import.meta.url),'utf8');
const {discover,presence,resultFor}=new Function('setTimeout',src.replace('export default {','const worker={')+';return {discover,presence,resultFor}')((fn)=>fn());
const leads=Array.from({length:219},(_,i)=>({id:'marca '+i,name:'Marca '+i,activities:['Kayak']}));
let store,calls=0,failure=false;
const env={RADAR:{get:async()=>structuredClone(store),put:async(k,v)=>{assert.equal(k,'web-search');store=JSON.parse(v)}}};
let current=0;
globalThis.fetch=async (url,options)=>{
 assert.equal(url,'https://api.tavily.com/search');
 const q=JSON.parse(options.body);
 assert.equal(q.search_depth,'basic');
 assert.equal(q.auto_parameters,false);
 assert.equal(options.headers.Authorization,'Bearer mock');
 calls++;
 if(failure)return new Response('',{status:429});
 if(q.include_domains)return Response.json({results:[{url:'https://marca0.es/info',content:'Contacto y cancelación'},{url:'https://other.example/terms',content:'refund'}]});
 current=Number(q.query.match(/Marca (\d+)/)[1]);
 const results=current===0?[{url:'https://marca0.es/',content:'Tenerife reservar 20 €'}]:
 current===1?[{url:'https://instagram.com/marca1',content:'Tenerife'}]:
 current===3?[]:[{url:'https://tripadvisor.com/marca',content:'Tenerife'}];
 return Response.json({results});
};
const cycle=(date='2026-12-01')=>discover(env,leads,date);
assert.equal((await cycle()).status,'disabled');
assert.equal(calls,0);
env.TAVILY_KEY='mock';
const status=(id,settings={})=>presence(id,{search:store,sites:{}},settings);
for(let day=1;day<=28;day++){
 const date='2026-12-'+String(day).padStart(2,'0');
 for(let i=0;i<11;i++)await cycle(date);
 assert.equal(Object.keys(store.rows).length,Math.min(219,8*day));
 if(day===1){
  assert.equal(status('marca 8'),'pending');
  assert.equal((await cycle()).status,'daily');
 }
}
assert.equal(status('marca 0'),'candidate');
assert.equal(store.rows['marca 0'].web.prices,true);
assert.equal(store.rows['marca 0'].pages.length,2);
assert.ok(store.rows['marca 0'].pages.some(p=>p.terms&&p.contact));
assert.equal(calls,657);
assert.equal((await cycle('2026-12-28')).status,'done');
assert.equal(status('marca 1'),'social');
assert.equal(status('marca 2'),'missing');
assert.equal(status('marca 3'),'review');
assert.equal(status('marca 2',{'marca 2':{web:'none'}}),'none');
assert.equal(status('marca 2',{'marca 2':{web:'yes'}}),'yes');
assert.deepEqual(resultFor(leads[1],['javascript:alert(1)','https://marca1.local','https://tripadvisor.com/marca1','https://marca1.es@evil.org/'].map(url=>({url,content:'Marca 1 Tenerife'}))),{});
await cycle('2026-12-29');
assert.equal(calls,660);
store.used=797;store.rows={};failure=true;
assert.equal((await cycle('2026-12-30')).status,'HTTP 429');
assert.equal(status('marca 0'),'pending');
assert.equal((await cycle('2026-12-30')).status,'budget');
assert.equal(calls,661);
failure=false;await cycle('2027-01-01');
assert.equal(store.used,3);
console.log('OK: 219 names in 28 days, 657 queries, monthly refresh, errors and budget');
