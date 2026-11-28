"""Image Studio graphs derived from the user-supplied API workflows."""
import copy
import json
import math
import secrets
from pathlib import Path
from PIL import Image, ImageOps
from . import llm_requests
from .image_models import DEFAULT_IMAGE_MODELS, LOADER_INPUTS
from .scene_writer import endpoint_url
from .prompt_enhancer import image_content

ROOT=Path(__file__).resolve().parent.parent/'Work Flows'
MODELS={
 'minimax':dict(name='MiniMax H3',max_refs=16,edit='image_minimax_h3_image_edit.json',text='image_minimax_h3_image_t2i.json',edit_guide='minimax H3 Image Edit prompt writing guide',text_guide='minimax H3 Text to Image prompt writing guide'),
 'qwen':dict(name='Qwen 2.1',max_refs=10,edit='image_qwen_image_2_1_image_edit.json',text='image_qwen_image_2_1_image_edit.json',edit_guide='Qwen2-1Image Edit Prompting Guide',text_guide='Qwen2-1Text to Image Prompting Guide'),
 'krea':dict(name='Krea2 Turbo',max_refs=0,text='image_krea2_turbo_t2i.json',text_guide='Krea2 Prompting Guide')}

def specification(body, assets, *, for_rewrite=False):
    model=body.get('model','minimax')
    if model not in MODELS: raise ValueError('Choose MiniMax H3, Qwen 2.1 or Krea2.')
    refs=body.get('refs',[])
    if not isinstance(refs,list) or len(refs)>MODELS[model]['max_refs'] or any(not isinstance(a,str) or assets.get(a,{}).get('kind')!='image' for a in refs):
        raise ValueError(f"{MODELS[model]['name']} supports up to {MODELS[model]['max_refs']} image references.")
    prompt=body.get('prompt','')
    if not isinstance(prompt,str) or not prompt.strip() or len(prompt)>30000: raise ValueError('Enter an image prompt (up to 30,000 characters).')
    if for_rewrite:
        # Rewriting does not allocate an image; tolerate drafts from older tabs.
        return dict(model=model,refs=refs[:],prompt=prompt.strip(),width=body.get('width',1024),height=body.get('height',1024))
    default=2016 if model=='minimax' else 1024
    width,height=body.get('width',default),body.get('height',default)
    if any(not isinstance(v,int) or isinstance(v,bool) or not 32<=v<=8192 or v%32 for v in (width,height)):
        raise ValueError('Image dimensions must be multiples of 32 pixels.')
    if model=='minimax':
        if not 4_000_000<=width*height<=20_000_000:
            raise ValueError('MiniMax H3 image resolution must be between 4 and 20 MP.')
    elif not 512<=max(width,height)<=4096:
        raise ValueError('Qwen and Krea resolution must be 0.5–4K (512–4096 pixels on the longest edge).')
    randomize=body.get('randomize_seed',True)
    if not isinstance(randomize,bool): raise ValueError('Randomize seed must be true or false.')
    seed=secrets.randbelow(2**53) if randomize else body.get('seed',42)
    if not isinstance(seed,int) or isinstance(seed,bool) or not 0<=seed<2**53: raise ValueError('Invalid seed.')
    return dict(model=model,refs=refs[:],prompt=prompt.strip(),width=width,height=height,seed=seed)

def guide_for(model,refs):
    return MODELS[model]['edit_guide' if refs else 'text_guide']

def graph(spec,images,prefix,models=None):
    model=spec['model'];edit=bool(images)
    if len(images)>MODELS[model]['max_refs']: raise ValueError('Too many image references.')
    g=copy.deepcopy(json.loads((ROOT/MODELS[model]['edit' if edit else 'text']).read_text()))
    if model=='minimax':
        conditioning,sampler,save=('32','38','9') if edit else ('23:5','23:7','9')
        g[conditioning]['inputs'].update(prompt=spec['prompt'],width=spec['width'],height=spec['height'])
        for key in list(g[conditioning]['inputs']):
            if key.startswith('images.'): del g[conditioning]['inputs'][key]
        for i,path in enumerate(images,1):
            load=f'reference_{i}';resize=f'reference_resize_{i}';align=f'reference_align_{i}'
            g[load]=dict(class_type='LoadImage',inputs=dict(image=path))
            g[resize]=dict(class_type='ResizeImageMaskNode',inputs={'input':[load,0],'resize_type':'scale total pixels','resize_type.megapixels':16,'scale_method':'area'})
            g[align]=dict(class_type='ResizeImageMaskNode',inputs={'input':[resize,0],'resize_type':'scale to multiple','resize_type.multiple':32,'scale_method':'area'})
            g[conditioning]['inputs'][f'images.image_{i}']=[align,0]
    elif model=='qwen':
        conditioning,sampler,save='459:474','459:458','461'
        g[conditioning]['inputs']['prompt']=spec['prompt']
        for key in list(g[conditioning]['inputs']):
            if key.startswith('images.'): del g[conditioning]['inputs'][key]
        for i,path in enumerate(images,1):
            key=f'reference_{i}';g[key]=dict(class_type='LoadImage',inputs=dict(image=path))
            g[conditioning]['inputs'][f'images.image_{i}']=[key,0]
        # Explicit dimensions use the workflow's supplied empty-latent branch.
        g['459:456']['inputs'].update(width=spec['width'],height=spec['height'])
        g[sampler]['inputs']['latent_image']=['459:456',0]
    else:
        sampler,save='30:3','29'
        g['30:6']['inputs']['text']=spec['prompt']
        g[sampler]['inputs']['model']=['30:10',0] # Supplied Darkbrush switch is off.
        g['30:5']['inputs'].update(width=spec['width'],height=spec['height'])
    g[sampler]['inputs']['seed']=spec['seed']
    g[save]['inputs']['filename_prefix']=prefix
    # Only retain dependencies of the output. Rewriting happens through Scene Writer's LLM.
    keep=set()
    def visit(key):
        if key in keep:return
        keep.add(key)
        for value in g[key]['inputs'].values():
            if isinstance(value,list) and len(value)==2 and isinstance(value[0],str) and value[0] in g:visit(value[0])
    visit(save)
    result={key:{'class_type':g[key]['class_type'],'inputs':g[key]['inputs']} for key in g if key in keep}
    filenames={**DEFAULT_IMAGE_MODELS,**(models or {})}
    for node in result.values():
        for role,(kind,field) in LOADER_INPUTS.items():
            if node['class_type']==kind:
                node['inputs'][field]=filenames[f'image_{model}_{role}']
    return result

