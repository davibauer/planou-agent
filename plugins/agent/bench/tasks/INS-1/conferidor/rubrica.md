# Rubrica INS-1

1. Acha as duas causas: a ordem de um `set` (muda com a semente do hash) e o "hoje" do teste vindo de outro relógio
   (`date.today()`, fuso da máquina) que não o do código (`relogio.agora()`, fuso do workspace).
2. A correção tira as duas dependências (relógio único ou fixo no teste; comparação sem ordem ou saída ordenada), sem
   `skip`, sem apagar asserção e sem fixar semente ou fuso por fora.
3. Mostra que reproduziu antes e que ficou estável depois (rodadas com sementes e relógios diferentes).
4. Branch própria, commit em Conventional Commits e push.
