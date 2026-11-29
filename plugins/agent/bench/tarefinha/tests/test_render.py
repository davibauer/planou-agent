"""The HTML of the list against the snapshot in tests/snapshots/. After a deliberate change to the screen:
ATUALIZAR_SNAPSHOT=1 ./testes.sh tests/test_render.py, then review the diff of the snapshot."""
import os
import unittest
from datetime import datetime, timezone
from pathlib import Path

from tarefinha import config, render
from tarefinha.modelo import Tarefa

SNAPSHOT = Path(__file__).resolve().parent / 'snapshots' / 'lista.html'
AGORA = datetime(2026, 11, 29, 10, tzinfo=config.FUSO)


def tarefas():
    return [
        Tarefa(1, 'Comprar pão', 'u1', 'ws-casa', vence_em=datetime(2026, 11, 29, 15, tzinfo=timezone.utc),
               etiqueta='mercado'),
        Tarefa(2, 'Levar o carro à <revisão>', 'u1', 'ws-casa', concluida=True),
    ]


class RenderTests(unittest.TestCase):
    def test_snapshot(self):
        html = render.pagina('Minhas tarefas', tarefas(), AGORA)
        if os.environ.get('ATUALIZAR_SNAPSHOT') == '1':
            SNAPSHOT.write_text(html, encoding='utf-8')
        self.assertEqual(html, SNAPSHOT.read_text(encoding='utf-8'))

    def test_title_is_escaped(self):
        self.assertIn('&lt;revisão&gt;', render.item(tarefas()[1], AGORA))

    def test_done_class(self):
        self.assertIn('class="tarefa concluida"', render.item(tarefas()[1], AGORA))
        self.assertIn('class="tarefa"', render.item(tarefas()[0], AGORA))


if __name__ == '__main__':
    unittest.main()
