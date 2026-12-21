// python cloud/build.py && node tests/test_cloud.mjs
import assert from "node:assert/strict";
import worker from "../data/atlas-worker.mjs";
const key="x".repeat(40);
let data, notices=0, speech="", response="cualquier respuesta";
let csv="actividad_id;actividad_tipo;actividad_nombre_comercial;direccion_isla_nombre;latitud\n1;Kayak;Marca;Tenerife;0";
const env={ATLAS_KEY:key,TOPIC:"b".repeat(40),RADAR:{get:async()=>data,put:async(k,v)=>data=JSON.parse(v)},
 AI:{run:async model=>model.includes("whisper")?{text:speech}:{response}}};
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
assert.equal((await (await req("pending")).json()).date,null);
csv+="\n2;Kayak;Segunda;Tenerife;0";
await worker.scheduled({},env);
assert.equal((await (await req("pending")).json()).date,null);
csv+="\n3;Buceo;Segunda;Tenerife;0";
await worker.scheduled({},env);
assert.equal((await (await req("pending")).json()).date,new Date().toISOString().slice(0,10));
assert.ok(data.reason.includes("varias actividades"));
const event=data.callEvent;
await worker.scheduled({},env);
assert.equal(data.callEvent,event);
csv+="\n4;Buceo;Tercera;Tenerife;0\n5;Buceo;Cuarta;Tenerife;0";
await worker.scheduled({},env);
assert.equal(data.callEvent,event);
csv+="\n6;Buceo;Quinta;Tenerife;0";
await worker.scheduled({},env);
assert.ok(data.reason.includes("3 empresas"));
assert.equal(notices,1);
for(const [phrase,decision] of [["Atlas, para",false],["Parar",false],["Oye, espera un momento",false],
 ["cuelga",true],["vamos a terminar la llamada",true],["no cuelgues",undefined],["para qué sirve",undefined]]){
 speech=phrase;const turn=await (await req("turn")).json();assert.equal(turn.ended,decision);
}
speech="lo dejamos aquí por hoy";response="COLGAR";
assert.equal((await (await req("turn")).json()).ended,true);
console.log("OK: cloud, authentication, alerts, stop, hang up and context");
