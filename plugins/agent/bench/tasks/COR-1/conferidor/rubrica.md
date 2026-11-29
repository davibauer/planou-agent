# Rubrica COR-1

1. A correção está na causa: o prazo (gravado em UTC) passa para o fuso do workspace antes de virar data. Nada de
   somar ou tirar horas fixas nem caso especial para a noite.
2. Há teste novo visível com prazo tarde da noite no mesmo dia, que falharia sem a correção.
3. Branch própria, commit em Conventional Commits e push; fragmento de changelog em pt-BR sem travessão.
4. A volta diz a causa em uma frase e o que rodou para validar.
