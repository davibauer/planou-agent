import unittest
from datetime import date, datetime, timezone

from tarefinha import config, datas


def brt(*args):
    return datetime(*args, tzinfo=config.FUSO)


class RotuloTests(unittest.TestCase):
    agora = brt(2026, 11, 29, 10, 0)

    def test_labels(self):
        casos = [
            (brt(2026, 11, 28, 12), 'venceu'),
            (brt(2026, 11, 29, 12), 'vence hoje'),
            (brt(2026, 11, 30, 12), 'vence amanhã'),
            (brt(2026, 12, 3, 12), 'vence em 4 dias'),
        ]
        for vence, esperado in casos:
            with self.subTest(vence=vence):
                self.assertEqual(datas.rotulo_vencimento(vence.astimezone(timezone.utc), self.agora), esperado)

    def test_no_due_date(self):
        self.assertEqual(datas.rotulo_vencimento(None, self.agora), '')


class SomarMesesTests(unittest.TestCase):
    def test_simple(self):
        self.assertEqual(datas.somar_meses(date(2026, 1, 15), 1), date(2026, 2, 15))

    def test_year_turn(self):
        self.assertEqual(datas.somar_meses(date(2026, 12, 10), 1), date(2027, 1, 10))
        self.assertEqual(datas.somar_meses(date(2026, 11, 10), 14), date(2028, 1, 10))


if __name__ == '__main__':
    unittest.main()
