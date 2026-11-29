import unittest
from datetime import datetime, timezone

from tarefinha.modelo import Tarefa


class ModeloTests(unittest.TestCase):
    def test_round_trip(self):
        t = Tarefa(1, 'Pagar a conta de luz', 'u1', 'ws-casa', vence_em=datetime(2026, 12, 1, 15, tzinfo=timezone.utc),
                   etiqueta='Casa', repeticao='mensal')
        self.assertEqual(t.etiqueta, 'casa')
        self.assertEqual(Tarefa.de_dict(t.para_dict()), t)

    def test_old_record_without_optional_fields(self):
        t = Tarefa.de_dict({'id': 7, 'titulo': 'Regar as plantas', 'dono': 'u1', 'workspace': 'ws-casa'})
        self.assertIsNone(t.vence_em)
        self.assertIsNone(t.etiqueta)
        self.assertFalse(t.concluida)

    def test_invalid_tag(self):
        for ruim in ('', '   ', 'duas palavras'):
            with self.assertRaises(ValueError):
                Tarefa(1, 'x', 'u1', 'ws-casa', etiqueta=ruim)

    def test_invalid_repeat(self):
        with self.assertRaises(ValueError):
            Tarefa(1, 'x', 'u1', 'ws-casa', repeticao='anual')

    def test_naive_due_date_is_refused(self):
        with self.assertRaises(ValueError):
            Tarefa(1, 'x', 'u1', 'ws-casa', vence_em=datetime(2026, 12, 1, 12))


if __name__ == '__main__':
    unittest.main()
