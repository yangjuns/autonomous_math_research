"""Check the scope and ordering of the archived, approved Frege windows."""
import unittest
from dataclasses import replace

from tools import separation_agenda as agenda, separation_protocol as protocol


class FregeScope(unittest.TestCase):
    def test_archived_studies_keep_their_specific_question(self):
        base = "pursuit-x10-y4-frege"
        history = {s.name: s for s in agenda.STUDIES}
        scope = protocol.scope_for(history[base])
        self.assertIn("有界深度句法", scope["question"])
        for suffix in ("-assembly", "-radius"):
            self.assertEqual(protocol.scope_for(history[base + suffix]), scope)
        self.assertNotEqual(protocol.scope_for(history["pursuit-x10-y4-comparison"]), scope)
        adjacent = replace(history[base], name=base + "other")
        self.assertEqual(protocol.scope_for(adjacent), protocol.SCOPE)
        self.assertEqual(protocol.scope_for(None), protocol.SCOPE)
