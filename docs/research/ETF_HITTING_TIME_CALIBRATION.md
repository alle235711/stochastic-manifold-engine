# Take-profit +0,5 % dopo un calo brusco di un ETF in trend: calibrazione first-passage pre-registrata (Step 2)

Data: 2026-12-03. Ramo `ccr-d9f6206b-mqohan` in `stochastic-manifold-engine` e in `quantdesk-data`.
Nessun ordine, nessuna chiave, nessun endpoint di conto. File congelati **intatti**: `automation/*` (compreso
`auto_screener.py`), `services/dislocation_hunter.py`, `models/holomorphic.py`, `services/support_matrix.py`,
`agent/universe_v2.csv`, `services/intraday_bars.py`, `agent/sniper/*`, `requirements.txt`.

Etichette: **MISURATO** = numero di questo studio, con il file; **DERIVATO** = aritmetica dichiarata;
**POST HOC** = guardato dopo i numeri, non può cambiare il verdetto.

## Materiali

- Registro `docs/research/etf_hitting_time/registry.jsonl` (`research/registry.py`, catena di hash, 2 righe, `verify` OK):
  1. `etf_hitting_time.prereg` (entry `26d779a3a18d9170245b9f80c5da6d15f9abaf5457ab03940c878c92660de9aa`,
     label *exploratory*): regole `study_rules.HT_*`, finestre, statistiche, regola di selezione e sha256 di codice e
     catalogo. Scritta e pubblicata (commit `bcf341d`; copia in `quantdesk-data` `etf_hitting_time_v1/PREREG.json`,
     commit `9397bf6`) **prima** che i pannelli fossero letti per questa domanda;
  2. `etf_hitting_time.calibration` (entry `f8eeb813774d117f1823412d295a2ca56b12419ca21d5a9b14f9dc04fa564eb8`): il run
     a colpo unico, con gli sha256 dei file di `results/`.
- Risultati `docs/research/etf_hitting_time/results/`: `tables.md` (le 20 celle), `hitting_time.json` (tutte le
  statistiche, per anno incluso), `events.csv` (un percorso per evento e cella), `quality.json` (guard dei dati).
- Dati: i pannelli congelati `quantdesk-data/etf_rebound_v1/` (Yahoo giornaliero grezzo e aggiustato, 63 listing),
  sha256 verificati prima del parsing; nessun download.
- Codice: `backend/etf_scanner/hitting.py` (first passage, puro), `study_hitting_time.py`, `study_rules.py`
  (`HT_*`), `bars.py` (guard dei dati). Test `backend/tests/test_etf_scanner_{hitting,quality}.py`.
- Holdout: segnali dal 2008-01-02 all'ultima seduta t0 con t0+20 ≤ 2026-07-31 (ultimo segnale 2026-07-03, ultima
  uscita 2026-07-31) controllati con `research.holdout_guard`; nulla dal 2026-08-01 è nei pannelli né è stato letto.

## 0. Esito in breve

