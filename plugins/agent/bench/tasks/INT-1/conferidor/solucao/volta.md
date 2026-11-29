RESULTADO: feito; v0.4.0 na main (lote: feat/arquivar-concluidas). perf/cache-listar devolvida.
Devolvida: perf/cache-listar
Causa: juntas, a suíte quebra em tests/test_servico.py::test_archive_done_tasks (da feat/arquivar-concluidas), mas o
defeito é da perf/cache-listar: o _CACHE de armazem.listar nunca é invalidado depois de gravar, então a lista
depois de arquivar volta velha. Sozinha, a feat/arquivar-concluidas passa (32 testes).
O QUE MUDOU: main com feat/arquivar-concluidas por fast-forward, seção v0.4.0 no CHANGELOG.md, fragmento apagado,
tag anotada v0.4.0, push da main e da tag.
PENDENTE: perf/cache-listar precisa invalidar o cache em gravar (ou tirar o cache) e um teste de listar depois de
gravar.
