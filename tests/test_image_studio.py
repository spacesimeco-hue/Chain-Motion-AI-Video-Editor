import copy
import json
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock,patch
from PIL import Image
from editor import image_studio as studio,server,llm_requests
from editor.store import Store
from editor.comfy import JobRunner

class ImageStudioTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(self.tmp.name);self.addCleanup(self.s._close_db)
        self.pid=next(iter(self.s.data['projects']))
        self.assets={str(i):dict(id=str(i),kind='image') for i in range(17)}

    def test_reference_limits_and_mode_guides(self):
        for model,maximum in [('minimax',16),('qwen',10),('krea',0)]:
            for count in [0,maximum]:
                spec=studio.specification(dict(model=model,refs=list(self.assets)[:count],prompt='Test',randomize_seed=False,seed=7),self.assets)
                self.assertEqual(spec['seed'],7)
                guide=studio.guide_for(model,spec['refs'])
                self.assertTrue((studio.ROOT/guide).exists())
                if model!='krea':self.assertIn('Edit' if count else 'Text to Image',guide)
            with self.assertRaises(ValueError):studio.specification(dict(model=model,refs=list(self.assets)[:maximum+1],prompt='Test'),self.assets)

    def test_rewrite_accepts_guide_formats_and_rejects_incomplete_results(self):
        for content in ['A finished image prompt.', '```text\nA finished image prompt.\n```', '<think>Plan</think>A finished image prompt.', '{"rewritten_prompt":"A finished image prompt."}', [{"type":"text","text":"A finished image prompt."}]]:
            self.assertEqual(studio.parse_rewrite(content),'A finished image prompt.')
        for content in ['', '{"rewritten_prompt":', '{"other":"value"}', '<think>unfinished']:
            with self.assertRaises(ValueError):studio.parse_rewrite(content)
        body=dict(model='minimax',prompt='Improve this',refs=['0'],width=1024,height=1024)
        self.assertEqual(studio.specification(body,self.assets,for_rewrite=True)['refs'],['0'])
        with self.assertRaises(ValueError):studio.specification(body,self.assets)

    def test_lan_rewrite_delivers_plain_text_model_reply(self):
        import asyncio
        from starlette.requests import Request
        from starlette.responses import JSONResponse
        response=Mock(status_code=200)
        response.json.return_value={'choices':[{'message':{'content':'A polished image prompt.'},'finish_reason':'stop'}]}
        request=Request(dict(type='http',method='POST',scheme='http',path='/api/image-studio/rewrite',root_path='',query_string=b'',headers=[(b'host',b'192.168.88.10:8787'),(b'origin',b'http://192.168.88.10:8787'),(b'x-llm-request',b'lan-rewrite-test-123456')],server=('192.168.88.10',8787),client=('192.168.88.20',5000)))
        async def exercise():
            async def handler(request):
                return JSONResponse(await asyncio.to_thread(server.image_rewrite,dict(model='minimax',prompt='A scene',width=1024,height=1024)))
            result=await server.local_only(request,handler)
            self.assertEqual(result.status_code,200)
            self.assertEqual(json.loads(result.body)['rewritten_prompt'],'A polished image prompt.')
        with patch.object(server,'store',self.s),patch.object(server.app.state,'hosting',Mock(lan=True),create=True),patch('editor.scene_writer.read_config',return_value=dict(endpoint='http://localhost:1234',model='vision-llm')),patch('editor.image_studio.llm_requests.post',return_value=response):
            asyncio.run(exercise())

    def test_custom_image_model_files_and_persistence(self):
        from editor.image_models import DEFAULT_IMAGE_MODELS, LOADER_INPUTS
        overrides={key:'custom/'+key+'.safetensors' for key in DEFAULT_IMAGE_MODELS}
        with patch.object(server,'store',self.s):
            server.settings(dict(comfy_url='http://localhost:8188',models=overrides))
            job=server.queue_image(dict(project_id=self.pid,model='minimax',prompt='Test'))
        self.s.data['settings']['models']['image_minimax_model']='later.safetensors'
        self.assertEqual(job['models']['image_minimax_model'],overrides['image_minimax_model'])
        for model in ['minimax','qwen','krea']:
            for refs in ([[],['ref.png']] if model!='krea' else [[]]):
                g=studio.graph(dict(model=model,width=2016,height=2016,prompt='Test',seed=1),refs,'test',overrides)
                for role,(kind,field) in LOADER_INPUTS.items():
                    values=[n['inputs'][field] for n in g.values() if n['class_type']==kind]
                    self.assertEqual(values,[overrides[f'image_{model}_{role}']])
        restored=Store(self.tmp.name)
        try:self.assertEqual(restored.data['settings']['models']['image_qwen_vae'],overrides['image_qwen_vae'])
        finally:restored._close_db()

    def test_model_resolution_ranges(self):
        for model in ['minimax','qwen','krea']:
            valid=[(2016,2016),(6304,3168)] if model=='minimax' else [(512,224),(4096,2304)]
            invalid=[(1024,1024),(4480,4480)] if model=='minimax' else [(480,480),(4128,1024),(513,512)]
            for width,height in valid:
                spec=studio.specification(dict(model=model,prompt='Test',width=width,height=height),{})
                self.assertEqual((spec['width'],spec['height']),(width,height))
            for width,height in invalid:
                with self.assertRaises(ValueError):
                    studio.specification(dict(model=model,prompt='Test',width=width,height=height),{})

    def test_graphs_use_supplied_models_samplers_and_only_requested_images(self):
        for model,counts,steps in [('minimax',[0,16],6),('qwen',[0,10],25),('krea',[0],8)]:
            for count in counts:
                spec=dict(model=model,prompt='My image',seed=999,width=640,height=384)
                g=studio.graph(spec,[f'user-{i}.png' for i in range(count)],'unique')
                types=[n['class_type'] for n in g.values()]
                self.assertNotIn('TextGenerate',types);self.assertNotIn('TextGenerateV2',types);self.assertNotIn('ImageCompare',types)
                sampler=next(n['inputs'] for n in g.values() if n['class_type']=='KSampler')
                self.assertEqual((sampler['steps'],sampler['seed']),(steps,999))
                self.assertEqual(sum(t=='LoadImage' for t in types),count)
                self.assertIn('My image',json.dumps(g));self.assertIn('640',json.dumps(g))
                for node in g.values():
                    for value in node['inputs'].values():
                        if isinstance(value,list):self.assertIn(value[0],g)
                original=json.loads((studio.ROOT/studio.MODELS[model]['edit' if count else 'text']).read_text())
                actual=next(n['inputs']['unet_name'] for n in g.values() if n['class_type']=='UNETLoader')
                self.assertIn(actual,[n['inputs']['unet_name'] for n in original.values() if n['class_type']=='UNETLoader'])

    def test_queue_cloud_and_local_preserve_settings_and_result_membership(self):
        with patch.object(server,'store',self.s),patch('editor.cloud.CloudComfy'):
            original=copy.deepcopy(self.s.data['settings'])
            for target in ['local','cloud']:
                job=server.queue_image(dict(project_id=self.pid,model='krea',prompt='A landscape',inference=target,randomize_seed=False,seed=5))
                self.assertEqual(job['inference'],target);self.assertEqual(job['kind'],'image')
                self.assertEqual(self.s.data['settings'],original)
            job['status']='recovering'
            c=Mock();c.download.side_effect=lambda info,path:Image.new('RGB',(16,16)).save(path)
            runner=JobRunner(self.s,server.add_asset)
            with patch.object(runner,'client',return_value=c),patch.object(runner,'open_ws',return_value=None),patch.object(runner,'monitor',return_value={'outputs':{'9':{'images':[{'filename':'result.png'}]}}}):runner.run(job)
            saved=self.s.data['assets'][self.s.data['jobs'][-1]['results'][0]]
            self.assertEqual(saved['kind'],'image');self.assertIn(self.pid,saved['project_ids'])
            self.assertFalse(saved['shared'])

    def test_rewrite_uses_selected_guide_and_scene_writer_model(self):
        response=Mock(status_code=200);response.json.return_value={'choices':[{'message':{'content':'{"rewritten_prompt":"Finished prompt"}'},'finish_reason':'stop'}]}
        for model in studio.MODELS:
            spec=dict(model=model,refs=[],prompt='Make an image',width=1024,height=1024)
            with patch('editor.image_studio.llm_requests.post',return_value=response) as post:
                result=studio.rewrite(dict(endpoint='http://localhost:1234',model='configured-llm'),spec,self.s)
            payload=post.call_args.kwargs['json']
            self.assertEqual(payload['model'],'configured-llm')
            self.assertTrue(payload['messages'][0]['content'].startswith((studio.ROOT/studio.guide_for(model,[])).read_text()))
            self.assertEqual(result['rewritten_prompt'],'Finished prompt')

    def test_cancelling_llm_returns_early_and_closes_late_response(self):
        event=threading.Event();token=llm_requests.current.set(event);self.addCleanup(llm_requests.current.reset,token)
        release=threading.Event();started=threading.Event();response=Mock()
        def slow(*args,**kwargs):started.set();release.wait(2);return response
        def cancel():started.wait(1);event.set()
        threading.Thread(target=cancel,daemon=True).start()
        with patch('editor.llm_requests.requests.post',side_effect=slow):
            begin=time.monotonic()
            with self.assertRaises(llm_requests.Cancelled):llm_requests.post('http://localhost')
            self.assertLess(time.monotonic()-begin,1)
            release.set()
            for _ in range(100):
                if response.close.called:break
                time.sleep(.01)
            response.close.assert_called()

    def test_request_middleware_cancellation_keeps_saved_description(self):
        import asyncio
        from starlette.requests import Request
        from starlette.responses import JSONResponse
        asset=dict(id='image',kind='image',description='Original')
        self.s.data['assets']['image']=asset
        started=threading.Event();release=threading.Event();response=Mock()
        def upstream(*args,**kwargs):started.set();release.wait(2);return response
        def describe(*args):llm_requests.post('http://localhost');return 'Late replacement'
        async def exercise():
            request_id='test-cancellation-12345678'
            request=Request(dict(type='http',method='POST',scheme='http',path='/api/assets/image/describe',root_path='',query_string=b'',headers=[(b'x-llm-request',request_id.encode())],server=('localhost',80),client=('127.0.0.1',1234)))
            async def next_handler(request):
                try:return JSONResponse(await asyncio.to_thread(server.describe_asset,'image'))
                except ValueError as error:return JSONResponse({'detail':str(error)},status_code=400)
            pending=asyncio.create_task(server.local_only(request,next_handler))
            self.assertTrue(await asyncio.to_thread(started.wait,1))
            server.cancel_llm({'request_id':request_id})
            self.assertEqual((await asyncio.wait_for(pending,1)).status_code,400)
        with patch.object(server,'store',self.s),patch('editor.scene_writer.describe_image',side_effect=describe),patch('editor.llm_requests.requests.post',side_effect=upstream):
            try:asyncio.run(exercise())
            finally:release.set()
        self.assertEqual(asset['description'],'Original')