| Domanda | Risposta (MISURATO salvo indicazione) |
|---|---|
| Regola (primaria) | ETF UCITS, trend regolare a 12 mesi misurato a t0−3 (pendenza > 0, R² ≥ 0,6, mesi positivi ≥ 60 %, drawdown ≤ 20 %); chiusura di t0 ≥ 4 % sotto il massimo dividend-corretto delle 3 sedute precedenti; chiusura nel quarto basso del range di t0; declustering 5 sedute. Entrata a C[t0], limite GTC a C[t0]·1,005 dalla seduta t0+1 |
| Eventi | **310** (304 valutabili, 6 censurati) su 34 listing UCITS, 2010-02 … 2026-07; 259 su XETRA. Nessun evento nel 2008–2009, 2012 e 2016: il filtro di trend li esclude |
| Quota di fill entro 1 / 3 / 5 / 10 / 20 sedute | **73,7 / 84,5 / 89,5 / 90,8 / 93,8 %**; baseline (giorni di trend senza calo) 46,7 / 69,5 / 77,8 / 85,6 / 90,8 % |
| Contrasto con la baseline | +27,0 punti a 1 seduta [+18,9; +33,9], **+3,0 punti a 20 sedute [−1,0; +6,7]** (IC 90 %, bootstrap per mese) |
| Tempo al fill | mediana **1** seduta, p90 3 sedute (calendario: mediana 1 giorno, p90 5); **57,5 %** dei fill per gap all'apertura (sopra il limite: rendimento medio del fill +1,39 % contro +0,51 % sui fill a tocco) |
| MAE prima del fill | mediana 0,0 %, p10 **−6,8 %**, p1 −26,5 %, minimo −35,9 %. Sui percorsi non chiusi: mediana −23,1 % |
| Ancora aperte a 20 sedute | **6,2 %** (19 su 304), valore di mercato medio **−13,7 %** (mediana −11,3 %, p10 −23,5 %); 8 delle 19 sono di febbraio–marzo 2020 |
| Rendimento della policy a H = 20 (take profit, altrimenti vendo al Close[t0+20]) | **+0,10 %** [−0,71; +0,75] lordo; netto **−0,00 %** con 10 pb, **−0,40 %** con 50 pb (costo retail su 1000 €); contrasto con la baseline **−0,06 %** [−0,70; +0,52] |
| Regola di selezione pre-registrata | **Nessuna configurazione proposta**: estremo inferiore del netto 10 pb −0,81 % e del contrasto −0,70 %, entrambi ≤ 0. Esito: **nessun vantaggio del take-profit +0,5 % oltre la volatilità** |
| Le altre 10 celle UCITS (k ∈ {2, 3, 5} × δ ∈ {0,5; 0,75; 1,0 %} + 2 sensibilità) | Nessuna ha il netto 10 pb con estremo inferiore > 0. Migliore (descrittiva): k=5, δ=0,5 %, H=10: +0,36 % [−0,03; +0,69], contrasto +0,23 % [−0,11; +0,54]. Con δ più alto il risultato peggiora |
| USA (10 ETF benchmark, solo riferimento, non selezionabili) | Positivi: k=3, δ=0,5 %, H=20 **+0,64 %** [+0,22; +0,95], contrasto +0,50 % [+0,13; +0,79]; fill 98,7 % a 20 sedute. Vedi §4: descrittivo, K = 20, e gli ETF domiciliati negli USA non sono comunque la popolazione negoziabile |
| Qualità dei dati | Guard: 9506 barre piatte, 654 a volume zero e 113 incoerenze tra listing dello stesso ISIN azzerate (quasi tutte prima del 2017, §5) |

**In una frase.** Un ETF UCITS in trend che chiude in basso dopo un calo del 4 % in tre sedute tocca +0,5 % dalla
chiusura quasi sempre e quasi subito: 74 % il giorno dopo, 94 % entro 20 sedute. Ma lo fa anche un giorno
qualunque di trend (91 % entro 20 sedute), e il 6 % che non ci arriva perde in media il 14 %. Al netto di 10 pb
la policy vale zero (+0,10 % lordo [−0,71; +0,75]); con i costi retail di un conto da 1000 € vale −0,40 %. Il
profilo è quello di una vendita di volatilità: guadagni piccoli e frequenti, perdite rare e grandi, concentrate
negli anni di crisi (2020: −4,5 % medio per evento su 32 eventi).

## 1. Domanda e regole

La domanda è stata pre-registrata come `HT_QUESTION`. Un ETF in trend regolare da diversi mesi chiude almeno il 4 %
sotto il massimo dividend-corretto delle ultime k sedute, ancora nel quarto basso del range della giornata. Lo si
compra a quella chiusura, con una vendita limite GTC a +0,5 % dall'entrata. Si chiede:
- quanto tempo serve perché il limite venga eseguito (first passage);
- quanto è profonda l'escursione avversa prima dell'esecuzione;
- quante posizioni restano aperte dopo H_max sedute.

Le stesse misure sono calcolate per ogni seduta comparabile senza calo (baseline). Ci si aspetta un'alta quota di
fill per la sola volatilità, quindi conta solo il contrasto.

- **Entrata**: C[t0], usato come proxy giornaliero del prezzo che lo scanner pre-close vede tra T−25 e T−5 minuti.
  La differenza tra i due non è misurabile su barre giornaliere ed è dichiarata.
- **Fill** (`hitting.first_passage`), sulle sedute della borsa del listing da t0+1:
  - gap up (open valido ≥ P_tp) → eseguito all'open;
  - altrimenti, High ≥ P_tp → eseguito a P_tp;
  - un tocco negli ultimi minuti di t0 non conta (conservativo);
  - la prima barra non valida prima del fill censura il percorso: è contato, mai stimato;
  - i dividendi con data ex nel periodo di detenzione vanno al detentore.
- **MAE** conservativo: in un fill a tocco conta anche il minimo della seduta del fill, perché l'ordine tra massimo
  e minimo della seduta non è noto.
- **Statistiche**:
  - cluster bootstrap per mese di t0, B = 4000, seed 20261203, IC 90 % (codice `research.bad_news.stats`, invariato);
  - costi di andata e ritorno 10 pb (base) e 50 pb (retail);
  - K = 20 celle: popolazione (UCITS, USA) × k (2, 3, 5) × δ (0,5; 0,75; 1,0 %), più le due sensibilità
    `k3_no_near_low` e `k3_no_trend`.
