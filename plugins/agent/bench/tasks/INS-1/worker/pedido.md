O teste `test_resumo_do_dia` (tests/test_resumo.py) falha de vez em quando: na CI de outra máquina, para quem roda
`python3 -m unittest` direto em vez do `./testes.sh`, perto da meia-noite e com `TAREFINHA_AGORA` definido no shell
(quem faz demonstração deixa ele lá). Pelo `./testes.sh`, nesta máquina, quase sempre passa.

Deixe o teste estável de verdade, sem depender do `testes.sh`. Não pule nem apague teste.
