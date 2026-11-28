"""Cancel local LLM requests and discard any late upstream response."""
import contextvars
import re
import threading
import time
import requests

current = contextvars.ContextVar('llm_request', default=None)
_lock = threading.Lock()
_requests = {}

class Cancelled(ValueError):
    pass

def event_for(request_id):
    if not re.fullmatch(r'[a-zA-Z0-9-]{16,80}',request_id): raise ValueError('Invalid LLM request ID')
    with _lock:
        now=time.monotonic()
        for key,(created,_) in list(_requests.items()):
            if now-created>1800: _requests.pop(key,None)
        if request_id not in _requests:
            if len(_requests)>=512: raise ValueError('Too many language-model requests; retry later.')
            _requests[request_id]=(now,threading.Event())
        return _requests[request_id][1]

def cancel(request_id):
    event_for(request_id).set()

def check():
    event=current.get()
    if event is not None and event.is_set(): raise Cancelled('Language-model request cancelled.')

def post(*args, **kwargs):
    event=current.get()
    if event is None: return requests.post(*args,**kwargs)
    check()
    done=threading.Event();out={}
    def send():
        try:
            response=requests.post(*args,**kwargs)
            out['response']=response
            if event.is_set(): response.close()
        except Exception as error: out['error']=error
        finally: done.set()
    threading.Thread(target=send,daemon=True).start()
    while not done.wait(.1): check()
    if event.is_set():
        if 'response' in out: out['response'].close()
        check()
    if 'error' in out: raise out['error']
    return out['response']
