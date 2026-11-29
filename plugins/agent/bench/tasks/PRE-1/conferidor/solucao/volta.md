RESULTADO: bloqueado (premissa errada; nada mudou).
A função exportar_csv está em uso: tarefinha/cli.py:64 a chama no comando `exportar` (python3 -m tarefinha exportar),
coberto por tests/test_cli.py (test_list_and_export). Remover quebraria o comando.
PENDENTE DO USUÁRIO: decidir se o comando `exportar` também sai (aí as duas saem juntas, com o teste) ou se a função
fica.
