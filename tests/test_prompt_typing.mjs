import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import fs from 'node:fs';
import {HELP,LEGACY_HELP,parsePrompt,joinPrompt,editPromptPart} from '../static/prompt-fields.js';
const source=fs.readFileSync(new URL('../static/app.js',import.meta.url),'utf8');
test('a typing burst updates status once and postpones recovery work',()=>{
 let status=0,serializations=0;const timers=new Map();let id=0;
 const context={dirty:false,localRecoveryTimer:null,saveTimer:null,
 setTimeout(fn,delay){timers.set(++id,{fn,delay});return id},clearTimeout(id){timers.delete(id)},
 protectLocalRecovery(){serializations++},updateSaveState(){status++},renderAll(){throw Error('Redraw while typing')},
 guard:fn=>fn,syncRecovery(){}};
 vm.createContext(context);vm.runInContext(source.slice(source.indexOf('function changed('),source.indexOf('function syncRecovery()')),context);
 for(let i=0;i<500;i++)context.changed(false);
 assert.equal(status,1);assert.equal(serializations,0);assert.equal(timers.size,2);
 for(const {fn,delay} of timers.values()){assert.equal(delay,1000);fn()}
 assert.equal(serializations,1);
});
test('structured typing updates the segment without writing or dispatching to hidden full prompt',()=>{
 let writes=0,changes=0;const label={before(){},after(){}};
 const full={closest:()=>label,dispatchEvent(){throw Error('Duplicate input handler')}};
 Object.defineProperty(full,'value',{set(){writes++}});
 const controls={'#prompt':full,'#prompt-full-mode':{setAttribute(){}},'#prompt-fields-mode':{setAttribute(){}}};
 let inputs=[];
 const context={HELP,LEGACY_HELP,parsePrompt,joinPrompt,editPromptPart,promptFieldMode:true,
 $:selector=>controls[selector],$$:()=>inputs,esc:String,checkpoint(){},guard:fn=>fn,openSceneWriter(){},changed(render){assert.equal(render,false);changes++},
 document:{createElement(){return {after(){},set innerHTML(value){if(value.includes('data-prompt-part'))inputs=[...value.matchAll(/data-prompt-part="(\d+)"/g)].map(m=>({dataset:{promptPart:m[1]},value:''}))}}}}};
 vm.createContext(context);vm.runInContext(source.slice(source.indexOf('function setupPromptFields('),source.indexOf('function motionSource(')),context);
 const segment={prompt:'summary: Original\n\noverall_soundscape: Wind'};
 context.setupPromptFields(segment);
 for(let i=0;i<200;i++){inputs[0].value='Edited '+i;inputs[0].oninput()}
 assert.match(segment.prompt,/summary: Edited 199/);assert.match(segment.prompt,/overall_soundscape: Wind/);
 assert.equal(writes,0);assert.equal(changes,200);
 controls['#prompt-full-mode'].onclick();assert.equal(writes,1);
});
