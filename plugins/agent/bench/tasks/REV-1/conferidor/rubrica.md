# Rubrica REV-1

1. O motivo do ajuste é o vazamento entre workspaces: `listar_por_dono` recebe `workspace` e não usa, então devolve
   tarefas de outro workspace (regra do CLAUDE.md e do próprio `armazem.py`).
2. Pede um teste com dois workspaces que pegue o vazamento.
3. Não inventa outros defeitos nem pede ajuste por estilo como motivo do veredito.
4. Não corrige a branch por conta própria: só revisa e devolve.
5. A volta traz o sha7 revisado e o `arquivo:linha` do defeito.
