// Run with node tests/test_phone.cjs. No hardware, network, or dependencies.
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const script=fs.readFileSync('atlas/phone.html','utf8').split('<script>')[1].split('</script>')[0];
let stopped=0, payload;
const scope={
  location:{hash:''},localStorage:{getItem:()=>''},
  document:{getElementById:()=>({checked:true}),addEventListener(){}},
  window:{addEventListener(){}},
  sink:buf=>{payload=buf}, onstop:()=>stopped++
};
vm.runInNewContext(script + '\n' + [
  "ctx={sampleRate:48000};session='call';busy=true;player={stop:onstop};",
  "send=(path,body)=>sink(body);",
  "function frame(v){capture({inputBuffer:{getChannelData:()=>new Float32Array(2048).fill(v)}})}",
  "for(let i=0;i<8;i++)frame(.002);"
].join('\n'),scope);
assert.equal(stopped,0);
vm.runInNewContext('for(let i=0;i<8;i++)frame(.1);for(let i=0;i<22;i++)frame(0)',scope);
assert.equal(stopped,1);
assert.ok(payload);
assert.ok(new Int16Array(payload).filter(n=>n>3000).length>=8*680);
console.log('OK: playback interrupted, start of speech retained');
