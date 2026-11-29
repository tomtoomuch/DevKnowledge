"use strict";
const http = require("node:http");
const { performance } = require("node:perf_hooks");
const { createIdentityReadiness } = require("../src/readiness");
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
const payload = (service) => ({status:"ok",service,dependency:"mongodb",...(service==="supervisor"?{mode:"active"}:{})});
async function listen(handler) {
  const s=http.createServer(handler);
  await new Promise(resolve=>s.listen(0,"127.0.0.1",resolve));
  return s;
}
const url=s=>"http://127.0.0.1:"+s.address().port;
const close=s=>new Promise(resolve=>{s.closeAllConnections();s.close(resolve);});
async function fixture(fn, timeoutMs=4000) {
  let delays=[0,0], partial=false, active=0, peak=0;
  const servers=[];
  try {
    for(const [i,name] of ["api-kms","supervisor"].entries()){
      servers.push(await listen(async(req,res)=>{
        active++; peak=Math.max(peak,active);
        try {
          if(partial && i===1){
            res.writeHead(200,{"content-type":"application/json"});
            res.write('{"status":');
          }
          await pause(delays[i]);
          if(!res.destroyed){
            if(!res.headersSent)res.writeHead(200,{"content-type":"application/json"});
            res.end(JSON.stringify(payload(name)));
          }
        }finally{active--;}
      }));
    }
    const handler=createIdentityReadiness({kmsBaseUrl:url(servers[0]),supervisorBaseUrl:url(servers[1]),supervisorKey:"a".repeat(64),timeoutMs});
    const gateway=await listen((req,res)=>{
      res.status=n=>{res.statusCode=n;return res;};
      res.json=data=>{res.setHeader("content-type","application/json");res.end(JSON.stringify(data));};
      handler(req,res);
    });
    servers.push(gateway);
    const call=async(ms=8000)=>{
      const start=performance.now();
      try{
        const r=await fetch(url(gateway),{signal:AbortSignal.timeout(ms)});
        const body=await r.json();
        return {status:r.status,body,ms:performance.now()-start};
      }catch(e){return {status:null,ms:performance.now()-start,error:e.name};}
    };
    await fn({call,set:(a,b,p=false)=>{delays=[a,b];partial=p;},active:()=>active,peak:()=>peak});
  }finally{await Promise.all(servers.map(close));}
}
jest.setTimeout(240000);
function record(id,profile,result){console.log(JSON.stringify({id,profile,...result}));}
test("RLT-03.1/2 nominal and below deadline profiles",async()=>fixture(async f=>{
  for(const delay of [0,100,500,2000,3500,3900]){
    f.set(delay,delay);
    const n=delay>=3500?10:5;
    for(let i=0;i<n;i++){
      const r=await f.call();record("RLT-03.1/2",delay,r);
      if(delay<=3500)expect(r.status).toBe(200);
      else expect([200,503]).toContain(r.status); // boundary characterization, no guaranteed margin
      expect(r.ms).toBeLessThanOrEqual(4500);
    }
  }
}));
test("RLT-03.3/4/5/6 bounded timeout, parallelism and partial body",async()=>fixture(async f=>{
  for(const [id,a,b,p] of [["RLT-03.3",4100,0,false],["RLT-03.4",0,4100,false],["RLT-03.5",2000,2000,false],["RLT-03.6",0,4100,true]]){
    f.set(a,b,p);
    for(let i=0;i<10;i++){
      const r=await f.call();record(id,[a,b],r);
      expect(r.status).toBe(id==="RLT-03.5"?200:503);
      expect(r.ms).toBeLessThanOrEqual(id==="RLT-03.5"?3000:4500);
    }
  }
  expect(f.peak()).toBeGreaterThanOrEqual(2);
}));
test("RLT-04.1/2/3 compare client deadlines, residual work and recovery",async()=>fixture(async f=>{
  f.set(0,6000);
  for(let i=0;i<10;i++){
    const [a,b]=await Promise.all([f.call(4000),f.call(8000)]);
    record("RLT-04.1/2",i,{healthcheck:a,diagnostic:b,pending:f.active()});
    expect([null,503]).toContain(a.status);
    expect(b.status).toBe(503);expect(b.ms).toBeLessThanOrEqual(4500);
    await pause(2200);expect(f.active()).toBe(0);
  }
  f.set(0,0);
  for(let i=0;i<5;i++){
    const r=await f.call();record("RLT-04.3",i,r);
    expect(r.status).toBe(200);expect(r.ms).toBeLessThanOrEqual(10000);
  }
}));
