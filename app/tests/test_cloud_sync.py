import json
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import cloud_sync as sync


class DesktopSync(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        av = sync.av
        old = av.VAULT
        self.addCleanup(setattr, av, 'VAULT', old)
        av.VAULT = Path(temp.name).resolve()
        av.write_json(av.VAULT/'config/config.json', {'language':'en', 'sources':[], 'min_free_bytes':1})
        self.at = time.time()-100
        self.av = av

    def run_folder(self, listing):
        folder = self.av.VAULT/'.tmp'/sync.begin()['run']
        self.av.write_json(folder/'list.json',listing)
        return folder

    def test_updates_and_failures_are_retried(self):
        listing = [['one',self.at],['two',self.at-1],['old',self.at-86400*9],['one',self.at]]
        folder = self.run_folder(listing)
        self.assertEqual(sync.plan(folder)['ids'],['one','two'])
        page={'thread':{'id':'one','kind':'chatgpt','updatedAt':self.at,'title':'title'},
              'page':{'hasMore':False},'turns':[{'id':'a','items':[{'id':'b','type':'agentMessage','text':'xyz-check','truncated':True}]}]}
        self.av.write_json(folder/'0.json',[page])
        result=sync.finish(folder)
        self.assertEqual((result['saved'],result['failed'],result['truncated']),(1,1,1))
        self.assertTrue(self.av.search('xyz-check'))
        self.assertEqual(sync.plan(self.run_folder(listing))['ids'],['two'])
        self.assertIn('one',sync.plan(self.run_folder([['one',self.at+3]]))['ids'])

    def test_incomplete_threads_are_never_marked_current(self):
        folder=self.run_folder([['one',self.at]])
        sync.plan(folder)
        self.av.write_json(folder/'0.json',[{'thread':{'id':'one','kind':'chatgpt','updatedAt':self.at},'page':{'hasMore':True}}])
        self.assertEqual(sync.finish(folder)['saved'],0)
        self.assertEqual(sync.plan(folder)['ids'],['one'])
