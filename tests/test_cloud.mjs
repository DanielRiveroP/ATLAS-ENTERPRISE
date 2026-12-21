// python cloud/build.py && node tests/test_cloud.mjs
import assert from "node:assert/strict";
import worker from "../data/atlas-worker.mjs";
const key="x".repeat(40);
let data, notices=0, speech="", response="cualquier respuesta";
let batches=0, bad=false, score=25, decision='save', outage=false;
function review(params){
 batches++;
 if(outage)throw Error('quota');
 const facts=JSON.parse(params.messages[1].content);
 assert.ok(!JSON.stringify(facts).includes('Marca'));
 if(bad)return {response:'invalid'};
 return {response:{reviews:facts.map(({index})=>({index,score,decision,topic:'reservas',
  reason:'Tal vez necesiten revisar los pasos de reserva.'}))}};
}
let csv="actividad_id;actividad_tipo;actividad_nombre_comercial;direccion_isla_nombre;latitud\n1;Kayak;Marca;Tenerife;0";
const env={ATLAS_KEY:key,TOPIC:"b".repeat(40),RADAR:{get:async k=>k==='batch'?structuredClone(data):null,put:async(k,v)=>data=JSON.parse(v)},
 AI:{run:async (model,p)=>p.response_format?review(p):model.includes("whisper")?{text:speech}:{response}}};
globalThis.fetch=async (url,options)=>{
 if(url.includes('ntfy.sh')){
  notices++;
  assert.ok(!options.body.includes("Marca"));
  return new Response("OK");
 }
 return new Response(csv);
};
const req=(path,secret=key)=>worker.fetch(new Request("https://example.org/"+path,{method:"POST",
 headers:{Authorization:"Bearer "+secret},body:JSON.stringify({pcm:"UklGRfake"})}),env);
assert.equal((await req("start","invalid")).status,403);
const html=await (await worker.fetch(new Request("https://example.org/"),env)).text();
assert.ok(html.includes('const cloud=true;'));
assert.ok(!html.includes(key));
new Function(html.split("<script>")[1].split("</script>")[0]);
const first=await (await req("start")).json();
assert.ok(first.text.includes("kayak"));
assert.ok(!first.text.includes("Marca"));
assert.equal((await (await req("pending")).json()).date,null);
assert.equal((await req("pending","bad")).status,403);
await worker.scheduled({},env);await worker.scheduled({},env);
assert.equal(batches,1);
assert.equal(data.leads[0].review.score,25);
assert.equal((await (await req("pending")).json()).date,null);
csv+="\n2;Kayak;Segunda;Tenerife;0";
await worker.scheduled({},env);
assert.equal((await (await req("pending")).json()).date,null);
csv+="\n3;Buceo;Segunda;Tenerife;0";
score=96;decision='save';
await worker.scheduled({},env);
assert.equal(data.callEvent,null);
assert.equal(notices,0);
assert.equal(batches,3);
decision='call';score=79;
csv+="\n4;Buceo;Tercera;Tenerife;0\n5;Buceo;Cuarta;Tenerife;0\n6;Buceo;Quinta;Tenerife;0";
await worker.scheduled({},env);
assert.equal(data.callEvent,null);
csv+="\n7;Parapente;Sexta;Tenerife;0";
bad=true;
await worker.scheduled({},env);
assert.equal(data.callEvent,null);
assert.equal(data.leads.find(l=>l.id==='sexta').review,undefined);
bad=false;outage=true;
await worker.scheduled({},env);
assert.equal(data.callEvent,null);
outage=false;score=92;
await worker.scheduled({},env);
assert.equal((await (await req("pending")).json()).date,new Date().toISOString().slice(0,10));
assert.equal(data.selected,'sexta');
const opening=async event=>(await worker.fetch(new Request("https://example.org/start",{method:"POST",
 headers:{Authorization:"Bearer "+key},body:JSON.stringify({alert:true,event})}),env)).json();
assert.ok((await opening(data.callEvent)).text.includes('92 sobre cien'));
assert.equal((await opening(1)).ended,true);
const event=data.callEvent;
await worker.scheduled({},env);
assert.equal(data.callEvent,event);
assert.equal(batches,7);
speech='¿Por qué me llamas?';
assert.ok((await (await req('turn')).json()).text.includes('hipótesis'));
assert.equal(notices,1);
for(const [phrase,decision] of [["Atlas, para",false],["Parar",false],["Oye, espera un momento",false],
 ["cuelga",true],["vamos a terminar la llamada",true],["no cuelgues",undefined],["para qué sirve",undefined]]){
 speech=phrase;const turn=await (await req("turn")).json();assert.equal(turn.ended,decision);
}
speech="lo dejamos aquí por hoy";response="COLGAR";
assert.equal((await (await req("turn")).json()).ended,true);
console.log("OK: cloud, authentication, alerts, stop, hang up and context");
