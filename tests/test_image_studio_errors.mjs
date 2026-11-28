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
