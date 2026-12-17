"""A billing preview and the signed grant must identify the same proof scope."""
from types import SimpleNamespace
import unittest

from tools import separation_agenda as agenda, separation_protocol as protocol


class DisjunctionScope(unittest.TestCase):
    def test_disjunction_scope_is_specific(self):
        prefix = 'pursuit-x10-y4-disjunction'
        scope = protocol.scope_for(SimpleNamespace(name=prefix))
        self.assertEqual(scope['goal'], 'P vs NP')
        self.assertIn('强可行析取', scope['question'])
        self.assertIn('coNP', scope['connection'])
        self.assertIn('人为', scope['stop'])
        for suffix in ['-questions-v1', '-transfer']:
            self.assertEqual(protocol.scope_for(SimpleNamespace(name=prefix + suffix)), scope)
        self.assertEqual(protocol.scope_for(SimpleNamespace(name=prefix + 'other')), protocol.SCOPE)
        for old in agenda.REGISTERED:
            if not old.name.startswith(prefix + '-') and old.name != prefix:
                self.assertNotEqual(protocol.scope_for(old), scope)

