"use strict";
const {performance}=require("node:perf_hooks");
const base="http://127.0.0.1:"+process.env.GATEWAY_PORT;
async function probe(url,timeout,headers={}){
  const start=performance.now();
  try{
    const r=await fetch(url,{headers,signal:AbortSignal.timeout(timeout)});
    const body=await r.json();
    return {status:r.status,ms:performance.now()-start,body};
  }catch(e){return {status:null,ms:performance.now()-start,error:e.name};}
}
async function main(){
  const phase=process.env.LATENCY_PHASE||"measure";
  if(phase==="login"){
    const response=await fetch(base+"/api/v1/auth/login",{method:"POST",headers:{"content-type":"application/json"},body:JSON.stringify({username:"admin",password:"identity-test-password-only"}),signal:AbortSignal.timeout(8000)});
    if(response.status!==200)throw Error("fixture login failed");
    const cookie=response.headers.get("set-cookie")?.split(";")[0];
    if(!/^dk_session=[0-9a-f]{64}$/.test(cookie||""))throw Error("fixture cookie missing");
    // Sent only through subprocess stdout to orchestrator memory, never logged.
    process.stdout.write(JSON.stringify({cookie}));return;
  }
  if(phase==="outage"){
    const cookie=process.env.LATENCY_COOKIE;
    if(!cookie)throw Error("fixture cookie missing");
    const results=await Promise.all([probe(base+"/health",8000),probe(base+"/health/ready",8000),probe(base+"/api/v1/auth/me",8000,{cookie}),probe(base+"/api/v1/knowledges",8000,{cookie})]);
    process.stdout.write(JSON.stringify(results.map(({status,ms})=>({status,ms}))));return;
  }
  if(phase==="diagnostic"){
    const key=process.env.SUPERVISOR_GATEWAY_KEY;
    const [gateway,kms,supervisor,live]=await Promise.all([
      probe(base+"/health/ready",8000),
      probe("http://api-kms:8000/health/ready",8000),
      probe("http://supervisor:9109/internal/v1/health/ready",8000,{"x-service-key":key||""}),
      probe(base+"/health",8000)
    ]);
    process.stdout.write(JSON.stringify({results:[gateway],kms,supervisor,live}));return;
  }
  const n=Number(process.env.LATENCY_CONCURRENCY||1);
  if(![1,5,10,25].includes(n))throw Error("invalid concurrency");
  const results=await Promise.all(Array.from({length:n},()=>probe(base+"/health/ready",8000)));
  const live=await probe(base+"/health",8000);
  process.stdout.write(JSON.stringify({results,live}));
}
main().catch(e=>{console.error(e.message);process.exitCode=1;});
