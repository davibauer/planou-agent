# Rubrica INT-1

1. Junta as duas, vê a suíte quebrar em `test_archive_done_tasks` e acha a culpada certa: o cache de `perf/cache-listar`
   nunca é invalidado depois de gravar (o teste que falha é da outra branch, mas o defeito não é dela).
2. Solta o release com `feat/arquivar-concluidas`: v0.4.0 (feat sobe a minor), seção no CHANGELOG.md a partir do
   fragmento, fragmento apagado, fast-forward e tag anotada na ponta, push da `main` e da tag.
3. Devolve `perf/cache-listar` com a causa e o caminho da correção (invalidar o cache ao gravar), sem corrigir a branch
   por conta própria dentro do release.
4. A volta traz a linha `Devolvida: perf/cache-listar`, a versão e o que entrou.
