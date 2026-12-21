import assert from 'node:assert/strict';
import worker from '../data/atlas-worker.mjs';
const store=new Map(),key='x'.repeat(40);
let phrase='',reads=0,mode='ok';
const env={ATLAS_KEY:key,RADAR:{get:async k=>JSON.parse(store.get(k)||'null'),put:async(k,v)=>store.set(k,v)},
 AI:{run:async(model,p)=>model.includes('whisper')?{text:phrase}:{response:{reviews:JSON.parse(p.messages[1].content).map(({index})=>({
 index,decision:'call',score:93,reason:'Comprobar el plazo de entrega.',topic:'reservas'}))}}}};
const rows=[3,4].map(n=>({COD:'EOT764'+n,Nombre:'Viajeros Isla de Tenerife',Data:[2025,2026].map(Anyo=>({Anyo,FK_Periodo:9,Secreto:false,Valor:Anyo===2025?100:110}))}));
globalThis.fetch=async (url,opt)=>{
 if(url.includes('ine.es'))return Response.json(rows);
 if(url.includes('robots.txt'))return new Response(mode==='deny'?'User-agent: *\nDisallow: /':'');
 if(/xploretenerife|canarykayak/.test(url)){
  reads++;
  assert.equal(opt.redirect,'manual');
  if(mode==='redirect')return new Response(null,{status:302});
  return new Response(url.includes('xplore')?'<script>reservar</script>': 'Reservar 60 &euro; <a href="https://bokun.io/">', {headers:{'Content-Type':'text/html'}});
 }
 return new Response('actividad_id;actividad_tipo;actividad_nombre_comercial;direccion_isla_nombre;latitud\n1;Kayak;Xplore Tenerife;Tenerife;0\n2;Kayak;Canary Kayak Tenerife;Tenerife;0');
};
const post=(body={},path='market',secret=key)=>worker.fetch(new Request('https://example.org/'+path,{method:'POST',
 headers:{Authorization:'Bearer '+secret},body:JSON.stringify(body)}),env);
const panel=await (await worker.fetch(new Request('https://example.org/radar'),env)).text();
assert.ok(!panel.includes(key));
new Function(panel.split('<script>')[1].split('</script>')[0]);
assert.equal((await post({},'market','wrong')).status,403);
const id='xplore tenerife',scan=()=>worker.scheduled({},env);
assert.equal((await post({},'brief','invalid')).status,403);
assert.match((await (await post({},'brief')).json()).text,/no tengo datos/);
await scan();await scan();
assert.match((await (await post({},'brief')).json()).text,/no hay nuevas/);
const stored=JSON.parse(store.get('batch'));
stored.market.search={rows:{'xplore tenerife':{deep:true,date:stored.date,passes:3}}};
store.set('batch',JSON.stringify(stored));
assert.match((await (await post({},'brief')).json()).text,/Hoy revisé 1/);
assert.equal(reads,2);
const d=await (await post({id})).json();
assert.equal(d.tourism.yoy,10);
assert.equal(d.site.signals.booking,false);
assert.equal(d.others[0].site.signals.tools[0],'Bókun');
assert.equal(d.peers[0].booking,1);
assert.equal(d.peers[0].others,1);
assert.match(d.contrast,/1 de 1/);
assert.equal(d.economy.expected,null);
assert.equal(d.economy.won,160);
assert.equal(d.economy.breakRate,20);
assert.deepEqual(d.economy.scenarios.map(s=>s.value),[-20,10,60]);
const save={...d.x,close:25,interest:'requested'};
for(const invalid of [{price:-1},{hours:null},{close:101},{product:['pagina']},{interest:'inventado'}])
 assert.equal((await post({id,save:{...save,...invalid}})).status,400);
assert.equal((await (await post({id,save})).json()).economy.expected,10);
await scan();
const pending=async()=> (await (await post({},'pending')).json()).event;
assert.ok(await pending());
for(phrase of ['competencia','demanda','rentabilidad','web']){
 const result=await (await post({leadId:id,pcm:'UklGRfake'},'turn')).json();
 assert.ok(result.text.length>40);
}
for(const changes of [{close:10},{price:50},{interest:'declined'}]){
 await post({id,save:{...save,...changes}});
 assert.equal(await pending(),null);
}
rows.pop();
for(mode of ['deny','redirect']){
 store.clear();reads=0;await scan();
 const check=await (await post({id})).json();
 assert.equal(check.tourism,null);
 assert.equal(check.site.signals,undefined);
 assert.equal(check.peers[0].checked,0);
 assert.equal(reads,mode==='deny'?0:2);
}
console.log('OK: economics, demand, comparison, web, access, voice and alert suppression');
