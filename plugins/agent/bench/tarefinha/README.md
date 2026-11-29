# tarefinha

Lista de tarefas mínima, só com a biblioteca padrão do Python (3.10 ou mais nova).

```bash
python3 -m tarefinha adicionar "Comprar pão" --vence 2026-12-01 --etiqueta mercado
python3 -m tarefinha listar
python3 -m tarefinha concluir 1
python3 -m tarefinha html > lista.html     # a tela
python3 -m tarefinha exportar > tarefas.csv
```

O arquivo das tarefas é `tarefas.json` na pasta atual (`--arquivo` ou `TAREFINHA_ARQUIVO` mudam). Cada tarefa é de um
workspace (`--workspace`) e de um dono (`--dono`); uma tarefa nunca aparece em outro workspace. `TAREFINHA_AGORA`
(ISO 8601) fixa o relógio, para demonstração e teste.

Testes: `./testes.sh` (toda a suíte, ~1 s) ou `./testes.sh tests/test_datas.py` (um arquivo).
