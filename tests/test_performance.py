import copy
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from fastapi import UploadFile
from PIL import Image
from editor.store import Store
from editor import server

class PerformanceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.store=Store(self.temp.name);self.addCleanup(self.store._close_db)

    def test_incremental_commit_and_delta_survive_restart(self):
        s=self.store;p=next(iter(s.data['projects'].values()))
        s.data['assets']['old']={'id':'old','name':'Original'}
        s.data['jobs']=[{'id':'job','created':1,'status':'queued','spec':{'prompt':'x'*100000,'seed':2}}]
        s.save();baseline=s.browser_state();revision=baseline['revision']
        self.assertNotIn('prompt',baseline['jobs'][0]['spec'])
        before=s.db.total_changes
        p['name']='Changed';p['version']+=1;s.save({('projects',p['id']):p})
        self.assertEqual(s.db.total_changes-before,1)
        delta=s.browser_state(revision)
        self.assertEqual(set(delta['updates']),{'projects'})
        self.assertEqual(delta['updates']['projects'][p['id']]['name'],'Changed')
        self.assertEqual(s.browser_state(delta['revision']),{'unchanged':True})
        del s.data['assets']['old'];s.save()
        self.assertIn(['assets','old'],s.browser_state(revision)['deleted'])
        reopened=Store(self.temp.name);self.addCleanup(reopened._close_db)
        self.assertEqual(reopened.data['projects'][p['id']],p)
        self.assertEqual(reopened.data['jobs'][0]['spec']['prompt'],'x'*100000)

    def test_legacy_migration_preserves_source_and_manual_save(self):
        original=copy.deepcopy(self.store.data)
        original['projects'][next(iter(original['projects']))]['name']='Recovery'
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'library.json';raw=json.dumps(original);path.write_text(raw)
            migrated=Store(root)
            self.assertEqual(migrated.data,original)
            self.assertEqual(path.read_text(),raw)
            migrated._close_db()

    def test_duplicate_bytes_reuse_asset_and_preserve_metadata(self):
        def upload(data,name='first.png'):
            return server.import_asset(UploadFile(filename=name,file=io.BytesIO(data)))
        buf=io.BytesIO();Image.new('RGB',(4,4),'red').save(buf,format='PNG');data=buf.getvalue()
        with patch.object(server,'store',self.store):
            first=upload(data)
            first.update(name='Custom name',folder='Characters',tags=['hero'])
            # Existing libraries have no digest yet.
            first.pop('sha256',None);self.store.save()
            with ThreadPoolExecutor(max_workers=2) as pool:
                copies=list(pool.map(lambda _:upload(data,'renamed.png'),range(2)))
            self.assertTrue(all(a['id']==first['id'] for a in copies))
            self.assertEqual(len(self.store.data['assets']),1)
            self.assertEqual(copies[0]['name'],'Custom name')
            self.assertGreater(copies[-1]['last_used'],first['created'])
            self.assertEqual(len(list((self.store.root/'assets').glob('*.png'))),1)
            other=io.BytesIO();Image.new('RGB',(4,4),'blue').save(other,format='PNG')
            self.assertNotEqual(upload(other.getvalue())['id'],first['id'])
