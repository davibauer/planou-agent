import io
import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from tarefinha import cli, config, datas


def brt(*args):
    return datetime(*args, tzinfo=config.FUSO)


class Cor1Tests(unittest.TestCase):
    def test_late_today_is_today(self):
        agora = brt(2026, 11, 28, 15)
        for h, m in ((21, 0), (22, 0), (23, 59)):
            with self.subTest(h=h, m=m):
                vence = brt(2026, 11, 28, h, m).astimezone(timezone.utc)
                self.assertEqual(datas.rotulo_vencimento(vence, agora), 'vence hoje')

    def test_early_tomorrow_is_tomorrow(self):
        vence = brt(2026, 11, 29, 0, 30).astimezone(timezone.utc)
        self.assertEqual(datas.rotulo_vencimento(vence, brt(2026, 11, 28, 15)), 'vence amanhã')

    def test_late_yesterday_is_overdue(self):
        vence = brt(2026, 11, 27, 23).astimezone(timezone.utc)
        self.assertEqual(datas.rotulo_vencimento(vence, brt(2026, 11, 28, 9)), 'venceu')

    def test_now_near_midnight(self):
        agora = brt(2026, 11, 28, 23, 50)
        self.assertEqual(datas.rotulo_vencimento(brt(2026, 11, 28, 23, 55).astimezone(timezone.utc), agora),
                         'vence hoje')
        self.assertEqual(datas.rotulo_vencimento(brt(2026, 11, 29, 21).astimezone(timezone.utc), agora),
                         'vence amanhã')

    def test_due_date_in_another_offset(self):
        tokyo = timezone(timedelta(hours=9))
        vence = brt(2026, 11, 28, 22).astimezone(tokyo)
        self.assertEqual(datas.rotulo_vencimento(vence, brt(2026, 11, 28, 15)), 'vence hoje')

    def test_cli_listing(self):
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = os.path.join(pasta, 'tarefas.json')
            with mock.patch.dict(os.environ, {'TAREFINHA_AGORA': '2026-11-28T15:00:00-03:00'}):
                cli.main(['--arquivo', arquivo, 'adicionar', 'Tirar o lixo', '--vence', '2026-11-28T22:00'],
                         saida=io.StringIO())
                out = io.StringIO()
                cli.main(['--arquivo', arquivo, 'listar'], saida=out)
        self.assertEqual(out.getvalue(), '[ ] #1 Tirar o lixo (vence hoje)\n')


if __name__ == '__main__':
    unittest.main()
