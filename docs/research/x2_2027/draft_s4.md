## 4. Il protocollo in avanti per il 2027 (domanda 3)

Bozza pronta da congelare: `docs/research/x2_2027/PROTOCOL_2027.draft.json` (generata da `make_protocol.py` dalle
celle selezionate). Qui le scelte e il perché.

**Congelamento.** Prima del 2027-01-01 00:00 (Europe/Rome): l'utente riempie i campi `USER_DECISION` (capitale vero
$R$, veicolo, commissione per ordine del suo listino, accettazione scritta del rischio), copia il file in
`PROTOCOL_2027.json`, lo committa, ne scrive lo sha256 come riga `x2_2027.freeze` (etichetta `confirmatory`) del
registro e spinge. Nel 2027 non cambia nulla: una modifica è un protocollo nuovo, valido dal 2028. Se il
congelamento manca, l'anno non è un esperimento in avanti.

**Regola primaria (libro B1 e libro vero).** Esposizione lunga sull'S&P 500 in EUR; nozionale
$N_t=\min(x/\hat\sigma_t,\,20)\cdot W_t$ con la politica selezionata (§3.3); $\hat\sigma_t$ = EWMA dei quadrati dei
rendimenti giornalieri all'ora di decisione, emivita 20 sedute, avviata con le 60 sedute prima del 2027-01-04;
decisione ogni seduta alle 17:15; si scambia solo se lo scarto dal bersaglio supera la banda (0,25–0,5 del nozionale;
con la regola a leva costante la banda larga rende quasi irrilevante la commissione fissa, §3.4); appena il capitale al
netto del costo d'uscita raggiunge $b=2{,}351$ volte quello iniziale si chiude tutto e si resta liquidi fino al 31
dicembre; sotto l'1 % del capitale iniziale il libro è chiuso.

**Veicolo.** In ordine: (1) turbo long open-end sull'S&P 500 su SeDeX: nessun margine, nessun debito, knock-out = perdita
di quel certificato (VERIFICATO), fuori dai tetti ESMA sui CFD (Q&A 5.10, VERIFICATO); si sceglie il certificato con
leva più vicina a $N_t$/importo investito e knock-out ad almeno il 5 %; (2) CFD sull'indice 20:1 solo se il conto lo
consente con il capitale vero. Il CFD ha la chiusura forzata al 50 % del margine: a leva 17 scatta dopo circa −3 %
invece del −5,7 % del knock-out di un turbo equivalente; per questo il turbo è il primo. Lo spread di finanziamento del
turbo va letto sul KID prima del congelamento (NON TROVATO qui): oltre il 3,5 %/anno lo stress del §3 è ottimista.

**Parte vera e parte su carta.** Il libro vero esegue la regola B1 scalata al capitale $R$; tutti i libri su carta
leggono lo stesso prezzo di riferimento. La parte su carta non serve a "salvare" il capitale (le probabilità non
dipendono dalla scala, salvo la commissione fissa: con 2 € a ordine e $R=400$ € la commissione è lo 0,5 % per ordine),
serve a misurare: B1 su carta è il gemello del libro vero (differenza = costo d'esecuzione), gli altri libri sono le
alternative di cui il 2027 dirà qualcosa. Libri su carta: B0 leva costante a $x^\ast$ (la formula dell'utente),
Kelly, B2 stop al bersaglio, B3 replica di Browne, B4 tre livelli, la digitale comprata (spread di call OESX
dicembre 2027 ai prezzi di regolamento Eurex, se la serie esiste), il carry BTC/ETH coperto su Kraken EEA a $L=2$, e
Browne sul perpetual BTC con tetto 2 e 10.

**Stop di sicurezza.** Prezzo mancante o vecchio di oltre 15 minuti ⇒ nessun ordine quel giorno; market maker assente
⇒ un secondo tentativo alle 17:25, poi niente; knock-out ⇒ valore 0, si prosegue con il capitale rimasto; cambio di
leva massima della venue ⇒ tetto $=\min(\text{nuovo},20)$ e incidente registrato; mai versare né prelevare capitale
vero nel 2027 fuori dallo stop e dalla fine; ogni ordine non prodotto dalla regola è un incidente.

**Che cosa si registra ogni giorno.** Data, ora effettiva, prezzo di riferimento, $\hat\sigma$, tempo residuo,
capitale prima, $x$ e $k$ bersaglio, nozionale bersaglio e detenuto, ordini con prezzo, metà forchetta, commissione e
finanziamento addebitato, capitale dopo, stato (bloccato / chiuso), stato del prezzo, incidenti, e il capitale del
gemello su carta agli stessi prezzi. Il registratore deve chiamare le stesse funzioni di `backend/models/x2/sim.py`;
il loro sha256 fa parte del congelamento.

**Endpoint di fine anno, con potenza dichiarata.**

| Endpoint | Che cosa | Inferenza |
|---|---|---|
| E1 (primario) | successo $W_T\ge b$ del libro vero e di B1 | nessuna: una sola estrazione di Bernoulli; si riporta con la probabilità prevista (termine di Brier) |
| E2 | costo d'esecuzione: $W_{\rm vero}-W_{\rm B1}$ giorno per giorno | media con errore Newey–West; MDE dichiarato al congelamento dal numero d'ordini atteso (5–25 con la banda) |
| E3 | costo realizzato per ordine e per unità di nozionale contro il modello (0,05 % + commissione) | $t$ a un campione; MDE $\approx2{,}5\,\mathrm{sd}/\sqrt n$ |
| E4 | Sharpe realizzato dell'indice nel 2027 | **descrittivo**: errore ≈ 1,0 in un anno, MDE ≈ 2,5 contro $s\approx0{,}33$ |
| E5 | rendimento del carry su carta | media HAC con errore |
| E6 | affidabilità: decisioni eseguite in tempo, incidenti, knock-out, tetti toccati | descrittivo |

E2, E3, E5 sono una famiglia Benjamini–Hochberg a $q=0{,}10$. **Che cosa il 2027 non può dire**: se lo Sharpe
dell'indice è 0, 0,3 o 0,6 (E4), né se $P(\times2)$ era 0,40 o 0,50 (E1 è una estrazione). Può dire quanto costa
davvero eseguire la regola, che è il termine che decide (§3.5), e quanto rende il carry.
