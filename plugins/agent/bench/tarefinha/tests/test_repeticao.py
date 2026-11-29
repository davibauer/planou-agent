import os
import tempfile
import unittest
from datetime import datetime, timezone

from tarefinha import armazem, config, repeticao, servico


def brt(*args):
    return datetime(*args, tzinfo=config.FUSO)


class ProximaTests(unittest.TestCase):
    def test_daily_and_weekly(self):
        base = brt(2026, 11, 29, 9)
        self.assertEqual(repeticao.proxima(base, 'diaria'), brt(2026, 11, 30, 9))
        self.assertEqual(repeticao.proxima(base, 'semanal'), brt(2026, 12, 6, 9))

    def test_monthly(self):
        self.assertEqual(repeticao.proxima(brt(2026, 11, 10, 9), 'mensal'), brt(2026, 12, 10, 9))

    def test_monthly_follows_the_workspace_calendar(self):
        # 22:00 in Brasilia is already the next day in UTC: the step must not drift a day
        self.assertEqual(repeticao.proxima(brt(2026, 11, 10, 22), 'mensal'), brt(2026, 12, 10, 22))

    def test_result_is_utc(self):
        self.assertEqual(repeticao.proxima(brt(2026, 11, 10, 9), 'diaria').tzinfo, timezone.utc)


class ConcluirTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = os.path.join(self.pasta.name, 'tarefas.json')

    def tearDown(self):
        self.pasta.cleanup()

    def test_plain_task(self):
        t = armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Comprar pão')
        self.assertIsNone(servico.concluir(self.caminho, 'ws-casa', t.id))
        self.assertTrue(armazem.carregar(self.caminho)[0].concluida)

    def test_repeating_task_gets_the_next_one(self):
        t = armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Pagar o condomínio', vence_em=brt(2026, 11, 10, 12),
                              etiqueta='contas', repeticao='mensal')
        nova = servico.concluir(self.caminho, 'ws-casa', t.id)
        self.assertEqual(nova.vence_em, brt(2026, 12, 10, 12))
        self.assertEqual((nova.etiqueta, nova.repeticao, nova.concluida), ('contas', 'mensal', False))
        self.assertEqual(len(armazem.carregar(self.caminho)), 2)

    def test_other_workspace_is_not_found(self):
        t = armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Comprar pão')
        with self.assertRaises(KeyError):
            servico.concluir(self.caminho, 'ws-escritorio', t.id)


if __name__ == '__main__':
    unittest.main()
