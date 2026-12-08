Solo descrizione dei numeri sopra; nessun verdetto e nessuna indicazione operativa. Tutte le cifre sono in-sample, su un
universo con survivorship bias, e ogni «prime 5» è il massimo su 86 configurazioni per filtro e costo (più dei 6.498
trial totali): i valori massimi sono distorti verso l'alto per costruzione.

**Parte 1 — raggiungibilità.** Su tutti i 10.100 segnali operabili (c = 1 €, 10 bp), la soglia netta +0,5 % è toccata
dall'High prima dello stop −3 % sulla chiusura nel 63,4 % [62,5; 64,4] dei casi entro 1 seduta, 73,5 % entro 2, 77,5 %
entro 3, 80,7 % entro 5, 82,7 % entro 10 (base Close: 37,7 %, 52,2 %, 60,5 %, 67,4 %, 71,9 %); per +1,0 % netto, base
High: 49,4 %, 62,9 %, 68,5 %, 73,3 %, 77,3 %. Per i soli idiosincratici (N = 2.290) a h = 5: 84,0 % [82,4; 85,4] per +0,5 %
e 75,9 % [74,1; 77,6] per +1,0 %. Gli IC sono Wilson e trattano i segnali come indipendenti: sono stretti rispetto
alla dipendenza reale fra segnali della stessa data. Celle con p ≥ 0,90 a +0,5 %: 96 su 3.120, di cui 48 con N ≥ 30;
celle con p ≥ 0,75 a +1,0 %: 482 su 3.120, di cui 382 con N ≥ 30. «Raggiungere» una soglia non è «uscire in quella
soglia»: la frequenza di raggiungimento ignora la distribuzione delle uscite perdenti (vedi `P_scalp`).

**Parte 2 — policy.** `P_scalp(x)` ha r ≥ x nell'85 % (x = 0,5 %) e 80 % (x = 1,0 %) dei trade L1 (filtro `tutti`,
1 €, 10 bp) ma EV netto negativo a 1 € e a 3 € in tutte e quattro le combinazioni filtro × x (a 1 €: −2,5; −1,8; −1,5;
−1,2 €; a 3 €: da −5,4 a −4,6 € per trade su 700 €); a 0 € l'EV è −1,2 e −0,6 € per x = 0,5 % e +0,09 e +0,55 € per
x = 1,0 % (`tutti`, idiosincratici): le uscite perdenti (stop −3 % sulla chiusura, con gap fino a −29 % in marzo 2020)
pesano più dei 0,5–1,0 % guadagnati. `P0` ha EV +0,66 € per trade a 1 € (N = 6.917, r medio +0,105 %, mediano +2,52 %,
frequenza r ≥ 0,5 % 53,5 %, PF 1,04), +2,66 € a 0 €. Le policy P1/P2/P3 hanno, a 1 €, 51 su 86 configurazioni L1 con EV
medio positivo (N ≥ 30) e a 0 € 84 su 86; **a 3 € nessuna configurazione ha EV positivo, né a L1 né a L2 (0/86)**. A 1 €, il
massimo EV L1 è +3,44 € per trade (`P3|a0,5|trail1,5|H20`, filtro idiosincratici, N = 1.917, r medio +0,511 %,
frequenza r ≥ 0,5 % 44,2 %, mediano −0,09 %: la distribuzione è asimmetrica, pochi trade grandi); nel filtro `tutti`
il massimo L1 è `P0` (+0,66 €).

**Confronto con `P_scalp`.** Nel filtro `tutti`, nessuno dei 82 confronti appaiati L1 (1 €) ha l'IC 95 % della
differenza di EV per trade che esclude 0 (differenza puntuale +0,5…+3,3 € per trade); nel filtro idiosincratici l'IC
esclude 0 (lo > 0) in 76 su 82 (differenza puntuale +1,5…+5,1 € per trade). In entrambi i filtri la frequenza di r ≥ x
è più bassa di 21–53 punti percentuali rispetto a `P_scalp(x)`. A L2 (portafoglio a un posto,
700 € fissi) la differenza mensile media rispetto a `P_scalp` ha IC bootstrap per mese con estremo inferiore > 0 in 82 su 82 confronti
(1 €), perché `P_scalp` è negativo; 82 confronti per filtro, non corretti per molteplicità.

**Stabilità.** Nel filtro `tutti` nessuna delle 43 policy ha EV L1 positivo in entrambe le metà cronologiche (confine
2020-03-10): metà 1 negativa (−5,6 € per `P0`), metà 2 positiva (+6,2 € per `P0`); 41 su 43 positive nella seconda
metà, 0 nella prima. Nel filtro idiosincratici 41 su 43 hanno EV positivo in entrambe le metà (es. `P3|a0,5|trail1,5|H20`:
+3,58 € e +3,37 €); il campione idiosincratico della prima metà è più piccolo (≈ 614 contro ≈ 1.303 trade); non è stato analizzato
il perché.

**L2 (700 € fissi, un posto).** Tutte le policy fanno 1,2–2,3 trade/mese (mediana 1,5; 228–507 trade totali per le
policy con N ≥ 30 a 1 €: da 228 a 507); i segnali saltati per slot occupato sono ≈ 9.800 su 10.100 per `P0`. Il drawdown massimo sequenziale
in € (somma cumulata dei P&L, senza ricomporre il capitale) è 395 € (56 % di 700 €) per `P2|a1|step0,5|B|close|H20`, 523 €
(75 %) per `P0`, 1.262 € (180 %) per `P_scalp(0,5 %)` (che nei 18 anni perde in totale 1.258 € a 1 €).

**Sensibilità.** FX costante (ultimo tasso) invece del point-in-time all'ingresso: variazioni di EV ≤ 0,02 € per
trade sulle sei policy confrontate. **Conversione FX alla data di uscita** (invece che al tasso di `t0`): lo scarto di
EV per trade (L1, ambito intero) va da +0,03 a +0,95 € (media +0,38 €, tutte e 258 le configurazioni con scarto
positivo), cioè è dello stesso ordine di grandezza dell'EV delle policy migliori (0,4–3,4 €); sull'insieme di tutti i 10.100
segnali (senza R9) lo scarto per `P0` è −0,01 € e sui 3.183 segnali scartati da R9 è −2,1 €: lo scarto dipende da
quali segnali sono trattenuti (segnali raggruppati nel tempo, ripartizione per anno non analizzata), non è stato
verificato che sia una deriva sistematica del cambio né che sia rumore.
L'accredito dei dividendi sposta il rendimento medio al più di +0,06 punti percentuali (≈ 0,44 € su 700 €).
Il rischio di cambio durante la detenzione **non è nei numeri principali** e non è trascurabile a questa scala.

**Cosa non è in questi numeri.** Nessuna correzione per molteplicità; nessun hold-out (i dati dal 2026-08-01 non sono
stati letti); nessuna stima di slippage oltre i 10 bp dichiarati; il prezzo di ingresso è la chiusura di `t0`, non il
prezzo pre-close live; l'ordine intrabarra è ignoto (stop prevale); le policy P1/P2/P3 non sono pre-registrate come
ipotesi di direzione: sono il minimo di un campo di 43.
