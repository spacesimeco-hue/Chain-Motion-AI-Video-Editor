import copy
import io
import tempfile
import unittest
from unittest.mock import patch
from PIL import Image
from fastapi import UploadFile
from editor import library,server
from editor.store import Store,project

class ProjectLibraryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.s=Store(self.tmp.name);self.addCleanup(self.s._close_db)
        self.p=next(iter(self.s.data['projects'].values()));self.q=project('Other')
        self.s.data['projects'][self.q['id']]=self.q
        self.seg=self.p['scenes'][0]['segments'][0]
        for i in range(140):
            aid=str(i)
            self.s.data['assets'][aid]=dict(id=aid,name=f'Asset {i}',kind='image',created=i,shared=i%2==0,project_ids=[self.p['id'] if i<100 else self.q['id']],folder='Characters',tags=['hero'])
        self.seg.update(refs=['1'],main='2',takes=['2','3'])
        self.s.save()

    def test_scope_search_and_bounded_pages(self):
        page=library.assets_page(self.s.data,self.p['id'],limit=60)
        self.assertEqual(page['total'],100);self.assertEqual(len(page['items']),60)
        nextpage=library.assets_page(self.s.data,self.p['id'],offset=60,limit=60)
        self.assertFalse({a['id'] for a in page['items']} & {a['id'] for a in nextpage['items']})
        shared=library.assets_page(self.s.data,self.p['id'],'shared',search='asset 138')
        self.assertEqual([a['id'] for a in shared['items']],['138'])
        self.assertEqual(library.assets_page(self.s.data,self.p['id'],search='asset 138')['total'],0)

    def test_bootstrap_and_updates_exclude_unrequested_history_and_assets(self):
        self.s.data['jobs']=[dict(id='old',project_id=self.p['id'],status='completed',created=1,spec={'prompt':'large'}),dict(id='active',project_id=self.q['id'],status='running',created=2)]
        self.s.save();state=self.s.browser_state(project_id=self.p['id'])
        self.assertEqual(set(state['assets']),{'1','2'})
        self.assertEqual([j['id'] for j in state['jobs']],['active'])
        rev=state['revision'];self.seg['refs'].append('138');self.p['version']+=1
        self.s.save({('projects',self.p['id']):self.p})
        delta=self.s.browser_state(rev,self.p['id'])
        self.assertIn('138',delta['updates']['assets'])
        self.s.update_job('active',status='completed')
        self.assertIn(['jobs','active'],self.s.browser_state(rev,self.p['id'])['deleted'])
        with patch.object(server,'store',self.s):
            history=server.library_jobs(self.p['id'],limit=1)
            self.assertEqual([j['id'] for j in history['items']],['old'])
            self.assertNotIn('prompt',history['items'][0]['spec'])

    def test_migration_preserves_legacy_access_and_links_saved_takes(self):
        data=copy.deepcopy(self.s.data);data.pop('library_membership_version')
        for a in data['assets'].values():a.pop('shared');a.pop('project_ids')
        data['jobs']=[dict(id='job',project_id=self.q['id'],results=['4'])]
        library.migrate(data)
        self.assertTrue(all(a['shared'] for a in data['assets'].values()))
        self.assertIn(self.p['id'],data['assets']['3']['project_ids'])
        self.assertIn(self.q['id'],data['assets']['4']['project_ids'])
        data['assets']['4']['shared']=False;library.migrate(data)
        self.assertFalse(data['assets']['4']['shared'])

    def test_duplicate_upload_links_both_projects_without_copy_or_forced_sharing(self):
        buf=io.BytesIO();Image.new('RGB',(3,3),'red').save(buf,format='PNG')
        # Fixture metadata has no files; use just real uploads for this test.
        self.s.data['assets']={}
        with patch.object(server,'store',self.s):
            def upload(pid):return server.import_asset(UploadFile(filename='test.png',file=io.BytesIO(buf.getvalue())),project_id=pid)
            first=upload(self.p['id']);second=upload(self.q['id'])
            self.assertEqual(first['id'],second['id']);self.assertEqual(len(self.s.data['assets']),1)
            self.assertEqual(set(second['project_ids']),{self.p['id'],self.q['id']})
            self.assertFalse(second['shared'])
            server.edit_asset(first['id'],{'shared':True})
            self.assertEqual(library.assets_page(self.s.data,self.q['id'],'shared')['total'],1)

    def test_save_as_keeps_unused_imports_and_delete_preserves_discoverability(self):
        with patch.object(server,'store',self.s):
            saved=server.commit_project(self.p['id'],dict(version=self.p['version'],name='Copy'))
            self.assertIn(saved['id'],self.s.data['assets']['1']['project_ids'])
            self.assertIn(saved['id'],self.s.data['assets']['99']['project_ids'])
            server.delete_project(self.p['id'])
            self.assertFalse(self.s.data['assets']['99']['shared'])
            server.delete_project(saved['id'])
            self.assertTrue(self.s.data['assets']['99']['shared'])
