"use strict";
const test=require("node:test");
const assert=require("node:assert/strict");
const {createIdentityReadinessHandler}=require("../src/identity-readiness");
const key="a".repeat(64);
const names=["sessions","users","user_roles","roles","role_permissions","permissions","auth_bootstrap","identity_admin_mutex"];
function deferred(){let resolve,reject;const promise=new Promise((a,b)=>{resolve=a;reject=b;});return {promise,resolve,reject};}
test("RLT-02.1/2/3/4/5 overlapping batches, failures and recovery",{timeout:10000},async()=>{
  let gate=deferred(), reads=[],fail=false;
  const db={collection:name=>({findOne:async(filter,options)=>{
    assert.deepEqual(options,{projection:{_id:1},timeoutMS:2500});
    reads.push(name);await gate.promise;if(fail && name==="sessions")throw Error("synthetic");return null;
  }})};
  const handler=createIdentityReadinessHandler({mode:"active",db,gatewayKey:key,peerGuard:async()=>true});
  function call(){
    let status;
    const res={setHeader(){},writeHead(s){status=s;return this;},end(body){this.body=JSON.parse(body);}};
    return handler({method:"GET",url:"/internal/v1/health/ready",headers:{"x-service-key":key}},res).then(()=>({status,body:res.body}));
  }
  for(const n of [1,5,10,25]){
    for(const failure of [false,true]){
      gate=deferred();reads=[];fail=failure;
      const calls=Array.from({length:n},call);
      await new Promise(setImmediate);
      assert.deepEqual([...reads].sort(),[...names].sort());
      gate.resolve();const result=await Promise.all(calls);
      assert.ok(result.every(x=>x.status===(failure?503:200)));
      console.log(JSON.stringify({id:"RLT-02.1/2/3/4",n,failure,reads:reads.length}));
    }
  }
  gate=deferred();reads=[];fail=false;const recovered=call();await new Promise(setImmediate);gate.resolve();
  assert.equal((await recovered).status,200);assert.equal(reads.length,8);
  console.log(JSON.stringify({id:"RLT-02.5",status:200,reads:reads.length}));
});
