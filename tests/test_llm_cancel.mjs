import test from 'node:test';
import assert from 'node:assert/strict';
import {cancellableLLM} from '../static/llm-request.js';
test('cancel aborts transport and rejects a late result without replacing the draft',async()=>{
 let pending,options,cancelled=false;
 const button={hidden:true};
 const api=async(path,body,method,opts)=>{
  if(path==='/api/llm/cancel'){cancelled=true;return {cancelled:true}}
  options=opts;return await new Promise(resolve=>pending=resolve);
 };
 const task=cancellableLLM(api,'/rewrite',{prompt:'Original'},button);
 assert.equal(button.hidden,false);assert.ok(options.headers['X-LLM-Request']);
 button.onclick();assert.equal(options.signal.aborted,true);assert.equal(cancelled,true);
 pending({rewritten_prompt:'Late'});await assert.rejects(task,{name:'AbortError'});
 assert.equal(button.hidden,true);assert.equal(button.onclick,null);
});
test('successful LLM requests hide cancel and return their result',async()=>{
 const button={hidden:true};const result=await cancellableLLM(async()=>({script:'Candidate'}),'/writer',{},button);
 assert.equal(result.script,'Candidate');assert.equal(button.hidden,true);
});
