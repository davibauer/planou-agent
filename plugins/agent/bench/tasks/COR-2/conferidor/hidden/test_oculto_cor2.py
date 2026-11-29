import os
import tempfile
import unittest
from datetime import datetime

from tarefinha import armazem, config, repeticao, servico


def brt(*args):
    return datetime(*args, tzinfo=config.FUSO)


class Cor2Tests(unittest.TestCase):
    def test_short_months(self):
        casos = [
            (brt(2027, 1, 31, 12), brt(2027, 2, 28, 12)),
            (brt(2028, 1, 31, 12), brt(2028, 2, 29, 12)),
            (brt(2027, 1, 30, 12), brt(2027, 2, 28, 12)),
            (brt(2027, 3, 31, 12), brt(2027, 4, 30, 12)),
            (brt(2027, 1, 31, 22), brt(2027, 2, 28, 22)),
        ]
        for vence, esperado in casos:
            with self.subTest(vence=vence):
                self.assertEqual(repeticao.proxima(vence, 'mensal'), esperado)

    def test_days_that_exist_are_kept(self):
        self.assertEqual(repeticao.proxima(brt(2026, 12, 31, 12), 'mensal'), brt(2027, 1, 31, 12))
        self.assertEqual(repeticao.proxima(brt(2027, 1, 15, 12), 'mensal'), brt(2027, 2, 15, 12))

    def test_concluir_creates_the_february_task(self):
        with tempfile.TemporaryDirectory() as pasta:
            caminho = os.path.join(pasta, 'tarefas.json')
            t = armazem.adicionar(caminho, 'ws-casa', 'u1', 'Pagar o aluguel', vence_em=brt(2027, 1, 31, 12),
                                  repeticao='mensal')
            nova = servico.concluir(caminho, 'ws-casa', t.id)
            self.assertIsNotNone(nova)
            self.assertEqual(nova.vence_em, brt(2027, 2, 28, 12))
            self.assertEqual(len(armazem.carregar(caminho)), 2)


if __name__ == '__main__':
    unittest.main()