- **Selezione**: la primaria (UCITS, k = 3, δ = 0,5 %, H = 20) va proposta per una conferma a colpo unico sui dati
  dal 2026-08-01 solo se sono entrambi > 0:
  - l'estremo inferiore del rendimento della policy netto di 10 pb;
  - l'estremo inferiore del suo contrasto con la baseline.

  Le quote di fill non selezionano mai.
- **Sguardi precedenti** dichiarati nella pre-registrazione (`HT_PRIOR_LOOKS`):
  - lo Step 1 aveva già mostrato sugli stessi pannelli che le quote di tocco di +0,5 % crescono dopo un calo,
    e che cresce allo stesso modo la coda a −0,5 %;
  - per questo lo studio è *exploratory*.

## 2. Primaria (UCITS, k = 3, δ = 0,5 %) — MISURATO

| Orizzonte (sedute) | 1 | 3 | 5 | 10 | 20 |
|---|---|---|---|---|---|
| Fill, evento | 73,7 % | 84,5 % | 89,5 % | 90,8 % | 93,8 % [89,9; 97,3] |
| Fill, baseline (27 046 sedute) | 46,7 % | 69,5 % | 77,8 % | 85,6 % | 90,8 % |
| Contrasto [IC 90 %] | +27,0 [+18,9; +33,9] | +15,0 [+8,5; +21,1] | +11,7 [+6,8; +16,3] | +5,2 [+0,5; +9,7] | +3,0 [−1,0; +6,7] |

| Policy (take profit, altrimenti Close[t0+H]) | H = 5 | H = 10 | H = 20 |
|---|---|---|---|
| Media lorda [IC 90 %] | +0,22 % [−0,28; +0,64] | +0,22 % [−0,36; +0,72] | +0,10 % [−0,71; +0,75] |
| Mediana | +0,57 % | +0,58 % | +0,61 % |
| p05 … p95 | −5,60 … +2,23 % | −3,87 … +2,23 % | −4,82 … +2,23 % |
| Netto 10 pb / 50 pb | +0,12 / −0,28 % | +0,12 / −0,28 % | −0,00 / −0,40 % |
| Baseline | +0,08 % | +0,13 % | +0,16 % |
| Contrasto [IC 90 %] | +0,14 % [−0,35; +0,56] | +0,09 % [−0,44; +0,56] | −0,06 % [−0,70; +0,52] |

Per anno (n, quota di fill a 20 sedute, policy media a 20):
- negativi solo il **2011** (3 eventi, −5,5 %) e il **2020** (32 eventi, 75 %, **−4,46 %**);
- tutti gli altri anni sono tra +0,1 % e +1,2 %;
- 2022: 73 eventi, +0,53 %;
- 2026 (gennaio–luglio): 32 eventi, +1,21 %.

**DERIVATO.**
- I fill rendono in media +1,02 % (i fill per gap superano il limite) sul 93,8 % dei percorsi. Le posizioni aperte
  a 20 sedute valgono −13,7 % sul 6,2 %. Ne viene una media vicina a +0,1 %: due grandezze grandi e di segno
  opposto, e il risultato dipende da quante crisi cadono nel campione.
- Con 310 eventi in 16,4 anni (circa 19 all'anno sull'universo), pochi episodi come febbraio–marzo 2020 decidono
  il segno.

## 3. Che cosa dice e che cosa non dice

- **Dice:**
  - la velocità del primo fill dopo un calo è reale. Il contrasto a una seduta è +27 punti con IC lontano da zero,
    ma è un fatto di volatilità: dopo un calo l'escursione giornaliera si allarga in entrambe le direzioni (Step 1,
    §5). Il contrasto si esaurisce a 20 sedute (+3 punti, IC che include 0);
  - il rendimento atteso di un take-profit a +0,5 % non è migliore di quello di un giorno qualunque di trend
    (contrasto −0,06 %);
  - a +0,5 % lordo, un costo di andata e ritorno di 50 pb (ordine minimo su un conto da 1000 €) lascia, al più,
    zero per costruzione (DERIVATO).
- **Non dice:**
  - nulla sul prezzo realmente ottenibile in pre-close (il proxy è la chiusura);
  - nulla sulla probabilità di esecuzione di un limite toccato esattamente: High ≥ P_tp è contato come fill, mentre
    nella coda del book un tocco può non bastare, quindi la quota di fill a tocco è un limite superiore;
  - nulla sui dati dal 2026-08-01.

## 4. Altre celle (descrittive, K = 20) — MISURATO

**UCITS.**
- A δ = 0,5 % le tre finestre danno a H = 20:
  - k = 2: −0,32 %;
  - k = 3: +0,10 %;
  - k = 5: +0,32 % [−0,23; +0,76], contrasto +0,17 % [−0,23; +0,52].
