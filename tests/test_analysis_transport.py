from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import funding
from lab.store import encode
from tools import analysis_transport as client


class Stream(unittest.TestCase):
    def simulate(self,lines,status=200):
        root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        conn=self.enterContext(patch.object(client.http.client,"HTTPSConnection")).return_value
        response=conn.getresponse.return_value
        response.status=status
        response.getheader.side_effect={"Content-Type":"text/event-stream","x-ratelimit-limit-requests":"231",
            "x-ratelimit-remaining-requests":"5","x-ratelimit-remaining-tokens":"other"}.get
        response.readline.side_effect=BytesIO(b"".join(b"data: "+encode(line)+b"\n\n" for line in lines)).readline
        response.read.return_value=b'{"error":{"code":"rate_limit_exceeded"}}'
        receipt=client._request(encode(dict(stream=True)),"private",root,"1"*64)
        metrics=funding.read(root/"timing"/("1"*64))
        self.assertNotIn("private",str(metrics))
        self.assertEqual(metrics["remaining-requests"],5)
        self.assertNotIn("remaining-tokens",metrics)
        conn.close.assert_called_once()
        return receipt,metrics

    def test_only_terminal_event_is_settled(self):
        res=dict(model=client.RATE.model, service_tier="default", status="completed",
                 usage=dict(input_tokens=2,output_tokens=3,total_tokens=5,
                            input_tokens_details=dict(cached_tokens=0,cache_write_tokens=0)),
                 output=[dict(type="message",status="completed",role="assistant",
                              content=[dict(type="output_text",text='{"claim":"x","proof":"y","limit":"z"}')])])
        receipt,m=self.simulate([dict(type="response.created"),dict(type="response.completed",response=res)])
        self.assertEqual(m["state"],"response.completed")
        self.assertFalse(receipt[2])
        self.assertGreater(receipt[1],0)

    def test_interrupted(self):
        r,m=self.simulate([dict(type="response.created")])
        self.assertTrue(r[2])
        self.assertIsNone(r[1])
        self.assertIn("first_event_ms",m)

    def test_ratelimit(self):
        r,m=self.simulate([],429)
        self.assertEqual(r[0]["http_status"],429)
        self.assertEqual(m["status"],429)
        self.assertTrue(r[2])
