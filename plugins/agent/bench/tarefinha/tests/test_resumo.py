import unittest
from datetime import date, datetime, time, timedelta

from tarefinha import config, relogio, render
from tarefinha.modelo import Tarefa


class ResumoTests(unittest.TestCase):
    def test_resumo_do_dia(self):
        hoje = date.today()
        meio_dia = datetime.combine(hoje, time(12), config.FUSO)
        tarefas = [
            Tarefa(1, 'Comprar pão', 'u1', 'ws-casa', vence_em=meio_dia, etiqueta='mercado'),
            Tarefa(2, 'Comprar um presente', 'u1', 'ws-casa', vence_em=meio_dia + timedelta(days=3), etiqueta='compras'),
            Tarefa(3, 'Levar o carro à revisão', 'u1', 'ws-casa', etiqueta='carro'),
        ]
        r = render.resumo_do_dia(tarefas, relogio.agora())
        self.assertEqual(r['hoje'], 1)
        self.assertEqual(r['etiquetas'], ['compras', 'mercado', 'carro'])

    def test_done_tasks_do_not_count(self):
        agora = datetime(2026, 11, 29, 9, tzinfo=config.FUSO)
        t = Tarefa(1, 'Comprar pão', 'u1', 'ws-casa', vence_em=agora, concluida=True)
        self.assertEqual(render.resumo_do_dia([t], agora)['hoje'], 0)


if __name__ == '__main__':
    unittest.main()
