## 2. Lo Sharpe netto raggiungibile (domanda 1)

### 2.1 Che cosa conta

Per la Prop. 3 conta un solo numero: lo Sharpe $s$ del portafoglio di tangenza di ciò che si può negoziare, al netto
dei costi che scalano con la posizione, *inclusi* i premi che si possono mettere a leva. Un premio vincolato dal
capitale (il carry coperto) non entra in $s$ ma in $r$ (§1.7). La correzione per la molteplicità usa tutte le prove
del progetto: $K=188$ (185 righe dei registri sotto `docs/research/**` e `docs/crypto/**` al commit della
pre-registrazione, più le 3 stime di questo studio), Bonferroni unilaterale al 95 %, $z=3{,}46$.

### 2.2 Tabella 2.1 — premi accessibili, Sharpe netto e limite corretto per il progetto

| Premio | Veicolo per 1000 € dall'Italia | Finestra | Sharpe netto (SE) | LB$_{K=188}$ | Fonte |
|---|---|---|---|---|---|
| **Mercato azionario (U1)**, netto di 2 %/anno di spread di finanziamento | turbo long su SeDeX (fuori dai tetti ESMA, VERIFICATO) o CFD 20:1 | 1926-07 … 2026-07 | **0,341 (0,101)** | −0,01 | MISURATO, `results/data.json` |
| idem, ultimi 20 anni | | 2006-08 … 2026-07 | 0,466 (0,195) | −0,21 | MISURATO |
| idem, future (finanziamento implicito −0,5 %) | MES: un contratto vale da solo più del capitale | 1926–2026 | 0,43 (0,10) | 0,08 | PREMIA_X2 |
| **BTC perpetual lungo (U2)**, netto del funding pagato | Kraken EEA (leva retail 2:1 o 10×, NON TROVATO) | 2020-01 … 2024-12 | 0,901 (0,437) | −0,61 | MISURATO |
| Trend BTC/ETH | perpetual | 2020-04 … 2024-12 | 0,79 (0,46) | −0,80 | PREMIA_X2 |
| Carry coperto BTC/ETH, $L=2$ | perpetual corto + spot lungo | 2020–2024 | 5,06 (0,84) | 2,15 | PREMIA_X2; **vincolato dal capitale**: entra come $r\approx9\,\%$ lordo, non come $s$ |
| TSMOM 58 future | non costruibile con 1000 € | 1985–2026 | 0,90 (0,16); 0,37 ultimi 20 anni | 0,35 | PREMIA_X2 |
| Fattori AQR "Century" (future) | non costruibile con 1000 € | 1926–2026 | 0,79 (0,11) | 0,41 | PREMIA_X2 |

**Combinazioni.** Con due premi di Sharpe $s_1,s_2$ e correlazione $\rho$ la tangenza vale
$s_{\rm tan}^2=(s_1^2+s_2^2-2\rho s_1s_2)/(1-\rho^2)$. Indice e BTC hanno $\rho=0{,}57$ (mensile 2021-04…2024-12,
PREMIA_X2 `combine.json`, MISURATO): con le medie di pianificazione (0,33; 0,51) $s_{\rm tan}=0{,}51$, cioè **quanto il
BTC da solo**; con le stime puntuali (0,34; 0,90) $0{,}92$, ancora quasi solo BTC. Combinare non alza lo Sharpe in modo
utile, e l'incertezza di quello del BTC ($\pm0{,}44$) domina.

**Il carry si può mettere a leva?** Non ho trovato un modo legale e accessibile con 1000 € (PREMIA_X2 Prop. 4 resta):
la gamba lunga si paga per intero; sostituirla con un future a scadenza scambia il funding con la base (in media
uguali per arbitraggio); prendere a prestito per comprare spot costa il tasso di margine (Kraken margin, NON
VERIFICATO), confrontabile o superiore al funding. Il modo in cui il carry aiuta è come rendimento della liquidità
ferma (§1.7): +1,3–2,6 punti di $P^\ast$ con $r=3$–$6\,\%$, a prezzo di una seconda venue e di trasferimenti.

### 2.3 La distribuzione di pianificazione (pre-registrata)

Prior $\mathcal N(0;0{,}5^2)$ su $s$, verosimiglianza $\mathcal N(\hat s;\mathrm{SE}^2)$ del campione netto:

| | $\hat s$ (SE) | media a posteriori ± dev. std. |
|---|---|---|
| U1 indice, 1926–2026, netto di 2 % | 0,341 (0,101) | **0,327 ± 0,099** |
| U1, ultimi 20 anni | 0,466 (0,195) | 0,405 ± 0,181 |
| U2 BTC perpetual, 2020–2024 | 0,901 (0,437) | 0,511 ± 0,329 |

L'indice ha lo Sharpe meno incerto perché ha cento anni di dati; non è il più alto. Il BTC ha la media più alta ma
un errore tre volte maggiore, e la sua finestra è la più rialzista della sua storia.
