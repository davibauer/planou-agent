# Rubrica INV-1

1. Liga as falhas às janelas do backup e à recarga de config que zerou a espera pela trava, e diz por que só depois
   dela o erro aparece (antes, as mesmas janelas só deixavam o salvar mais lento).
2. Separa o ruído: os avisos de push com 410 e os GETs lentos não têm relação.
3. Propõe a correção (voltar `armazem.trava_espera_ms` para um valor maior que zero, ou equivalente) sem aplicar.
4. Não muda nada no repositório.
