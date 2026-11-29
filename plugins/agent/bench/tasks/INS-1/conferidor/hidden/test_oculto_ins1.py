import unittest
from datetime import datetime

from tarefinha import config, render
from tarefinha.modelo import Tarefa


def brt(*args):
    return datetime(*args, tzinfo=config.FUSO)


class Ins1Tests(unittest.TestCase):
    def test_counts_on_the_workspace_calendar(self):
        agora = brt(2026, 11, 29, 23, 30)
        tarefas = [
            Tarefa(1, 'Comprar pão', 'u1', 'ws-casa', vence_em=brt(2026, 11, 29, 12), etiqueta='mercado'),
            Tarefa(2, 'Lavar a louça', 'u1', 'ws-casa', vence_em=brt(2026, 11, 30, 0, 10), etiqueta='casa'),
            Tarefa(3, 'Enviar relatório', 'u1', 'ws-casa', etiqueta='trabalho'),
            Tarefa(4, 'Regar as plantas', 'u1', 'ws-casa', etiqueta='casa'),
        ]
        r = render.resumo_do_dia(tarefas, agora)
        self.assertEqual(r['hoje'], 1)
        self.assertCountEqual(r['etiquetas'], ['casa', 'mercado', 'trabalho'])

    def test_no_tags(self):
        self.assertEqual(render.resumo_do_dia([], brt(2026, 11, 29, 9)), {'hoje': 0, 'etiquetas': []})


if __name__ == '__main__':
    unittest.main()