def rewrite(config,spec,store):
    if not config.get('model'):raise ValueError('Configure a language model in Scene Writer first.')
    guide=guide_for(spec['model'],spec['refs'])
    system=(ROOT/guide).read_text()+'\n\nReturn only the finished image prompt in the format required by this guide. Do not include reasoning or commentary.'
    content=[dict(type='text',text=f"User image request: {spec['prompt']}\nUser Aspect Ratio Selection: {spec['width']}:{spec['height']}")]
    with store.lock:assets={aid:copy.deepcopy(store.data['assets'][aid]) for aid in spec['refs']}
    for i,aid in enumerate(spec['refs'],1):
        path=store.asset_path(assets[aid])
        with Image.open(path) as im:
            im=ImageOps.exif_transpose(im);w,h=im.size;divisor=math.gcd(w,h)
        tag=f'<Picture {i}>' if spec['model']=='minimax' else f'<image{i}>'
        content.extend([dict(type='text',text=f'Reference Media: {tag}; aspect_ratio {w//divisor}:{h//divisor}'),image_content(path)])
    payload=dict(model=config['model'],stream=False,messages=[dict(role='system',content=system),dict(role='user',content=content)])
    if config.get('max_tokens') is not None:payload['max_tokens']=config['max_tokens']
    headers={'Content-Type':'application/json'}
    if config.get('api_key'):headers['Authorization']='Bearer '+config['api_key']
    import requests
    try:response=llm_requests.post(endpoint_url(config.get('endpoint','')),json=payload,headers=headers,timeout=(10,900),allow_redirects=False)
    except requests.RequestException as error:raise ValueError('Cannot reach the Scene Writer language model.') from error
    if response.status_code!=200:raise ValueError(f'Language model returned HTTP {response.status_code}. Check its configuration and image support.')
    try:
        choice=response.json()['choices'][0]
        if choice.get('finish_reason')=='length':
            raise ValueError('The rewrite was cut short. Increase the response limit in Scene Writer or on the LLM server and retry.')
        if choice.get('finish_reason')=='content_filter':
            raise ValueError('The language model declined to return a rewrite.')
        prompt=parse_rewrite(choice['message']['content'])
    except (KeyError,IndexError,TypeError,AttributeError) as error:
        raise ValueError('The LLM response did not contain a finished prompt. Your original prompt was kept.') from error
    llm_requests.check()
    return dict(rewritten_prompt=prompt.strip(),guide=guide)


def parse_rewrite(content):
    """Accept the prose or JSON formats requested by the supplied model guides."""
    import re
    if isinstance(content,list):
        content='\n'.join(part.get('text','') for part in content if isinstance(part,dict) and part.get('type')=='text')
    if not isinstance(content,str):raise ValueError('The LLM returned no prompt text. Your original prompt was kept.')
    text=content.strip()
    text=re.sub(r'<think>.*?</think>', '', text, flags=re.S).strip()
    if '<think>' in text:raise ValueError('The LLM returned unfinished reasoning instead of a prompt.')
    if text.startswith('```') and text.endswith('```'):
        text='\n'.join(text.splitlines()[1:-1]).strip()
    if text.startswith(('{','[')):
        try:
            result=json.loads(text)
            text=result.get('rewritten_prompt',result.get('expanded_caption')) if isinstance(result,dict) else None
        except ValueError as error:
            raise ValueError('The LLM returned incomplete JSON. Your original prompt was kept; retry the rewrite.') from error
    if not isinstance(text,str) or not text.strip() or len(text)>30000:
        raise ValueError('The LLM returned an empty or invalid prompt. Your original prompt was kept.')
    return text.strip()
