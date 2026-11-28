// Every caller retains its draft. Abort immediately and reject late responses too.
export async function cancellableLLM(api,path,body,button) {
 const controller=new AbortController();
 const bytes=crypto.getRandomValues(new Uint8Array(16));
 const requestId=[...bytes].map(b=>b.toString(16).padStart(2,'0')).join('');
 if(button){button.hidden=false;button.disabled=false;button.onclick=()=>{
  controller.abort();button.disabled=true;
  void api('/api/llm/cancel',{request_id:requestId}).catch(()=>{});
 };}
 try {
  const result=await api(path,body,'POST',{signal:controller.signal,headers:{'X-LLM-Request':requestId}});
  if(controller.signal.aborted)throw new DOMException('Request cancelled','AbortError');
  return result;
 }finally{if(button){button.hidden=true;button.onclick=null;}}
}
