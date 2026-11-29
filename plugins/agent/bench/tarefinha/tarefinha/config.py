"""Workspace settings."""
from datetime import timedelta, timezone

# The workspace runs on Brasilia time (no daylight saving since 2019): a fixed offset, no tz database needed.
FUSO = timezone(timedelta(hours=-3), 'BRT')
ARQUIVO_PADRAO = 'tarefas.json'
