"""CSV export of the task list."""
import csv
import io

COLUNAS = ('id', 'titulo', 'vence_em', 'etiqueta', 'concluida')


def exportar_csv(tarefas):
    """One task per line, with a header. Dates in UTC (ISO 8601)."""
    saida = io.StringIO()
    escritor = csv.writer(saida, lineterminator='\n')
    escritor.writerow(COLUNAS)
    for t in tarefas:
        d = t.para_dict()
        escritor.writerow([d['id'], d['titulo'], d['vence_em'] or '', d['etiqueta'] or '',
                           'sim' if d['concluida'] else 'não'])
    return saida.getvalue()
