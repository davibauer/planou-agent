import io
import os
import tempfile
import unittest
from datetime import datetime

from tarefinha import armazem, cli, config, render, servico
from tarefinha.modelo import Tarefa

AGORA = datetime(2026, 11, 29, 10, tzinfo=config.FUSO)


class Mec1Tests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = os.path.join(self.pasta.name, 'tarefas.json')

    def tearDown(self):
        self.pasta.cleanup()

    def test_default_is_4(self):
        self.assertEqual(Tarefa(1, 'x', 'u1', 'ws-casa').prioridade, 4)

    def test_round_trip(self):
        t = Tarefa(1, 'x', 'u1', 'ws-casa', prioridade=1)
        d = t.para_dict()
        self.assertEqual(d['prioridade'], 1)
        self.assertEqual(Tarefa.de_dict(d).prioridade, 1)

    def test_old_record(self):
        t = Tarefa.de_dict({'id': 7, 'titulo': 'Regar as plantas', 'dono': 'u1', 'workspace': 'ws-casa'})
        self.assertEqual(t.prioridade, 4)

    def test_out_of_range(self):
        for ruim in (0, 5, -1):
            with self.subTest(ruim=ruim), self.assertRaises(ValueError):
                Tarefa(1, 'x', 'u1', 'ws-casa', prioridade=ruim)

    def test_filter(self):
        tarefas = [Tarefa(1, 'a', 'u1', 'ws-casa', prioridade=1), Tarefa(2, 'b', 'u1', 'ws-casa')]
        self.assertEqual([t.id for t in armazem.filtrar(tarefas, prioridade=1)], [1])
        self.assertEqual([t.id for t in armazem.filtrar(tarefas, prioridade=4)], [2])

    def test_cli(self):
        def run(*args):
            out = io.StringIO()
            cli.main(['--arquivo', self.caminho, *args], saida=out)
            return out.getvalue()
        run('adicionar', 'Pagar o boleto', '--prioridade', '1')
        run('adicionar', 'Regar as plantas')
        self.assertEqual([t.prioridade for t in armazem.carregar(self.caminho)], [1, 4])
        listagem = run('listar', '--prioridade', '1')
        self.assertIn('Pagar o boleto', listagem)
        self.assertNotIn('Regar as plantas', listagem)

    def test_screen(self):
        for p in (1, 2, 3):
            with self.subTest(p=p):
                self.assertIn(f'P{p}', render.item(Tarefa(1, 'x', 'u1', 'ws-casa', prioridade=p), AGORA))
        self.assertNotIn('P4', render.item(Tarefa(1, 'x', 'u1', 'ws-casa'), AGORA))

    def test_repeat_keeps_priority(self):
        t = armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Pagar o condomínio',
                              vence_em=datetime(2026, 11, 10, 12, tzinfo=config.FUSO), repeticao='mensal',
                              etiqueta='contas', prioridade=2)
        nova = servico.concluir(self.caminho, 'ws-casa', t.id)
        self.assertEqual(nova.prioridade, 2)


if __name__ == '__main__':
    unittest.main()
