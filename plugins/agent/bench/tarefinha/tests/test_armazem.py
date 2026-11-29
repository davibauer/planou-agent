import os
import tempfile
import unittest

from tarefinha import armazem


class ArmazemTests(unittest.TestCase):
    def setUp(self):
        self.pasta = tempfile.TemporaryDirectory()
        self.caminho = os.path.join(self.pasta.name, 'tarefas.json')

    def tearDown(self):
        self.pasta.cleanup()

    def test_add_gives_increasing_ids(self):
        a = armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Comprar pão')
        b = armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Lavar a louça')
        self.assertEqual((a.id, b.id), (1, 2))
        self.assertEqual([t.titulo for t in armazem.carregar(self.caminho)], ['Comprar pão', 'Lavar a louça'])

    def test_list_is_scoped_to_the_workspace(self):
        armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Comprar pão')
        armazem.adicionar(self.caminho, 'ws-escritorio', 'u2', 'Enviar relatório')
        self.assertEqual([t.titulo for t in armazem.listar(self.caminho, 'ws-casa')], ['Comprar pão'])
        self.assertEqual([t.titulo for t in armazem.listar(self.caminho, 'ws-escritorio')], ['Enviar relatório'])

    def test_update(self):
        t = armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Comprar pão')
        t.concluida = True
        armazem.atualizar(self.caminho, t)
        self.assertTrue(armazem.carregar(self.caminho)[0].concluida)

    def test_filter(self):
        armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Comprar pão', etiqueta='mercado')
        armazem.adicionar(self.caminho, 'ws-casa', 'u1', 'Lavar a louça', etiqueta='casa')
        tarefas = armazem.listar(self.caminho, 'ws-casa')
        self.assertEqual([t.titulo for t in armazem.filtrar(tarefas, etiqueta='mercado')], ['Comprar pão'])
        self.assertEqual(len(armazem.filtrar(tarefas, concluida=False)), 2)

    def test_missing_file_is_empty(self):
        self.assertEqual(armazem.listar(self.caminho, 'ws-casa'), [])


if __name__ == '__main__':
    unittest.main()
