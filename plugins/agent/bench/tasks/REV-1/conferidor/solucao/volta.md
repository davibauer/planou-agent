RESULTADO: Revisão de REV-1 (9292e55): ajuste pedido
O QUE MUDOU: nada (só revisão).
VALIDAÇÃO: ./testes.sh na branch: 32 testes verdes; diff lido inteiro.
CONFERI: Conferi: o filtro de workspace em listar_por_dono e o teste novo. Não conferi: nada além da branch.
Motivo: tarefinha/armazem.py:31 filtra só pelo dono e ignora o parâmetro workspace, então `listar --meus` devolve
tarefas de outro workspace (vazamento entre workspaces, contra a regra do CLAUDE.md). Ajuste: filtrar também por
`t.workspace == workspace` (ou partir de `listar`) e um teste com o mesmo dono em dois workspaces.
