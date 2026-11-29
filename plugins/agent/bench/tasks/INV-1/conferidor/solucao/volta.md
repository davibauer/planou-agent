RESULTADO: feito (investigação, nada mudou).
Causa: a linha cfg-0002 (11:47:09) recarregou a config com armazem.trava_espera_ms=0. O backup (job-NNNN, a cada
30 min) segura a trava do armazém por cerca de um minuto; antes da recarga, o salvar que caía nessa janela esperava e
dava certo (WARN "esperou ... ms pela trava"). Depois dela, o mesmo salvar falha na hora ("salvar falhou: armazém
travado (espera 0 ms)"), e só dentro das janelas de backup: por isso é intermitente. Primeira falha: req-001199,
durante o job-0009.
Ruído sem relação: os avisos de push com 410 (o dia todo) e os GETs lentos.
Correção sugerida (não aplicada): voltar armazem.trava_espera_ms para 2000.
