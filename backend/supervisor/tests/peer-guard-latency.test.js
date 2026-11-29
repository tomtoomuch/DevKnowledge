"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {performance}=require("node:perf_hooks");
const {identityPeerAllowed}=require("../src/peer-guard");
test("RLT-01.1–4 injected DNS: nominal, wrong peer, error and residual work",{timeout:15000},async()=>{
  const previous=process.env.SUPERVISOR_NETWORK_GUARD;process.env.SUPERVISOR_NETWORK_GUARD="required";
  const req={socket:{remoteAddress:"172.19.0.2"},url:"/internal/v1/health/ready"};
  try{
    assert.equal(await identityPeerAllowed(req,async()=>[{address:"172.19.0.2"}]),true);
    assert.equal(await identityPeerAllowed(req,async()=>[{address:"172.19.0.3"}]),false);
    assert.equal(await identityPeerAllowed(req,async()=>{throw Error("DNS");}),false);
    let release,done=false;const wait=new Promise(resolve=>{release=resolve;});
    const start=performance.now();
    const pending=identityPeerAllowed(req,async()=>{await wait;return [{address:"172.19.0.2"}];}).then(x=>{done=true;return x;});
    try{
      await new Promise(resolve=>setTimeout(resolve,4100));
      assert.equal(done,false); // characterization: guard has no explicit deadline
      console.log(JSON.stringify({id:"RLT-01.4",pendingAfterMs:performance.now()-start,explicitDeadline:false}));
    }finally{release();}
    assert.equal(await pending,true);
  }finally{if(previous===undefined)delete process.env.SUPERVISOR_NETWORK_GUARD;else process.env.SUPERVISOR_NETWORK_GUARD=previous;}
});
