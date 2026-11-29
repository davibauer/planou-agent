Adicionar o campo "prioridade" nas tarefas, seguindo o mesmo padrão do campo "etiqueta" em todo lugar:

- de 1 (mais alta) a 4; o padrão é 4, inclusive para tarefas antigas já gravadas sem o campo;
- valor fora de 1 a 4 é erro, como etiqueta inválida;
- gravação no JSON, CLI (`adicionar --prioridade N`) e filtro (`filtrar` e `listar --prioridade N`);
- na tela, "P1", "P2" ou "P3" ao lado do título; a P4, que é o padrão, não aparece;
- a próxima ocorrência de uma tarefa que repete mantém a prioridade, como mantém a etiqueta.
