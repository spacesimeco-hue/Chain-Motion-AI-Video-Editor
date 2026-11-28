import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import fs from 'node:fs';
const source=fs.readFileSync(new URL('../static/app.js',import.meta.url),'utf8');
test('concurrent recovery callers share one writer and save edits made in flight',async()=>{
 const project={id:'p',version:0,scenes:[]};let pending=[],requests=0,active=0,peak=0;
 const context={project,savedProject:structuredClone(project),state:{projects:{}},dirty:true,saving:false,recoveryPromise:null,
 saveTimer:null,clearTimeout,protectLocalRecovery(){},clone:structuredClone,localStorage:{removeItem(){}},updateSaveState(){},
 api:async(path,snapshot)=>{requests++;active++;peak=Math.max(peak,active);await new Promise(r=>pending.push(r));active--;return {...snapshot,version:snapshot.version+1};}};
 vm.createContext(context);vm.runInContext(source.slice(source.indexOf('function syncRecovery()'),source.indexOf('function edit(')),context);
 const a=context.syncRecovery(),b=context.syncRecovery();assert.equal(a,b);
 project.name='Typed while saving';pending.shift()();await new Promise(r=>setImmediate(r));
 assert.equal(requests,2);pending.shift()();await a;
 assert.equal(peak,1);assert.equal(context.dirty,false);assert.equal(project.version,2);
});
test('recovery failure remains dirty and allows a later retry',async()=>{
 const context={dirty:true,recoveryPromise:null,saveTimer:null,clearTimeout,pushRecovery:async()=>{throw Error('Offline')}};
 vm.createContext(context);vm.runInContext(source.slice(source.indexOf('function syncRecovery()'),source.indexOf('async function pushRecovery()')),context);
 await assert.rejects(context.syncRecovery(),/Offline/);assert.equal(context.dirty,true);
 context.pushRecovery=async()=>{context.dirty=false};await context.syncRecovery();assert.equal(context.dirty,false);
});
test('stale polling cannot roll back a saved project; focused properties defer replacement',async()=>{
 let focused=true,renders=0;
 const project={id:'p',version:2};
 const context={project,state:{projects:{p:project},revision:'r2',assets_revision:'a'},refreshing:false,dirty:false,saving:false,modalType:'',
 editorStateURL:()=>"/api/state",document:{activeElement:{}},$:()=>({contains:()=>focused}),clone:structuredClone,
 renderAll(){renders++},renderHeader(){},renderAssets(){},api:async()=>({projects:{p:{id:'p',version:1}},revision:'r1',assets_revision:'a'})};
 vm.createContext(context);vm.runInContext(source.slice(source.indexOf('async function refresh()'),source.indexOf('async function checkConnection()')),context);
 await context.refresh();assert.equal(context.project.version,2);assert.equal(context.state.revision,'r2');
 context.api=async()=>({projects:{p:{id:'p',version:3}},revision:'r3',assets_revision:'a'});
 await context.refresh();assert.equal(context.project.version,2);assert.equal(renders,0);
 focused=false;context.api=async()=>({unchanged:true});await context.refresh();assert.equal(context.project.version,3);assert.equal(renders,1);
});
