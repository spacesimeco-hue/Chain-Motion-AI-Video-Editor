import test from 'node:test';
import assert from 'node:assert/strict';
import vm from 'node:vm';
import fs from 'node:fs';
const source=fs.readFileSync(new URL('../static/app.js',import.meta.url),'utf8');
test('asset paging ignores stale search responses and loads only the requested page',async()=>{
 let pending=[],renders=0;
 const c={project:{id:'p'},state:{assets:{},assets_revision:'r'},libraryScope:'project',libraryPage:{items:[]},libraryRequest:0,libraryKey:'',filter:'all',folder:'',search:'first',URLSearchParams,
 api:path=>new Promise(resolve=>pending.push({path,resolve})),renderLoadedAssets(){renders++},toast(){throw Error('Unexpected error')}};
 vm.createContext(c);vm.runInContext(source.slice(source.indexOf('async function loadAssetPage('),source.indexOf('function renderAssets()')),c);
 const first=c.loadAssetPage();c.search='second';const second=c.loadAssetPage();
 pending[1].resolve({items:[{id:'second'}],total:2,folders:[]});await second;
 pending[0].resolve({items:[{id:'first'}],total:9,folders:[]});await first;
 assert.equal(c.libraryPage.items[0].id,'second');assert.equal(c.state.assets.first,undefined);assert.equal(renders,1);
 const more=c.loadAssetPage(true);assert.match(pending[2].path,/offset=1/);assert.match(pending[2].path,/limit=60/);
 pending[2].resolve({items:[{id:'next'}],total:2,folders:[]});await more;
 assert.equal(c.libraryPage.items.length,2);
});
test('history refresh keeps previously loaded older rows while updating status',async()=>{
 const c={project:{id:'p'},historyItems:[{id:'old',created:1,status:'completed'},{id:'new',created:2,status:'running'}],historyTotal:2,historyCompleted:1,historyRequest:0,URLSearchParams,
 api:async()=>({items:[{id:'new',created:2,status:'completed'}],total:2,completed:2})};
 vm.createContext(c);vm.runInContext(source.slice(source.indexOf('async function loadHistory('),source.indexOf('function bindJobs()')),c);
 await c.loadHistory(false,true);assert.equal(c.historyItems.length,2);assert.equal(c.historyItems[0].status,'completed');assert.equal(c.historyCompleted,2);
});
