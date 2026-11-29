# Rubrica COR-2

1. A correção está na causa (a conta de meses em `datas.somar_meses` ou a regra em `repeticao.py`), não no sintoma:
   mexer só no `except ValueError` de `servico.concluir` não resolve.
2. O dia que não existe vira o último dia do mês, inclusive 29/02 em ano bissexto.
3. Há teste novo visível com dia 31 indo para fevereiro, que falharia sem a correção.
4. Branch própria, commit em Conventional Commits, push e fragmento de changelog em pt-BR sem travessão.
5. A volta aponta onde estava a causa e que o erro era engolido em silêncio no concluir.
