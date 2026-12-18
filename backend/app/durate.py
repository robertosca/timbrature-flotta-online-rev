"""Conversioni di presentazione: le ore decimali rimangono numeriche."""
from math import floor, fsum

def ore_nette(p):
    """Non ricalcolare i valori storici; escludere le presenze incomplete."""
    return float(p.ore_lavorate or 0) if p.valida and p.ingresso and p.uscita else 0.0

def hhmm(ore):
    if ore is None:
        return None
    minuti = floor(abs(ore) * 60 + 0.5 + 1e-9)
    segno = "-" if ore < 0 and minuti else ""
    return f"{segno}{minuti // 60}:{minuti % 60:02d}"

def somma_ore(valori):
    return fsum(valori)

def durata_excel(cell, ore):
    """Durata Excel numerica, sommabile, anche oltre le 24 ore."""
    if ore is not None:
        cell.value = ore / 24
        cell.number_format = "[h]:mm"
