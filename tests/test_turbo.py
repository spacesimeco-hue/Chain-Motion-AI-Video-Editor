import copy
import tempfile
import unittest
from unittest.mock import patch

from editor import cloud, server
from editor.store import Store
from editor.workflows import h3_graph, h3_cloud_graph, PIKA_MODELS, PIKA_STEPS, PIKA_SIGMAS, PIKA_WORKFLOW


class TurboTests(unittest.TestCase):
    def test_queue_lora_and_steps_are_isolated_and_reach_graph(self):
        expected = 'pika_h3_flex_ref2va_v1_bf16.safetensors'
        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            cloud.save_config(store.root, {'api_key': 'test-key'})
            project = next(iter(store.data['projects'].values()))
            segment = project['scenes'][0]['segments'][0]
            segment['prompt'] = 'A quiet landscape'
            segment['steps'] = 20
            original_segment = copy.deepcopy(segment)
            store.data['settings']['models']['h3_model'] = 'user-selected.safetensors'
            settings = copy.deepcopy(store.data['settings'])
            with patch.object(server, 'store', store):
                for target, graph in [('local', h3_graph), ('cloud', h3_cloud_graph)]:
                    for flag in [True, False, None]:
                        with self.subTest(target=target, turbo=flag):
                            body = dict(project_id=project['id'], segment_ids=[segment['id']], inference=target)
                            if flag is not None:
                                body['turbo'] = flag
                            job = server.queue(body)[0]
                            self.assertEqual(job['models'], {**settings['models'], **PIKA_MODELS} if flag else settings['models'])
                            self.assertEqual(job['spec']['steps'], 6 if flag else 20)
                            for context in [None, 'continuation']:
                                g = graph(job['spec'], [], job['models'], 'test', context)
                                self.assertEqual(g['model']['inputs']['unet_name'], PIKA_MODELS['h3_model'] if flag else 'user-selected.safetensors')
                                if flag:
                                    self.assertEqual(g['sigmas'], dict(class_type='ManualSigmas', inputs=dict(sigmas=PIKA_SIGMAS)))
                                    self.assertEqual(g['sampler']['inputs']['sampler_name'], 'lcm')
                                    self.assertEqual(g['clip']['inputs']['type'], 'minimax')
                                    self.assertEqual(g['vae']['inputs']['vae_name'], PIKA_MODELS['h3_video_vae'])
                                    self.assertEqual(g['turbo_lora']['class_type'], 'LoraLoaderModelOnly')
                                    self.assertEqual(g['turbo_lora']['inputs'], dict(model=['model', 0], lora_name=expected, strength_model=1.0))
                                else:
                                    self.assertNotIn('turbo_lora', g)
                                    self.assertEqual(g['sigmas']['inputs']['steps'],20)
                                    self.assertEqual(g['sigmas']['inputs']['model'],['model',0])
                                for key in ['guider']:
                                    self.assertEqual(g[key]['inputs']['model'], ['turbo_lora' if flag else 'model', 0])
                            self.assertEqual(store.data['settings'], settings)
                            self.assertEqual(segment, original_segment)
                self.assertTrue(store.data['jobs'][0]['spec']['turbo'])
                self.assertEqual(store.data['jobs'][0]['spec']['steps'], 6)
                with self.assertRaisesRegex(ValueError, 'Turbo'):
                    server.queue(dict(project_id=project['id'], segment_ids=[segment['id']], turbo='false'))

    def test_dynamic_inputs_and_continuation_are_preserved(self):
        from editor.store import segment
        from editor.workflows import DEFAULT_MODELS,h3_frames
        spec=segment();spec.update(turbo=True,prompt='User prompt',width=640,height=384,duration=3,seed=123,ref_image_size='max')
        refs=[dict(kind='image',remote='user.png'),dict(kind='audio',remote='voice.wav'),dict(kind='video',remote='clip.mp4')]
        for builder in [h3_graph,h3_cloud_graph]:
            graph=builder(spec,refs,DEFAULT_MODELS,'unique-output','previous')
            inputs=graph['reference']['inputs']
            self.assertEqual(inputs['prompt'],'User prompt')
            self.assertEqual((inputs['width'],inputs['height']),(640,384))
            self.assertEqual(inputs['length'],h3_frames(3,spec['overlap']))
            self.assertEqual(inputs['ref_image_size'],'max')
            self.assertEqual(graph['image_0']['inputs']['image'],'user.png')
            self.assertIn('ref_audios.ref_audio_0',inputs)
            self.assertIn('ref_videos.ref_video_0',inputs)
            self.assertEqual(graph['noise']['inputs']['noise_seed'],123)
            self.assertEqual(graph['sigmas']['inputs'],PIKA_WORKFLOW['147']['inputs'])
            self.assertEqual(graph['sampler']['inputs'],PIKA_WORKFLOW['123']['inputs'])
            self.assertEqual(graph['save_video']['inputs']['filename_prefix'],'unique-output/video')
            self.assertIn('guide' if builder==h3_cloud_graph else 'context',graph)
