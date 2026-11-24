import copy
import tempfile
import unittest
from unittest.mock import Mock, patch
from editor.comfy import JobRunner
from editor.store import Store, apply_generated_take
from editor.workflows import h3_cloud_graph, h3_frames

class CloudDurationTests(unittest.TestCase):
    def test_successive_results_use_each_requests_length_with_or_without_guide(self):
        for guide in [False, True]:
            with self.subTest(guide=guide), tempfile.TemporaryDirectory() as tmp:
                store=Store(tmp);p=next(iter(store.data['projects'].values()));seg=p['scenes'][0]['segments'][0]
                client=Mock();client.download.side_effect=lambda info,path:path.write_bytes(b'video')
                def add_asset(path,name,source):
                    aid=path.stem
                    a=dict(id=aid,kind='video',duration=99,file=str(path.relative_to(store.root)))
                    store.data['assets'][aid]=a
                    return a
                runner=JobRunner(store,add_asset)
                for index,duration in enumerate([3,4,3.25]):
                    seg['duration']=duration
                    spec=copy.deepcopy(seg);spec['refs']=[]
                    job=dict(id=str(index),name='Duration test',status='recovering',kind='segment',workflow='h3-cloud-add-guide',inference='cloud',
                             project_id=p['id'],segment_id=seg['id'],spec=spec)
                    if guide:job['dependency']='earlier-job'
                    store.data['jobs'].append(job)
                    graph=h3_cloud_graph(spec,[],store.data['settings']['models'],'test','guide.mp4' if guide else None)
                    self.assertEqual(graph['reference']['inputs']['length'],h3_frames(duration,seg['overlap'] if guide else 0))
                    with patch.object(runner,'client',return_value=client),patch.object(runner,'open_ws',return_value=None),patch.object(runner,'monitor',return_value={'outputs':{'save_video':{'videos':[{'filename':'take.mp4'}]}}}),patch('editor.comfy.media.normalize_video') as trim:
                        runner.run(job)
                    self.assertEqual(trim.call_args.args[-2:],(duration,seg['overlap']/24 if guide else 0))
                    asset=store.data['assets'][store.data['jobs'][-1]['results'][0]]
                    self.assertEqual(asset['frames'],round(duration*24))
                    self.assertEqual(asset['duration'],duration)
                    self.assertEqual(seg['duration'],duration)

    def test_completed_job_does_not_overwrite_length_edited_while_running(self):
        seg=dict(duration=6,takes=[],main=None,trim_in=0)
        apply_generated_take(seg,['new'],{'new':dict(duration=3)},dict(duration=3))
        self.assertEqual(seg['duration'],6)
        self.assertEqual(seg['main'],'new')

    def test_same_padded_cloud_length_delivers_different_real_file_lengths(self):
        from pathlib import Path
        from editor import media
        try:media.ffmpeg()
        except ValueError:self.skipTest('FFmpeg unavailable')
        with tempfile.TemporaryDirectory() as tmp:
            source=Path(tmp)/'padded.mp4'
            self.assertEqual(h3_frames(3.1),h3_frames(3.5))
            media.run(['-f','lavfi','-i','testsrc2=size=128x96:rate=24','-t',h3_frames(3.1)/24,'-an','-c:v','libx264',source])
            for seconds in [3.1,3.5]:
                output=Path(tmp)/f'{seconds}.mp4'
                expected=round(seconds*24)/24
                media.normalize_video(source,output,128,96,expected,0)
                self.assertAlmostEqual(media.probe(output)['duration'],expected,delta=1/24)
