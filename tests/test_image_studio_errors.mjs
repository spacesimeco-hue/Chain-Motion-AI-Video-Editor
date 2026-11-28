import test from 'node:test';
import assert from 'node:assert/strict';
import {showImageStudio} from '../static/image-studio.js';
test('rewrite failures appear inside the popup and preserve the prompt',async()=>{
 const elements=new Map(),el=id=>{if(!elements.has(id))elements.set(id,{value:'',hidden:false,open:true,querySelectorAll:()=>[],scrollIntoView(){this.scrolled=true}});return elements.get(id)};
 const priorTimer=globalThis.setTimeout;globalThis.setTimeout=()=>0;
 try{
  await showImageStudio({$:el,api:async path=>{
   if(path.endsWith('/models'))return {minimax:{name:'MiniMax H3',max_refs:16}};
   if(path.includes('/resolve'))return {};
   if(path.includes('/jobs?'))return {items:[],total:0};
   if(path.endsWith('/rewrite'))throw Error('The LLM returned incomplete JSON.');
   throw Error(path);
  },esc:s=>s,modal(){},toast(){throw Error('Error must be visible inside modal')},getProject:()=>({id:'error-test'}),cacheAssets(){}});
  el('#image-prompt').oninput({target:{value:'Keep my original prompt'}});
  el('#image-prompt').value='Keep my original prompt';
  await el('#image-rewrite').onclick();
  assert.equal(el('#image-error').hidden,false);
  assert.match(el('#image-error').textContent,/incomplete JSON/);
  assert.equal(el('#image-error').scrolled,true);
  assert.equal(el('#image-prompt').value,'Keep my original prompt');
  assert.equal(el('#image-rewrite').disabled,false);
  assert.equal(el('#image-cancel-rewrite').hidden,true);
  assert.match(el('#image-status').textContent,/original prompt was kept/);
 }finally{globalThis.setTimeout=priorTimer}
});
test('successful rewrites survive setting changes, prompt edits, and closed dialogs',async()=>{
 const elements=new Map(),el=id=>{if(!elements.has(id))elements.set(id,{value:'',hidden:false,open:true,querySelectorAll:()=>[],scrollIntoView(){}});return elements.get(id)};
 const priorTimer=globalThis.setTimeout;globalThis.setTimeout=()=>0;
 let reply;const saved=new Map(),priorStorage=globalThis.localStorage;
 globalThis.localStorage={getItem:k=>saved.get(k),setItem:(k,v)=>saved.set(k,v)};
 try{
  await showImageStudio({$:el,api:async path=>{
   if(path.endsWith('/models'))return {minimax:{name:'MiniMax H3',max_refs:16}};
   if(path.includes('/resolve'))return {};
   if(path.includes('/jobs?'))return {items:[],total:0};
   if(path.endsWith('/rewrite'))return await new Promise(resolve=>reply=resolve);
  },esc:s=>s,modal(){},toast(){},getProject:()=>({id:'delivery-test'}),cacheAssets(){}});
  const type=text=>{el('#image-prompt').value=text;el('#image-prompt').oninput({target:{value:text}})};
  type('Original');let pending=el('#image-rewrite').onclick();
  el('#image-seed').oninput({target:{value:'123'}});reply({rewritten_prompt:'Finished'});await pending;
  assert.equal(el('#image-prompt').value,'Finished');
  pending=el('#image-rewrite').onclick();type('New manual edit');reply({rewritten_prompt:'Second candidate'});await pending;
  assert.equal(el('#image-prompt').value,'New manual edit');
  assert.equal(el('#image-rewrite-candidate').value,'Second candidate');
  await el('#image-apply-rewrite').onclick();assert.equal(el('#image-prompt').value,'Second candidate');
  pending=el('#image-rewrite').onclick();el('#modal').open=false;reply({rewritten_prompt:'Finished while closed'});await pending;
  const draft=JSON.parse(saved.get('frameforge-image-delivery-test'));
  assert.equal(draft.prompt,'Finished while closed');assert.equal(draft.rewriteCandidate,'Finished while closed');
 }finally{globalThis.setTimeout=priorTimer;globalThis.localStorage=priorStorage}
});
