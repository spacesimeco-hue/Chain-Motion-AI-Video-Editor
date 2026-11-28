import {cancellableLLM} from './llm-request.js';
import {aspectRatios,resolutions,imageDimensions} from './image-size.js';
const drafts=new Map();
const active=['queued','preparing','submitting','running','recovering','cancelling'];
export async function showImageStudio(ctx){
 const {$,api,esc,modal,toast,getProject,cacheAssets,showAsset,showCloudSetup}=ctx;
 const pid=getProject().id,models=await api('/api/image-studio/models');
 let saved;try{saved=JSON.parse(localStorage.getItem('frameforge-image-'+pid))}catch{}
 const d=drafts.get(pid)||saved||{model:'minimax',prompt:'',refs:[],name:'',aspect:'1:1',resolution:4,seed:42,randomize_seed:true,inference:'local'};
 drafts.set(pid,d);
 const persist=()=>{try{localStorage.setItem('frameforge-image-'+pid,JSON.stringify(d))}catch{}};
 let assets=await api('/api/library/resolve',{ids:d.refs}),uploading=false,rewriting=false,previous=null;
 modal('Image Studio',`<div id="image-studio" class="image-studio"><div>
 <div class="row"><label class="field"><span>Model</span><select id="image-model">${Object.entries(models).map(([id,m])=>`<option value="${id}" ${d.model===id?'selected':''}>${esc(m.name)}</option>`).join('')}</select></label>
 <label class="field"><span>Inference</span><select id="image-target"><option value="local" ${d.inference==='local'?'selected':''}>Local ComfyUI</option><option value="cloud" ${d.inference==='cloud'?'selected':''}>Comfy Cloud</option></select></label></div>
 <button id="image-cloud-setup" class="small">Cloud setup</button><p id="image-mode" class="hint"></p>
 <label class="field"><span>Output name</span><input id="image-name" value="${esc(d.name)}" placeholder="Optional image name"></label>
 <label class="field"><span>Prompt</span><textarea id="image-prompt" rows="8" placeholder="Describe the image you want, or the changes to your references…">${esc(d.prompt)}</textarea></label>
 <section id="image-rewrite-result" hidden><h3>Rewritten prompt</h3><textarea id="image-rewrite-candidate" rows="5" readonly aria-label="Returned rewrite"></textarea><button id="image-apply-rewrite" class="small">Use this rewrite</button><p class="hint">The latest completed rewrite is retained here, even if you change settings while waiting.</p></section>
 <p id="image-error" class="job-error" role="alert" hidden></p>
 <div class="row"><button id="image-rewrite" class="small">✦ Rewrite prompt</button><button id="image-cancel-rewrite" class="small" hidden>Cancel</button><button id="image-undo-rewrite" class="small" hidden>Undo rewrite</button></div>
 <p class="hint">Rewriting uses the LLM configured in Scene Writer. The model guide changes automatically when references are added or removed.</p>
 <div class="row"><label class="field"><span>Aspect ratio</span><select id="image-aspect">${aspectRatios.map(r=>`<option value="${r}" ${d.aspect===r?'selected':''}>${r}</option>`).join('')}</select></label><label class="field"><span>Resolution</span><select id="image-resolution"></select></label></div><p id="image-size-summary" class="hint"></p>
 <label class="field"><span>Seed</span><input id="image-seed" type="number" min="0" max="9007199254740991" value="${d.seed}"></label><label class="check"><input id="image-random" type="checkbox" ${d.randomize_seed?'checked':''}> Randomize seed for each generation</label>
 <section id="image-reference-section"><h3>References <span id="image-ref-count"></span></h3>
 <button id="image-drop" class="image-drop" type="button">Drop reference images here or click to upload</button><input id="image-files" type="file" accept=".png,.jpg,.jpeg,.webp,.bmp" multiple hidden>
 <div id="image-refs" class="image-reference-grid"></div><details id="image-library"><summary>Choose from asset library</summary>
 <select id="image-library-scope" aria-label="Image Studio library"><option value="project">Current project</option><option value="shared">Shared library</option></select><input id="image-library-search" placeholder="Search reference images"><div id="image-library-items" class="image-reference-grid"></div><button id="image-library-more" class="small" hidden>Show more</button></details></section>
 <p id="image-status" role="status" class="hint"></p><button id="image-queue" class="primary">✦ Queue image</button></div>
 <div><h3>Generated images & jobs</h3><p class="hint">Results are saved in this project’s asset library. Queue several images and continue editing.</p><div id="image-jobs"></div><button id="image-jobs-more" class="small" hidden>Load older image jobs</button></div></div>`, '<button id="image-done" class="primary">Back to editor</button>');
 const root=$('#image-studio'),live=()=>$('#image-studio')===root&&$('#modal').open&&getProject().id===pid;
 const guard=fn=>async(...args)=>{
  if(live())$('#image-error').hidden=true;
  try{return await fn(...args)}catch(error){
   if(live()){const el=$('#image-error');el.textContent=error.message||'Request failed. Please try again.';el.hidden=false;el.scrollIntoView({block:'nearest'});}
   else toast(error.message||'Request failed.',true);
  }
 };
 const status=text=>{if(live())$('#image-status').textContent=text};
 const spec=()=>({...d,refs:d.model==='krea'?[]:[...d.refs],project_id:pid});
 const fingerprint=()=>JSON.stringify({prompt:d.prompt,model:d.model,refs:spec().refs,width:d.width,height:d.height});
 function showCandidate(){if(!live())return;$('#image-rewrite-result').hidden=!d.rewriteCandidate;$('#image-rewrite-candidate').value=d.rewriteCandidate||'';}
 function applyRewrite(){previous={before:d.prompt,after:d.rewriteCandidate};d.prompt=d.rewriteCandidate;persist();$('#image-prompt').value=d.prompt;$('#image-undo-rewrite').hidden=false;}
 $('#image-apply-rewrite').onclick=guard(()=>{if(d.rewriteCandidate)applyRewrite()});
 function renderRefs(){
  const m=models[d.model],editing=d.model!=='krea'&&d.refs.length>0;
  $('#image-mode').textContent=`${m.name} · ${editing?'Image editing':'Text to image'} · ${editing?'image-edit':'text-to-image'} prompt guide`;
  $('#image-reference-section').hidden=d.model==='krea';
  $('#image-ref-count').textContent=`${d.refs.length}/${m.max_refs}`;
  $('#image-refs').innerHTML=d.refs.map((id,i)=>`<div><img src="/api/assets/${id}/file?thumbnail=true" alt="Reference ${i+1}"><span>${d.model==='minimax'?'Picture':'Image'} ${i+1}</span><button class="small" data-image-remove="${i}" aria-label="Remove reference ${i+1}">×</button></div>`).join('');
  root.querySelectorAll('[data-image-remove]').forEach(b=>b.onclick=()=>{d.refs.splice(Number(b.dataset.imageRemove),1);renderRefs()});
  const excess=d.model!=='krea'&&d.refs.length>m.max_refs;
  $('#image-model').disabled=uploading;
  $('#image-queue').disabled=uploading||excess;
  $('#image-rewrite').disabled=uploading||rewriting||excess;
  if(excess)status(`Remove references to meet the ${m.max_refs}-image limit.`);
 }
 function add(a){
  if(d.model==='krea')throw Error('Krea2 is text-to-image only.');
  if(a.kind!=='image')throw Error('Use image references only.');
  if(d.refs.includes(a.id))return;
  if(d.refs.length>=models[d.model].max_refs)throw Error('All reference slots are filled.');
  assets[a.id]=a;cacheAssets([a]);d.refs.push(a.id);renderRefs();
 }
 async function upload(files){
  if(uploading)throw Error('Wait for the current upload.');
  if(d.model==='krea'||files.length+d.refs.length>models[d.model].max_refs)throw Error('Too many references for this model.');
  if(files.some(f=>! /\.(png|jpe?g|webp|bmp)$/i.test(f.name)))throw Error('Choose PNG, JPEG, WebP or BMP images.');
  uploading=true;renderRefs();status('Uploading references…');
  try{for(const file of files){const form=new FormData();form.append('file',file);const a=await api('/api/assets?'+new URLSearchParams({project_id:pid}),form);if(!live())return;add(a)}status('References added.');}
  finally{uploading=false;if(live()){renderRefs();$('#image-files').value=''}}
 }
 $('#image-drop').onclick=()=>$('#image-files').click();
 $('#image-files').onchange=guard(e=>upload([...e.target.files]));
 $('#image-drop').ondragover=e=>{e.preventDefault();e.dataTransfer.dropEffect='copy'};
 $('#image-drop').ondrop=guard(async e=>{e.preventDefault();const id=e.dataTransfer.getData('application/frameforge-asset');if(id){const result=await api('/api/library/resolve',{ids:[id]});if(!result[id])throw Error('Reference not found.');add(result[id])}else await upload([...e.dataTransfer.files])});
 function updateSize(reset=false){
  const sizes=resolutions(d.model);
  if(reset||!sizes.includes(d.resolution))d.resolution=d.model==='minimax'?4:1;
  d.aspect=d.aspect||'1:1';
  $('#image-resolution').innerHTML=sizes.map(n=>`<option value="${n}" ${d.resolution===n?'selected':''}>${n} ${d.model==='minimax'?'MP':'K'}</option>`).join('');
  Object.assign(d,imageDimensions(d.model,d.aspect,d.resolution));
  $('#image-size-summary').textContent=`${d.width} × ${d.height} px · ${(d.width*d.height/1e6).toFixed(2)} MP · ${d.model==='minimax'?'4–20 MP total area':'0.5–4K longest edge'} · dimensions rounded to multiples of 32`;
 }
 $('#image-model').onchange=e=>{const wasMP=d.model==='minimax';d.model=e.target.value;updateSize(wasMP!==(d.model==='minimax'));renderRefs()};
 $('#image-aspect').onchange=e=>{d.aspect=e.target.value;updateSize()};
 $('#image-resolution').onchange=e=>{d.resolution=Number(e.target.value);updateSize()};
 $('#image-target').onchange=e=>d.inference=e.target.value;
 for(const key of ['prompt','name','seed'])$('#image-'+key).oninput=e=>{d[key]=key==='seed'?Number(e.target.value):e.target.value};
 $('#image-random').onchange=e=>d.randomize_seed=e.target.checked;
 $('#image-cloud-setup').onclick=guard(showCloudSetup);
 $('#image-done').onclick=()=>{persist();$('#modal').close()};
 $('#image-rewrite').onclick=guard(async()=>{
  const original=d.prompt,before=fingerprint();rewriting=true;renderRefs();status('Rewriting with the Scene Writer LLM…');
  try{const result=await cancellableLLM(api,'/api/image-studio/rewrite',spec(),$('#image-cancel-rewrite'));
   if(typeof result.rewritten_prompt!=='string'||!result.rewritten_prompt.trim())throw Error('The server returned no rewritten prompt. Your original prompt was kept.');
   d.rewriteCandidate=result.rewritten_prompt;persist();showCandidate();
   if(fingerprint()===before){
    previous={before:original,after:result.rewritten_prompt};d.prompt=result.rewritten_prompt;persist();
    if(live()){$('#image-prompt').value=d.prompt;$('#image-undo-rewrite').hidden=false;status('Prompt rewritten. Review it before generating.');}
   }else status('Rewrite ready below. Your edited prompt was kept; choose Use this rewrite to replace it.');
   if(!live())toast('Image rewrite saved. Reopen Image Studio to review it.');
  }catch(e){if(e.name!=='AbortError'){status('Rewrite failed. Your original prompt was kept.');throw e;}status('Cancelled. Your prompt was kept. The remote model may finish in the background.');}
  finally{rewriting=false;if(live())renderRefs()}
 });
 $('#image-undo-rewrite').onclick=guard(()=>{if(!previous||d.prompt!==previous.after)throw Error('The rewritten prompt was edited; keeping your changes.');d.prompt=previous.before;$('#image-prompt').value=d.prompt;previous=null;$('#image-undo-rewrite').hidden=true});
 $('#image-queue').onclick=guard(async()=>{
  $('#image-queue').disabled=true;
  try{const job=await api('/api/image-studio/queue',spec());status(`Queued ${job.name} · seed ${job.spec.seed}`);await poll();void ctx.refresh();}
  finally{if(live())renderRefs()}
 });
 let pages=[],pageTotal=0,queryId=0,searchTimer;
 const loadLibrary=async(more=false)=>{
  const ticket=++queryId;
  const result=await api('/api/library/assets?'+new URLSearchParams({project_id:pid,scope:$('#image-library-scope').value,kind:'image',search:$('#image-library-search').value,offset:more?pages.length:0,limit:30}));
  if(!live()||ticket!==queryId)return;
  pages=more?[...pages,...result.items]:result.items;pageTotal=result.total;cacheAssets(result.items);
  for(const a of result.items)assets[a.id]=a;
  $('#image-library-items').innerHTML=pages.map(a=>`<button type="button" data-image-pick="${a.id}" title="${esc(a.name)}"><img loading="lazy" src="/api/assets/${a.id}/file?thumbnail=true" alt="${esc(a.name)}"></button>`).join('');
  root.querySelectorAll('[data-image-pick]').forEach(b=>b.onclick=guard(()=>add(assets[b.dataset.imagePick])));
  $('#image-library-more').hidden=pages.length>=pageTotal;
 };
 $('#image-library').ontoggle=()=>{if($('#image-library').open&&!pages.length)void guard(()=>loadLibrary())()};
 $('#image-library-scope').onchange=guard(()=>loadLibrary());
 $('#image-library-search').oninput=()=>{++queryId;clearTimeout(searchTimer);searchTimer=setTimeout(guard(()=>loadLibrary()),200)};
 $('#image-library-more').onclick=guard(()=>loadLibrary(true));
 let jobs=[],jobTotal=0,polling=false;
 async function poll(more=false){
  if(!live()||polling)return;polling=true;
  try{const page=await api('/api/library/jobs?'+new URLSearchParams({project_id:pid,kind:'image',offset:more?jobs.length:0,limit:20}));if(!live())return;
   jobs=[...new Map([...jobs,...page.items].map(j=>[j.id,j])).values()].sort((a,b)=>b.created-a.created);jobTotal=page.total;
   $('#image-jobs').innerHTML=jobs.map(j=>`<article class="job"><strong>${esc(j.name)}</strong><span class="badge ${esc(j.status)}">${esc(j.status)}</span><p class="hint">${esc(j.stage||'')} ${j.progress==null?'':Math.round(j.progress)+'%'} · ${j.inference==='cloud'?'Cloud':'Local'} · seed ${j.spec?.seed??''}</p>${j.error?`<p class="job-error">${esc(j.error)}</p>`:''}${active.includes(j.status)?`<button class="small" data-image-cancel="${j.id}">Cancel job</button>`:''}${(j.results||[]).map(id=>`<div class="image-studio-result"><button data-image-result="${id}"><img loading="lazy" src="/api/assets/${id}/file?thumbnail=true" alt="Generated image"></button><a href="/api/assets/${id}/file" download="generated-image.png">Download</a><button class="small" data-image-reuse="${id}">Use as reference</button></div>`).join('')}</article>`).join('')||'<p class="hint">No image generations in this project yet.</p>';
   $('#image-jobs-more').hidden=jobs.length>=jobTotal;
   root.querySelectorAll('[data-image-cancel]').forEach(b=>b.onclick=guard(async()=>{await api('/api/jobs/'+b.dataset.imageCancel+'/cancel',{});await poll()}));
   root.querySelectorAll('[data-image-result]').forEach(b=>b.onclick=guard(()=>showAsset(b.dataset.imageResult)));
   root.querySelectorAll('[data-image-reuse]').forEach(b=>{b.disabled=d.model==='krea';b.onclick=guard(async()=>{const data=await api('/api/library/resolve',{ids:[b.dataset.imageReuse]});add(data[b.dataset.imageReuse])})});
  }finally{polling=false}
 }
 $('#image-jobs-more').onclick=guard(()=>poll(true));
 updateSize();renderRefs();showCandidate();await poll();
 const tick=async()=>{if(!live())return;try{await poll()}catch(e){status(e.message)}finally{if(live())setTimeout(tick,3000)}};
 setTimeout(tick,3000);
}