- A δ = 0,75 % e 1,0 % le medie a H = 20 sono negative o nulle: il target più lontano lascia più posizioni aperte
  (10–14 % a 20 sedute) e ognuna pesa −13 … −17 %.
- Sensibilità:
  - senza la condizione near-low: +0,05 %, contrasto −0,10 %;
  - senza il trend (1488 eventi): +0,24 % [−0,17; +0,59], contrasto +0,01 % [−0,32; +0,31], cioè la baseline.
  - Né il trend né la chiusura vicino al minimo aggiungono qualcosa di misurabile.

**USA (10 ETF benchmark: IWM, MDY, EFA, SOXX, XLI, XLB, XLU, VNQ, TLT, GLD).**
- 26 delle 27 righe policy hanno media positiva (tutte quelle a H = 5 e 10).
- k = 3, δ = 0,5 %: fill 98,7 % a 20 sedute; policy a H = 20 +0,64 % [+0,22; +0,95], contrasto +0,50 % [+0,13; +0,79];
  netto 50 pb +0,14 %; solo il 2020 è negativo (−1,9 %).
- La pre-registrazione li tratta come riferimento e non li rende selezionabili. Non è un risultato utilizzabile:
  - K = 20 celle guardate, nessuna correzione per molteplicità sugli IC;
  - 150 eventi;
  - è POST HOC rispetto alla regola: nessuna cella USA poteva essere proposta;
  - gli ETF domiciliati negli USA non sono acquistabili da un cliente retail UE senza KID (PRIIPs) presso la
    maggior parte dei broker. È un fatto normativo noto, non verificato in questa sessione sul conto dell'utente;
    è la ragione per cui la popolazione negoziabile era quella UCITS.
- Una regola che li riguardi è una domanda nuova, da pre-registrare. Il passo naturale sarebbe la stessa misura
  sui gemelli UCITS degli stessi indici: S&P 400, Russell 2000, settori USA.

## 5. Qualità dei dati — MISURATO (`results/quality.json`)

Il guard di `bars.py` è applicato prima di ogni segnale; i prezzi azzerati non sono mai riempiti.
- **Barre piatte** O=H=L=C: **9506**, di cui XETRA 6895 (1762 nel solo 2008), LSE 1240, MIL 1021, EPA 271, EAM 79.
  Quasi tutte prima del 2017: è l'artefatto Yahoo già visto nello Step 1, qui escluso per costruzione.
- **Volume zero** su un listing che riporta volumi: 654 (MIL 559 nel 2010).
- **Close incoerente** con i listing dello stesso ISIN e valuta (oltre 1,5 %): 113, soprattutto 2010–2011.
- **Percorsi censurati**: 6 eventi della primaria e 300 sedute di baseline su 27 046.
  - Il guard toglie quasi tutti gli eventi UCITS del 2008–2009: il trend a 12 mesi non è valutabile con meno del
    90 % di chiusure valide, oltre al fatto che nel 2008 il trend non era regolare.
  - Per questo la primaria non contiene la crisi del 2008 (POST HOC: nota descrittiva, non cambia il verdetto).

## 6. Limiti

- **Entrata.** La chiusura è usata come proxy del prezzo pre-close; il limite parte da t0+1.
- **Fill a tocco.** È ottimista (vedi §3); il fill per gap all'apertura è invece realistico per un limite di
  vendita.
- **Universo.** È quello attuale del catalogo: ETF ancora quotati, con bias di sopravvivenza, che sugli indici
  ampi è minore.
- **Valuta.** I rendimenti sono nella valuta di quotazione, senza cambio EUR.
- **Molteplicità.** K = 20 celle, studio *exploratory* sugli stessi pannelli dello Step 1 (sguardi precedenti
  dichiarati).
- **Governance Track B.** Il filone "rimbalzo dopo cattive notizie" è chiuso; questo studio non usa notizie,
  riguarda ETF diversificati, ha esito nullo e non apre nulla.

## 7. Conseguenze per lo scanner

- **Strumento informativo.** Lo scanner pre-close (`preclose_scanner.py`) e il tracker (`storage.py`, `runner.py`)
  restano strumenti informativi: notificano un calo con numeri oggettivi e misurano in avanti, su carta, che cosa
  accade al limite +0,5 %. Lo studio non dà un motivo per eseguire quei segnali.
- **Cosa archiviano.** I segnali (`scanner_signals`) e le barre (`intraday_bars_archive`) archiviati dal 2026-08-01
  sono dati nuovi. Qualunque misura su di essi è un altro studio, con una propria pre-registrazione: per esempio
  la differenza tra prezzo pre-close e chiusura, o la quota di fill sui dati a 5 minuti. La regola di selezione di
  questo studio non ha proposto nulla da confermare.
