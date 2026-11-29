import csv
import io
import os
import tempfile
import unittest

from tarefinha import armazem, cli


class CliTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = os.path.join(self.pasta.name, 'tarefas.json')

    def tearDown(self):
        self.pasta.cleanup()

    def run_cli(self, *args):
        out = io.StringIO()
        self.assertEqual(cli.main(['--arquivo', self.caminho, *args], saida=out), 0)
        return out.getvalue()

    def test_add_with_due_date_and_tag(self):
        self.assertEqual(self.run_cli('adicionar', 'Comprar pão', '--vence', '2026-12-01', '--etiqueta', 'mercado'),
                         '#1 Comprar pão\n')
        t = armazem.carregar(self.caminho)[0]
        self.assertEqual(t.vence_em.isoformat(), '2026-12-01T15:00:00+00:00')
        self.assertEqual(t.etiqueta, 'mercado')

    def test_list_and_export(self):
        self.run_cli('adicionar', 'Comprar pão', '--etiqueta', 'mercado')
        self.run_cli('adicionar', 'Lavar a louça')
        self.assertEqual(self.run_cli('listar', '--etiqueta', 'mercado'), '[ ] #1 Comprar pão\n')
        linhas = list(csv.reader(io.StringIO(self.run_cli('exportar'))))
        self.assertEqual(linhas[0], ['id', 'titulo', 'vence_em', 'etiqueta', 'concluida'])
        self.assertEqual(linhas[1], ['1', 'Comprar pão', '', 'mercado', 'não'])
        self.assertEqual(len(linhas), 3)

    def test_complete(self):
        self.run_cli('adicionar', 'Comprar pão')
        self.assertEqual(self.run_cli('concluir', '1'), '#1 concluída\n')
        self.assertTrue(armazem.carregar(self.caminho)[0].concluida)

    def test_html(self):
        self.run_cli('adicionar', 'Comprar pão')
        self.assertIn('<span class="titulo">Comprar pão</span>', self.run_cli('html'))


if __name__ == '__main__':
    unittest.main()
