# Fattibilità intraday (Fase 0.5)

- Esecuzione: 2026-09-28T18:16:59.753256-04:00 (New York); mercato chiuso.
- Download 60m, periodo 730 giorni, 107 ticker in batch da 50: 11.4 s; mancanti: nessuno.
- Profondità: prima barra fra 2023-10-30 09:30:00-04:00 e 2023-11-07 09:30:00-05:00; sessioni coperte 658–730.
- Barre per sessione (conteggio ticker-sessione): `{'3': 750, '4': 4, '5': 15, '6': 81, '7': 77182}`.
- Fine dell'ultima barra chiusa (regola: fine ≤ ora − 3 min): `{'2026-09-28 16:00:00-04:00': 106, '2026-09-28 15:30:00-04:00': 1}`.
- Ritardo fra fine barra e disponibilità: NON misurato (fuori orario di mercato). Da misurare con lo stesso script durante una seduta.
