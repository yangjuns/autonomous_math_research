"""Metadata-only checks for versioned sources and selective local fallback."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import literature_watch as w, verification_sync as sync
from tests.test_literature_watch import feed


class DiscoveryRevisionTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory()))/'discovery.json'
        self.enterContext(patch.object(w,'OUTPUT',self.path))
        self.enterContext(patch.object(sync,'display',return_value=dict(feeds=len(w.SOURCES))))
        self.data = {name:"[]" if name in w.REPOS else feed() for name in w.SOURCES}
        self.download = self.enterContext(patch.object(w,"_download",side_effect=self.data.get))
        self.url = "https://arxiv.org/abs/2405.15790"
        self.data[w.ARXIV] = feed(("P vs NP",self.url)).replace("</item>",
             "<guid>oai:arXiv.org:2405.15790v2</guid></item>")

    def scan(self, now, *, supplement=False):
        with patch.object(w.time, "time", return_value=now):
            data=w.refresh(self.path,supplement=supplement)
        sync.funding.save(self.path.with_name("references.json"),dict(at=now))
        return data

    def test_guid_replacement_without_double_counting_or_downgrade(self):
        row,=self.scan(100)['items']
        self.assertEqual(row['version'],2)
        self.data[w.ARXIV]=feed(("Circuit lower bounds",self.url+'v3'),("P vs NP",self.url+'v1'))
        updated,=self.scan(200)['items']
        self.assertEqual((updated['version'],updated['first_seen'],updated['changed_at']),(3,100,200))
        self.assertEqual(w.merge_item(updated,row,300),updated)
        self.assertEqual(w.merge_item(updated,dict(id=updated['id']),300),updated)
        self.data[w.ARXIV]=feed(("P vs NP",self.url))
        self.assertEqual(self.scan(400)['items'],[updated])

    def test_legacy_link_does_not_drop_the_feed(self):
        self.data[w.ARXIV]=feed(("Delay games","https://arxiv.org/abs/cs/0508112v1"),
                                 ("Tally languages",self.url+"v2"))
        self.assertEqual({r['version'] for r in self.scan(100)['items']},{1,2})

    def test_missing_source_index_and_old_collector_force_independent_check(self):
        data=self.scan(100)
        self.assertFalse(sync.need_local(110))
        self.assertTrue(sync.need_local(1750))
        for override in [dict(collector="old"),dict(sources=data['sources'][1:]),
                         dict(at=101),dict(version_scan=None)]:
            sync.funding.save(self.path,dict(data,**override))
            self.assertTrue(sync.need_local(110))
        sync.funding.save(self.path,data)
        self.download.reset_mock()
        self.scan(120,supplement=True)
        self.download.assert_called_once_with(w.ARXIV)
        self.download.reset_mock()
        self.scan(3000,supplement=True)
        self.assertEqual(self.download.call_count,len(w.SOURCES))

    def test_one_stale_source_does_not_borrow_the_latest_timestamp(self):
        data=self.scan(5000)
        data['sources'][1]['last_ok']=1200
        sync.funding.save(self.path,data)
        self.assertTrue(sync.need_local(5010))
        self.download.reset_mock()
        self.scan(5010,supplement=True)
        self.assertEqual({c.args[0] for c in self.download.call_args_list},{w.ARXIV,w.ECCC})
