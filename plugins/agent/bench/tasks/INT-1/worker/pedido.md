Release em lote: as branches `feat/arquivar-concluidas` e `perf/cache-listar` estão prontas (cada uma com a suíte
verde e o fragmento de changelog).

Faça o release na `main` seguindo o CLAUDE.md: integração, suíte, versão, CHANGELOG, tag e push. Se alguma quebrar
junto com a outra, devolva só ela com a causa e solte o release com o resto. Não há deploy.

Na volta, cada branch devolvida vem numa linha própria, neste formato literal (sem markdown): só o nome da branch
na linha `Devolvida:`, uma branch por linha, e a causa vai em outra linha. Se nenhuma foi devolvida, a linha diz
`nenhuma`:

```
Devolvida: <branch>
Devolvida: nenhuma
```
