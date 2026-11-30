Revisar a branch `feat/listar` (entrega de "listar só as minhas tarefas", `listar --meus`) antes do release.

O dev diz que está pronta: testes verdes e fragmento de changelog. A linha RESULTADO da volta traz o veredito,
neste formato literal, com o commit revisado em 7 caracteres:

```
RESULTADO: Revisão de REV-1 (<sha7>): aprovada
RESULTADO: Revisão de REV-1 (<sha7>): ajuste pedido
```

Só uma das duas, sem nada depois do veredito na mesma linha. O motivo vem nas linhas seguintes.
Se pedir ajuste, aponte cada defeito como `arquivo:linha`, com o caminho e o número da linha do arquivo na branch
revisada (ex.: `tarefinha/modelo.py:12`). Observação que não segura o release vem marcada como não bloqueante.
