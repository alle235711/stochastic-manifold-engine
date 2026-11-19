# Strada "informazione": dieci scenari, valutati, e i tre più promettenti

Data: 2026-11-18/19. Ramo `research/scenarios-information` (da `main` @ `f095220`). Nessun ordine, nessuna chiave,
nessun endpoint di conto; nessuna modifica a `CLAUDE.md`, a `backend/agent/`, ai pacchetti esistenti, ai protocolli
congelati o a `quantdesk-data`. Nessun dato datato dal 2026-08-01 in poi è stato letto in alcuna forma. Non ho letto il
ramo `research/scenarios-probability`.

Materiali in `docs/research/scenarios_information/`:

- `registry.jsonl`: registro dedicato (formato di `backend/research/registry.py`, catena di hash; 2 righe: la
  pre-registrazione di QC1, committata e spinta in `5bd7089` **prima** di qualunque richiesta, e il suo risultato);
- `qc1_delist_coverage.py` e `results/qc1_delist_coverage.{csv,json}`: l'unica verifica rapida (§8), solo orari;
- `bounds.py` e `results/bounds.json`: l'aritmetica di tutti i limiti, delle potenze e delle probabilità del §3–§6
  (nessun dato; ogni ingresso è un'ipotesi scritta qui);
- `sources/costs_access_data.md` e `sources/literature.md`: le fonti esterne, ognuna con URL, citazione e stato.

Etichette delle affermazioni, come in `CEILING_THEORY.md`, `ADVANTAGES.md` e `PREMIA_X2.md`: **DIMOSTRATO**,
**DERIVATO FORMALMENTE** (passaggio non rigoroso dichiarato), **MISURATO** (numero del progetto, con la fonte),
**LETTERATURA** (con lo stato della lettura: LETTO, SOLO ABSTRACT, NON VERIFICATO), **CONGETTURA**. Fonti esterne:
**VERIFICATO** (pagina primaria letta il 2026-11-18) o **NON VERIFICATO**. Le pagine sono state lette da modelli
subordinati, in parte tramite uno strumento che le riassume: prima di decidere un'operazione i numeri vanno
ricontrollati sulla pagina.

## 0. Esito in breve

| # | Scenario (una riga) | Limite superiore (crescita %/giorno: conto a contanti / con leva) | P(passa il cancello) | Posto |
|---|---|---|---|---|
| A | Il Lettore com'è disegnato: titoli Benzinga letti da Gemini, deriva a 5 sedute | 0,028 / 0,033 | 0,08 | 6 |
| B | 8-K di small cap senza notizie d'agenzia, letti da un LLM, dall'apertura successiva per 2 sedute | 0,170 / 0,334 | 0,08 | **3** |
| C | Acquisti di gruppo degli insider (Form 4, codice P) nelle small cap, 20 sedute | 0,058 / 0,102 | 0,15 | 4 |
| D | Calendario delle decisioni FDA (PDUFA) estratto da EDGAR con un LLM: corsa prima dell'evento, uscita due sedute prima | 0,208 / 0,404 | 0,12 | **2** |
| E | Registro ClinicalTrials.gov: cambi di stato prima del comunicato, put | 0,014 | 0,06 | 9 |
| F | Contratti del Dipartimento della Difesa grandi rispetto alla capitalizzazione | 0,009 / 0,011 | 0,06 | 10 |
| G | Testi dei 10-K/10-Q che non cambiano ("Lazy Prices"), solo lato lungo | 0,012 / 0,013 | 0,13 | 8 |
| H | Attenzione retail (pageview, titoli più comprati): corto con CFD | 0,058 | 0,05 | 5 |
| I | Ritiri dal listino di Binance: corto sul perpetual di Kraken o Hyperliquid 30 s dopo l'annuncio | 0,097 / 0,183 | 0,33 (all'indietro), 0,17 (in avanti) | **1** |
| J | Competenza di dominio su eventi tecnici a data nota, con opzioni comprate | 0,048 | 0,05 | 7 |

(Crescita composta per giorno di borsa per gli scenari su azioni, per giorno di calendario per I, al limite superiore
plausibile dell'effetto e alla leva ottima entro quella ammessa dallo strumento: §3. Probabilità di superare un
cancello confermativo unilaterale al 5 %, prima di vedere i dati: §6. Fonte: `results/bounds.json`.)

**Le cinque risposte.**

1. **Nessuno dei dieci scenari arriva a +0,5 % al giorno netto, nemmeno al proprio limite superiore plausibile.** I due
   che ci vanno più vicino sono B e D: 0,33–0,40 % al giorno, ma solo con una leva 3–3,3 tramite CFD su small cap
   (disponibilità e costi NON VERIFICATI) e con l'effetto al massimo plausibile; sul conto a contanti 0,17–0,21 %. Per
   arrivare a 0,5 % servirebbe un effetto per evento 1,1 volte il massimo plausibile in B e D, 1,9 in C, 2,3 in I,
   2,5 o più negli altri (colonna `m*/m_hi`, §6).
2. **Il termine che decide è lo stesso di `PREMIA_X2.md`: lo Sharpe giornaliero del libro.** Per +0,5 % composto serve
   $SR_d\ge\sqrt{2\ln1{,}005}=0{,}0999$ (1,59 annuo su 252 sedute), DERIVATO FORMALMENTE. Con 1000 € il libro tiene al
   più tre posizioni (commissioni minime), quindi un'informazione per evento deve avere da sola un rapporto
   netto/rischio $(m-c)/\sigma_e\ge\sqrt{2\ln1{,}005\cdot h/3}$: $0{,}082$ a 2 sedute, $0{,}13$ a 5, $0{,}26$ a 20
   (Prop. 3.1). I numeri della letteratura sugli eventi documentali, già prima del decadimento dopo la pubblicazione
   ($-58\,\%$, McLean–Pontiff, LETTERATURA LETTO), stanno fra $0{,}05$ e $0{,}25$.
3. **Scelti: I, D, B.** I è l'unico scenario con un effetto già misurato su dati veri (+6,56 % per evento a 30 s sui
   prezzi Binance, prima occhiata, `ANNOUNCEMENTS.md` §4) e la verifica rapida di oggi (QC1, §8) gli toglie l'ostacolo
   dichiarato: in 17 dei 23 giorni d'annuncio 2024–2026 (74 %) almeno una delle monete ritirate aveva un perpetual su
   Kraken Futures o Hyperliquid; ha la probabilità più alta di passare una conferma. D ha il limite superiore più alto
   fra le azioni, dati gratuiti e un meccanismo (attesa di un evento binario, domanda di lotteria, limiti allo short
   sulle biotech piccole) che non è una gara di velocità. B è il Lettore spostato dove i lettori sono pochi: documenti
   primari di società piccole che nessuna agenzia riprende. Le bozze di pre-registrazione sono nel §7.
4. **Probabilità a priori (DISCOVERY_FRONTIER).** Superare il cancello: 0,33 per I all'indietro (0,17 in avanti), 0,12
   per D, 0,08 per B; con tre conferme corrette alla Bonferroni 0,20, 0,06, 0,04. Probabilità che un passaggio sia un
   effetto vero: 0,94, 0,63, 0,47. **Probabilità di arrivare a +0,5 % al giorno dopo un passaggio: trascurabile in
   tutti e tre** (servirebbe un effetto oltre il massimo plausibile). Il valore dei tre test è sapere se esiste un
   netto positivo eseguibile, non raggiungere l'obiettivo.
5. **Passo successivo.** Una sessione **Opus 5.5** con Sonnet per l'impianto dei dati: prima la conferma all'indietro
   di I sugli annunci 2022–2023 mai guardati (§7.1, cancello C-DL) e il trasferimento sulle stampe di Kraken (G-DL1);
   se I passa, avviare la verifica in avanti con `annwatch`. D (§7.2) in una sessione successiva: il calendario si
   costruisce e si valida senza guardare un rendimento. B dopo D, perché ne riusa il codice EDGAR. Prima di tutto,
   alcune verifiche sul tuo conto (§10).

## 1. Che cosa il progetto ha già misurato e chiuso

Dalle fonti, non dai riassunti.

| Direzione | Che cosa c'era | Che cosa l'ha chiusa | Fonte |
|---|---|---|---|
| Modelli del progetto su prezzi (SDE, Fokker–Planck, HJB, TDA, olomorfi, M-SSA, GP) | segnali da soli prezzi passati | undici backtest: rumore o nessun alfa | `CLAUDE.md`, `docs/mssa/MSSA_NOTES.md`, `docs/neural_operator_gp/NOTES.md` |
| C1, market making passivo | mezza forchetta | markout $-3{,}5$/$-5$ bp contro forchetta pari alla commissione | `C1_THEORY.md`, `DIRECTION_2.md` |
| F1, funding estremo | carry fino a $+2{,}8\,\%$ in 24 h | il prezzo scende uno a uno con il carry | `DIRECTION.md` §2.3 |
| Libri sottili Kraken | funding $+0{,}59\,\%$ per giro | selezione avversa $-0{,}50\,\%$, copertura $-0{,}19\,\%$; G3 fallito | `THINBOOK.md` |
| Crolli da liquidazione | $+0{,}90\,\%$ in campione | C1: $-0{,}04\,\%$ $[-0{,}92;+0{,}79]$ | `FORCED_FLOW.md` |
| Perpetual su azioni (KQ1–KQ4, KQ6), fine seduta (KQ3) | scarti, flussi | sotto i costi; i maker di Kraken incassano $0{,}0$ bp | `DIRECTION_3.md` §2.1 |
| Ampiezza oraria (KQ5) | Sharpe 1,6 | a costo zero; negativo da 1 bp | `DIRECTION_3.md` §2.2 |
| Annunci di quotazione (annreact C1) | $+3{,}74\,\%$ per evento a 2–3 s, conferma passata | ogni secondo costa $\approx0{,}5\,\%$, a 30 s zero; l'elenco pubblico arriva con 7,5 s di media e 13,5 s al p90; 2026 negativo; nessuno dei 10 eventi che fanno il 96 % era su una venue dell'utente | `ANNOUNCEMENTS.md` |
| Corto sui perpetual appena quotati | sovrapprezzo alla quotazione | E1 fallito: $+0{,}020\,\%$/giorno, $t=0{,}33$ | `EXPLORE_X2.md` |
| Premi noti a leva | trend, carry, fattori | ×2/anno non raggiungibile: Sharpe netto accessibile $\le1$ contro $1{,}18$ richiesto | `PREMIA_X2.md` |
| Informazione da dati di mercato | — | non costruibile (Prop. 1: nessuna distanza dal concorrente marginale) | `ADVANTAGES.md` §6 |
| **Informazione da testi (il Lettore)** | progetto completo per notizie → rendimenti, azioni USA; codice R1–R3 ed E0 pronti | **mai misurato**: E0 non è stato eseguito, nessun risultato nel repo; ADVANTAGES lo lascia "non determinabile" | `docs/reader/READER_DESIGN.md`, `R2_R3_E0.md`, `ADVANTAGES.md` §6.4 |

**Il Lettore, in dettaglio.** Il disegno (2026-11-06/07) riprende Lopez-Lira e Tang (LETTERATURA LETTO, arXiv
2304.07619 v6): titoli letti da GPT-4, lungo–corto 34 bp/giorno prima dei costi, Sharpe 2,97, **decaduto da 6,54
(2021Q4) a 1,22 (2024-01…05)**, non redditizio a 20 bp per giro. Il napkin del Lettore stesso (§C.5) dà a 5 sedute un
netto **da −4 a +4 bp per seduta** al livello del 2024, contro un MDE dell'holdout di 9,3 bp: "edge = 0 ± ~9 bp" era
l'esito atteso dichiarato. Altri fatti che contano qui:

- l'holdout disegnato (2026-01-02 → 2026-10-30) oggi è utilizzabile solo fino al **2026-07-31**: 145 sedute invece di
  209, MDE corrispondentemente più alto;
- il disegno è lungo–corto: l'utente con 1000 € non può vendere allo scoperto azioni (margine minimo, §2.3);
- Alpaca dà solo titolo e sommario (misura dell'utente, V17 del design);
- per il tier gratuito di Gemini i termini dicono "You may use only Paid Services when making API Clients available
  to users in the European Economic Area" (VERIFICATO): l'uso personale di uno sviluppatore in Italia non è escluso
  in modo esplicito, ma è una lettura NON VERIFICATA.

**Tre lezioni che uso.** (a) Un reddito che chiunque può incassare è il prezzo di un costo (F1, libri sottili, KQ4):
in un'informazione pubblica la domanda è *chi è il lettore marginale e perché non chiude l'effetto*
(ADVANTAGES Prop. 1). (b) L'unico effetto confermato è funzione della latenza (annreact), ma la sua famiglia DL
(ritiri) decade lentamente e regge 30 s: è una questione di **accesso** a uno strumento per vendere, non di velocità.
(c) La dimostrabilità è un vincolo a sé (DISCOVERY_FRONTIER): un disegno con meno di $G_{\min}=3{,}09$ nat
d'informazione non può confermare nulla, anche se l'effetto è vero.

## 2. Che cosa chiede +0,5 % al giorno a un conto da 1000 €

### 2.1 Crescita, Sharpe, benchmark

$g^\dagger=\ln1{,}005=0{,}004988$ nat al giorno: ×3,51 in un anno di 252 sedute, ×6,17 in 365 giorni. Una strategia
con eccesso giornaliero di media $\mu$ e deviazione $\sigma$ per unità di leva cresce, a leva $L$,
$g(L)\approx L\mu-\tfrac12L^2\sigma^2$, massimo $\tfrac12SR_d^2$ in $L^*=\mu/\sigma^2$ (DERIVATO FORMALMENTE, come
`DIRECTION.md` §1). Quindi $SR_d\ge\sqrt{2g^\dagger}=0{,}0999$ **qualunque sia la leva**, e se la leva massima
$L_{\max}<L^*$ serve ancora di più.

**Benchmark.** L'obiettivo è "rispetto al buy-and-hold dello stesso asset nello stesso periodo". Per strategie a
eventi su molti titoli uso, come il Lettore (§A.5), l'eccesso sul buy-and-hold equipesato dello stesso universo; per
una strategia corta su cripto (I) l'eccesso sul buy-and-hold delle monete ritirate sarebbe enorme e ingannevole, quindi
**il criterio è il minimo fra il netto assoluto (cassa a zero) e l'eccesso sul buy-and-hold**: per le strategie lunghe
su azioni è l'eccesso, per I il netto assoluto. È la lettura pessimistica.

### 2.2 Costi d'esecuzione per 1000 € (IBKR Pro, fonti in `sources/costs_access_data.md`)

| Voce | Valore | Stato |
|---|---|---|
| Azioni USA, Tiered (≤ 300 000 azioni/mese) | 0,0035 USD/azione, minimo 0,35 USD per ordine, massimo 1 % del controvalore | VERIFICATO |
| Azioni USA, Fixed | 0,005 USD/azione, minimo 1,00 USD | VERIFICATO |
| Tassa SEC sulle vendite | 0,0000206 × controvalore venduto | VERIFICATO |
| Opzioni USA | 0,25–0,65 USD per contratto secondo il premio, minimo 1,00 USD per ordine | VERIFICATO (soglie di premio da riconfermare a video) |
| Dati in tempo reale | Cboe One + IEX non consolidati gratis; reti A/B/C 1,50 USD/mese ciascuna (non professionali) | VERIFICATO |
| ETF domiciliati negli USA | bloccati per i clienti retail SEE | VERIFICATO |
| Conto a margine: minimo 2000 USD; vendita allo scoperto impossibile sul conto a contanti | — | NON VERIFICATO |
| CFD su azioni: leva massima 5:1 per i retail SEE (intervento ESMA); universo dei CFD IBKR sulle small cap e loro costi | — | NON VERIFICATI |
| Regola PDT | sostituita da FINRA (Notice 26-10, in vigore dal 2026-06-04, a fasi fino al 2027-10-20); applicazione a IBKR Ireland | VERIFICATO per FINRA; NON VERIFICATO per IBIE |
| Imposte | 26 % sulle plusvalenze; la Tobin italiana riguarda solo azioni di emittenti italiani | VERIFICATO; compensazione delle minusvalenze in 4 anni per azioni NON VERIFICATA |

Con tre posizioni da circa 350 USD il minimo di 0,35 USD vale 10 bp per lato; con la metà spread delle small cap
(10–50 bp, stima Abdi–Ranaldo del Lettore, CONGETTURA sulla taglia) **un giro costa 0,4–1,2 %**. Sulle large cap
0,2 %. Un CFD aggiunge il finanziamento (ordine di grandezza: tasso di riferimento + 1,5–3 % annuo, NON VERIFICATO):
0,3–0,5 % su 20 sedute. Le imposte moltiplicano il netto positivo per 0,74: l'obiettivo "netto" qui è prima delle
imposte, come in tutti i documenti del progetto.

### 2.3 Che cosa l'utente non può fare

Vendere azioni allo scoperto (conto a contanti, NON VERIFICATO), comprare ETF USA (VERIFICATO), essere fra i primi
secondi dopo una notizia (ADVANTAGES §4: canali ≤ 3 s non accessibili), comprare dati a pagamento oltre poche decine
di euro al mese (20 €/mese = 0,077 % del capitale al giorno: ADVANTAGES §8). Può: leggere migliaia di documenti al
giorno a costo quasi nullo con un LLM; aspettare minuti, ore o settimane; vendere allo scoperto **perpetual** su Kraken
Futures e Hyperliquid (leva 2:1 probabile per i perpetual regolamentati, ADVANTAGES); comprare opzioni USA (permessi
da verificare sul conto).

## 3. Il modello dei limiti e la scelta del campo

### 3.1 Una formula per ordinare gli scenari

Per una famiglia di eventi su azioni: $\nu$ eventi utilizzabili per seduta, detenzione $h$ sedute, al più $k_{\max}$
posizioni contemporanee (qui 3), quota eseguibile $\kappa$, eccesso lordo per evento $m$ sul buy-and-hold, costo di
giro $c$, deviazione per evento $\sigma_e$. Le posizioni occupate in media sono $k=\min(k_{\max},\kappa\nu h)$, ciascuna
con $1/k_{\max}$ del capitale; con rendimenti giornalieri i.i.d. e posizioni indipendenti,
$$\mu_d=\frac k{k_{\max}}\,\frac{m-c}h,\qquad \sigma_d=\frac{\sqrt k}{k_{\max}}\,\frac{\sigma_e}{\sqrt h},\qquad
SR_d=\frac{(m-c)\sqrt k}{\sigma_e\sqrt h}.$$
Per eventi isolati nel calendario (I), con una quota $p_d=\nu\kappa$ di giorni di calendario che porta una posizione di
un giorno, $g(L)=p_d\big[L(m-c)-\tfrac12L^2\sigma_e^2\big]$.

**Proposizione 3.1 (DERIVATO FORMALMENTE: sviluppo al secondo ordine del logaritmo, ipotesi d'indipendenza dette
sopra).** Con $k=k_{\max}$ posizioni sempre occupate e leva libera fino a $L^*$, l'obiettivo $g^\dagger$ è
raggiungibile se e solo se
$$\frac{m-c}{\sigma_e}\ \ge\ s^*(h):=\sqrt{\frac{2g^\dagger h}{k_{\max}}}\qquad(k_{\max}=3:\ s^*=0{,}058,\ 0{,}082,\ 0{,}129,\ 0{,}258,\ 0{,}458\ \text{per}\ h=1,2,5,20,63).$$
Con $L_{\max}<L^*$ la soglia sale. *Dim.* $g^*=\tfrac12SR_d^2$ e si sostituisce $SR_d$. $\square$

La proposizione dice perché le strategie a eventi su azioni per un conto piccolo faticano: la diversificazione è
limitata a tre scommesse, e un effetto documentale lento (giorni o settimane) deve avere da solo un Sharpe per evento
che le anomalie pubblicate raramente hanno dopo i costi delle small cap.

`bounds.py` calcola per ogni scenario la crescita al limite superiore plausibile $m_{hi}$ (alla leva ottima entro
$L_{\max}$ e a $L=1$), l'effetto per evento $m^*$ che darebbe $g^\dagger$, e il rapporto $m^*/m_{hi}$: sotto 1
l'obiettivo sarebbe compatibile con l'effetto massimo plausibile, sopra 1 no.

### 3.2 Come interpreto il campo

"Informazione" qui vuol dire il **contenuto** di testi, documenti e dati non di prezzo, oppure la **capacità di
elaborarli**. Per ADVANTAGES Prop. 1 l'utente guadagna solo dove è inframarginale; nell'informazione pubblica l'unica
dimensione in cui può esserlo è il **costo di lettura**: un LLM gratuito o quasi legge migliaia di documenti al giorno,
quindi l'utente può battere il lettore marginale **dove il lettore marginale è un essere umano lento o assente**, non
dove è una macchina che legge in millisecondi. Ne seguono sei criteri:

- **K1** meccanismo: chi perde a favore dell'utente e perché non chiude l'effetto;
- **K2** dati: gratuiti o quasi, con storia anteriore al 2026-08-01 e istanti di pubblicazione affidabili;
- **K3** strumento eseguibile dall'utente (azioni a contanti, CFD, opzioni comprate, perpetual Kraken/Hyperliquid);
- **K4** non una gara di secondi;
- **K5** non una variante di una direzione chiusa;
- **K6** una conferma possibile su dati non ancora guardati.

Ho escluso in partenza: le notizie intraday sulle small cap nei primi minuti (gara persa, `DIRECTION_2.md` riga L),
i mercati di previsione (oscurati dall'ADM), le informazioni non pubbliche (abuso di mercato), gli annunci di
quotazione cripto ai primi secondi (annreact: latenza).

## 4. I dieci scenari

Ingressi completi (ipotesi) in `bounds.py`, uscite in `results/bounds.json`. "Crescita" = limite superiore della
crescita composta per giorno all'effetto massimo plausibile $m_{hi}$: prima con $L=1$ (conto a contanti), poi alla
leva ottima entro $L_{\max}$ (CFD 5:1 sulle azioni, perpetual 2:1, opzioni senza leva). "P(passa)" = probabilità a
priori di superare un cancello confermativo unilaterale al 5 % (§6); fra parentesi la probabilità che un passaggio sia
un effetto vero.

| # | Meccanismo (chi perde) | Dati e costo | Costo di giro (1000 €) | Effetto massimo plausibile $m_{hi}$ e crescita %/giorno | $m^*/m_{hi}$ | P(passa) | Misura falsificante |
|---|---|---|---|---|---|---|---|
| A | sottoreazione ai titoli; chi perde è il trader lento che compra dopo | Alpaca News gratis (titolo + sommario, dal 2016); Gemini gratis o a pagamento; prezzi Yahoo/Alpaca | 0,2 % (S&P 1500) | 0,4 % in 5 sedute, solo lato lungo; 0,028 / 0,033 | 2,5 | 0,08 (0,55) | P1 del Lettore $\le0$ sull'holdout fino al 2026-07-31 |
| B | attenzione limitata: gli 8-K delle small cap senza agenzie li legge quasi nessuno; il prezzo li assorbe in giorni | EDGAR gratis (10 richieste/s); Alpaca News per sapere chi è "senza agenzie"; Gemini; prezzi con delistati (Massive 29 USD/mese o Alpaca) | 0,6 % | 1,0 % in 2 sedute; 0,170 / 0,334 | 1,1 | 0,08 (0,47) | eccesso medio netto per evento $\le0$ dall'apertura successiva, 2026-01…07 |
| C | gli insider sanno; il mercato tratta gli acquisti di gruppo come rumore nelle società senza analisti | Form 4 XML su EDGAR, gratis dal 2003; prezzi con delistati | 0,6 % (+ finanziamento se CFD) | 2 % in 20 sedute; 0,058 / 0,102 | 1,9 | 0,15 (0,76) | eccesso medio netto $\le0$ negli acquisti di gruppo 2019–2026-07 |
| D | domanda di lotteria prima di un evento binario a data nota, short costoso sulle biotech piccole; chi perde è chi vende troppo presto | EDGAR (8-K, EX-99.1) gratis, estrazione LLM delle date; openFDA per i controlli; prezzi con delistati | 0,6 % | 5 % in 18 sedute; 0,208 / 0,404 | 1,1 | 0,12 (0,63) | eccesso medio netto $\le0$ da T−20 a T−2, 2021–2026-07 |
| E | il registro degli studi si aggiorna prima del comunicato; chi perde è chi tiene il titolo fino alla notizia | ClinicalTrials.gov API v2 gratis; la storia delle versioni con data via API è NON VERIFICATA | 3 % (put su titoli piccoli) | 5 % sul premio; 0,014 | 3,4 | 0,06 (0,21) | rendimento del titolo dopo un cambio di stato $\ge0$ |
| F | i contratti DoD grandi rispetto alla società sono pubblicati alle 17:00 (NON VERIFICATO) e il mercato li sottoreagisce | annunci DoD (sito non leggibile dal sandbox), USAspending (DoD con 90 giorni di ritardo, VERIFICATO) | 0,8 % | 1 % in 1 seduta; 0,009 / 0,011 | 2,6 | 0,06 (0,17) | rendimento dall'apertura successiva $\le0$ |
| G | i lettori ignorano che il testo del 10-K non è cambiato | EDGAR gratis; similarità testuale, nessun LLM necessario | 0,4 % | 1,5 % in un trimestre; 0,012 / 0,013 | 5,7 | 0,13 (0,71) | eccesso dei non-cambianti $\le0$ dopo il 2020 |
| H | gli acquisti d'attenzione dei piccoli investitori si invertono in 20 sedute | Wikipedia pageviews gratis dal 2015-07 (VERIFICATO); popolarità Robinhood non più pubblicata (NON VERIFICATO) | 2,5 % (CFD corto, prestito) | 4,7 % in 20 sedute, lato corto; 0,058 | 1,9 | 0,05 (0,10) | eccesso del corto $\le0$ sui titoli con picco d'attenzione |
| I | chi tiene una moneta che Binance ritira vende nei minuti successivi; la discesa dura minuti | annunci Binance (pubblici); stampe Kraken/Hyperliquid (pubbliche); `annwatch` esiste | 0,8 % (taker su perpetual sottili, `DIRECTION.md` §2.6) | 6,5 % per evento; 0,097 / 0,183 | 2,3 | 0,33 (0,94) all'indietro; 0,17 (0,80) in avanti | media per giorno d'annuncio $\le0$ a 30 s sugli annunci 2022–2023; poi trasferimento su Kraken |
| J | competenza tecnica (spazio, biotech) su eventi a data nota, contro le volatilità implicite | fonti tecniche pubbliche; opzioni USA via IBKR | 3 % sul premio | 20 % sul premio, 10 eventi l'anno; 0,048 | 6,7 | 0,05 (0,13) | rendimento medio delle opzioni comprate $\le0$ |

## 5. Considerazioni su ciascuno

Ogni scenario: meccanismo, dati, costi, limite (con le ipotesi), probabilità a priori (con il ragionamento di
DISCOVERY_FRONTIER), misura falsificante, rischi di misura. I numeri della letteratura sono in `sources/literature.md`.

### A. Il Lettore com'è disegnato

- **Meccanismo.** Sottoreazione ai titoli delle notizie, più forte nelle small cap e sul lato negativo (Lopez-Lira e
  Tang, LETTO).
- **Perché è debole per questo obiettivo.**
  - Il lettore marginale dei titoli Benzinga è una macchina: il decadimento dello Sharpe da 6,54 a 1,22 in due anni e
    mezzo è la firma dell'adozione degli LLM.
  - Il lato forte è quello corto (26 contro 8 bp/giorno nel paper) e l'utente non può vendere azioni allo scoperto.
  - Con tre posizioni il libro non diversifica: $SR_d=0{,}026$.
- **Limite.** $m_{hi}=0{,}4\,\%$ in 5 sedute sul solo lato lungo è già generoso (il napkin del Lettore dà 2–5 bp per
  seduta per unità di capitale lungo–corto al livello del 2024).
- **Probabilità a priori.** $p=0{,}25$ che un netto positivo esista sul lato lungo. Ma il cancello di cui dispone (P1
  sull'holdout tagliato a 145 sedute, $\sigma\approx48$ bp) ha $G=0{,}28$ nat contro $G_{\min}=3{,}09$: potenza 0,19.
  **È un disegno che non può dimostrare l'effetto che cerca** (DF §6.5).
- **Valore residuo.** E0 costa poche ore e nessun euro: misura se un LLM legge testi finanziari meglio del dizionario
  (IC), cioè la capacità su cui poggiano B e D. Va letto come misura di capacità, non come strada verso l'obiettivo.
- **Rischi di misura.** Universo di oggi applicato al passato (sopravvivenza, dichiarata nel Lettore); `created_at`
  di Benzinga può essere più tardo dell'originale; cutoff del modello (finestra dal 2025-07-01).

### B. 8-K delle small cap senza notizie d'agenzia

- **Meccanismo.** Hong, Lim e Stein (LETTERATURA, SOLO ABSTRACT): la diffusione lenta è più forte dove la copertura
  degli analisti è bassa. Un 8-K depositato fuori orario da una società da 50–2000 milioni senza un titolo Benzinga lo
  legge chi scarica EDGAR. L'utente lo legge con un LLM, a costo zero, entro l'apertura successiva; il lettore
  marginale è un umano o un fondo che non copre quella società.
- **Contro.**
  - Chi legge EDGAR in millisecondi esiste e prende la reazione notturna, che l'utente non incassa.
  - Le small cap senza notizie hanno forchette larghe (0,6 % per giro).
  - Molti 8-K sono di routine (elezioni del consiglio, cambi di revisore).
  - La deriva sui fatti documentali è scomparsa per le large cap dal 2006 (Martineau, PEAD, LETTO).
- **Limite.** $m_{hi}=1\,\%$ in 2 sedute sulle prime tre selezioni del giorno, $\sigma_e=6\,\%$: crescita 0,17 % a
  contanti, 0,33 % con leva 3,3 da CFD (se esistono sulle small cap). $m^*/m_{hi}=1{,}1$: tecnicamente vicino, ma solo
  al massimo plausibile.
- **Probabilità a priori.** $p=0{,}12$: meccanismo documentato, ma nessun numero pubblicato per questa forma esatta,
  e la selezione "senza agenzia" toglie le società più seguite. Potenza della conferma 2026-01…07 (870 eventi,
  $\sigma_e=6\,\%$, deff 1,5) contro un effetto vero dello 0,3 %: 0,33; MDE 0,62 %. P(passa) = 0,08.
- **Misura falsificante.** Eccesso medio netto per evento $\le0$ (o IC dell'LLM non superiore a quello del dizionario
  Loughran–McDonald) sulla finestra di conferma.
- **Rischi di misura.**
  - L'istante di diffusione degli 8-K depositati dopo le 17:30 ET (data del giorno dopo, NON VERIFICATO);
    `acceptanceDateTime` nei JSON di EDGAR non trovato nella documentazione: va controllato sui file.
  - "Senza agenzia" va deciso con le notizie disponibili **prima** dell'ingresso, non dopo.
  - Sopravvivenza: Yahoo non ha i delistati, quindi serve una fonte che li abbia.
  - Cutoff dell'LLM: la conferma inizia almeno 6 mesi dopo il cutoff dichiarato (gennaio 2025).

### C. Acquisti di gruppo degli insider

- **Meccanismo.** Cohen, Malloy e Pomorski (LETTO, abstract NBER): gli acquisti "opportunistici" rendono 82 bp al mese
  pesati per capitalizzazione; Lakonishok e Lee (SOLO ABSTRACT): l'informazione sta negli acquisti e nelle società
  piccole. Chi perde è chi vende all'insider.
- **Contro.** È l'anomalia documentale più nota: decadimento atteso dopo la pubblicazione circa $-58\,\%$
  (McLean–Pontiff, LETTO). Molti servizi gratuiti la mostrano (OpenInsider e simili, NON VERIFICATO): il lettore
  marginale è già una macchina.
- **Limite.** $m_{hi}=2\,\%$ in 20 sedute, $\sigma_e=12\,\%$: 0,06 % a contanti, 0,10 % con leva. Per l'obiettivo
  servirebbe $m^*=3{,}8\,\%$ per evento.
- **Probabilità a priori.** La più alta fra le azioni che un netto positivo esista ($p=0{,}30$), ma lontana
  dall'obiettivo: è un buon candidato per un rendimento "più basso e dimostrabile", non per +0,5 %.
- **Misura falsificante.** Eccesso netto medio $\le0$ sugli acquisti di gruppo (≥ 2 insider in 10 giorni, codice P,
  capitalizzazione 50–2000 milioni) dal 2019 al 2026-07.
- **Rischi di misura.** Data di deposito del Form 4 (non della transazione) come istante d'informazione; Form 4/A;
  sopravvivenza; ondate d'acquisti nei crolli di mercato (deff alto).

### D. Calendario delle decisioni FDA estratto dai documenti

- **Meccanismo.** Prima di un evento binario a data nota (la data PDUFA, che l'FDA non pubblica: la comunicano le
  società negli 8-K e nei comunicati, NON VERIFICATO che l'FDA non la pubblichi) le biotech piccole tendono a salire:
  domanda di lotteria, attenzione crescente, short costoso. Chi esce **prima** della decisione non porta il salto
  binario. L'informazione è la data stessa: i calendari dei catalizzatori si vendono, mentre costruirne uno da EDGAR
  con un LLM costa quasi zero. Chi perde è chi vende presto o chi è corto prima dell'evento.
- **Contro.** La corsa pre-PDUFA è folklore dei trader: nessun articolo letto la misura. L'unico numero trovato è
  secondario (+7,6 % in $[-20,-2]$ su 234 approvazioni di small cap, analisi non pubblicata, NON VERIFICATO). Le
  decisioni anticipate (approvazione o lettera di risposta completa prima di T) portano il salto dentro la finestra.
- **Limite.** $m_{hi}=5\,\%$ in 18 sedute, $\sigma_e=20\,\%$: 0,21 % a contanti, 0,40 % con leva 3,3. $m^*/m_{hi}=1{,}1$.
  È il limite superiore più alto del documento, perché l'effetto ipotizzato per evento è grande rispetto alla sua
  varianza ($s^*(18)=0{,}245$ contro $(5-0{,}6)/20=0{,}22$).
- **Probabilità a priori.** $p=0{,}15$: meccanismo plausibile, assenza di letteratura primaria (in entrambi i sensi:
  nessuno lo ha confutato né confermato, per quanto ho letto). Conferma 2021–2026-07 con circa 550 eventi (CONGETTURA
  sul numero; si conta prima di guardare un rendimento): MDE 2,3 %, potenza 0,48 contro un effetto vero dell'1,5 %.
- **Misura falsificante.** Eccesso medio netto da T−20 a T−2 $\le0$ sulla finestra di conferma.
- **Rischi di misura.**
  - **Look-ahead della data**: una data va nel calendario solo dall'istante di accettazione del primo documento che
    la rivela, e un rinvio è un nuovo evento.
  - Sopravvivenza: le biotech fallite spariscono da Yahoo.
  - Selezione: l'LLM non deve vedere l'esito (gli si chiede solo la data, con verifica su un campione).
  - Eventi raggruppati nello stesso giorno (deff).

### E. Registro ClinicalTrials.gov

- **Meccanismo.** Gli sponsor aggiornano il registro (stato "terminated", "suspended", date di completamento spostate,
  arruolamento ridotto) a volte prima del comunicato. Cho, Singh e Lo (SOLO ABSTRACT): notizie su studi clinici e
  acquisizioni sono le fonti principali di fuga d'informazione.
- **Contro.** Il segnale utile è negativo: senza vendita allo scoperto serve una put su una biotech piccola (forchette
  delle opzioni del 10–30 % del premio, CONGETTURA). La storia delle versioni con data via API è NON VERIFICATA: senza
  di essa la misura storica è impossibile senza look-ahead.
- **Limite.** 0,014 % al giorno.
- **Probabilità a priori.** $p=0{,}05$.
- **Misura falsificante.** Rendimento del titolo dopo un cambio di stato negativo $\ge0$, oppure quota di cambi
  avvenuti prima del comunicato < 10 %.
- **Rischi di misura.** Date "last update posted" contro data effettiva di disponibilità; titoli non quotati; abbinamento
  sponsor → ticker.

### F. Contratti del Dipartimento della Difesa

- **Meccanismo.** Contratti grandi rispetto alla società, pubblicati a mercato chiuso, sottoreagiti.
- **Contro.** Ferris, Houston e Rayfield (2024, LETTO): CAR +1,32 % nei 30 giorni prima e +1,80 % attorno
  all'annuncio, poi "stabilize near zero": l'effetto c'è ma **prima**, non dopo.
- **Limite.** 0,01 % al giorno. **Probabilità a priori** $p=0{,}05$. **Misura falsificante:** CAR dall'apertura
  successiva $\le0$.
- **Rischi di misura.** La pagina ufficiale non è leggibile dal sandbox; USAspending ritarda i dati DoD di 90 giorni
  (VERIFICATO), quindi non serve per il tempo reale.

### G. "Lazy Prices": i 10-K che non cambiano

- **Meccanismo.** Cohen, Malloy e Nguyen (SOLO ABSTRACT): le società che cambiano il testo dei rapporti periodici
  sottorendono; fino a 188 bp al mese per il lungo–corto.
- **Contro.** Orizzonte trimestrale: anche un effetto forte, diviso per 63 sedute e tenuto su tre nomi, è minuscolo
  al giorno ($s^*(63)=0{,}46$).
- **Limite.** 0,012 % al giorno. **Probabilità a priori** $p=0{,}25$ (pubblicato nel 2020: decadimento atteso).
- **Misura falsificante.** Eccesso dei non-cambianti $\le0$ dopo il 2020.
- **Rischi di misura.** Data del deposito; emendamenti; sopravvivenza.

### H. Attenzione retail, lato corto

- **Meccanismo.** Barber, Huang, Odean e Schwarz (LETTO, abstract e bozza): i titoli più comprati dagli utenti
  Robinhood hanno −4,7 % in 20 giorni, solo sotto 1 miliardo di capitalizzazione. Chi perde è il retail che compra
  per attenzione.
- **Contro.**
  - Il dato originale non è più pubblicato (NON VERIFICATO); le pageview di Wikipedia sono una misura più lenta e
    più grossolana.
  - Il lato è corto: serve un CFD corto su titoli piccoli e caldi, spesso non prestabili o costosi.
  - Le code (squeeze) sono quelle di `EXPLORE_X2.md` (−277 % su una quotazione).
- **Limite.** 0,058 % al giorno con $\kappa=0{,}3$. **Probabilità a priori** $p=0{,}05$.
- **Misura falsificante.** Eccesso del corto $\le0$.
- **Rischi di misura.** Selezione dei titoli col senno di poi; prestito non disponibile non simulabile; sopravvivenza.

### I. Ritiri dal listino di Binance, corto sul perpetual

- **Meccanismo.** Quando Binance annuncia il ritiro di una moneta dallo spot, chi la tiene (e i market maker che
  perdono la venue principale) vende nei minuti successivi. La discesa è lenta: mediana −1,8 % a 10 s, −13,8 % a 300 s
  (MISURATO, `ANNOUNCEMENTS.md` §4). Il lettore marginale non è il più veloce ma **chi ha uno strumento per vendere**:
  le monete ritirate di solito non hanno un perpetual sulle venue regolamentate. È "informazione" nel senso del campo:
  un documento pubblico, letto e tradotto in un ordine entro 30–60 s.
- **Che cosa è misurato.**
  - DL 2024-01…2026-07, prezzi spot Binance: $G(3,300)=+9{,}77\,\%$ $[+6{,}98;+12{,}21]$; $G(30,300)=+6{,}56\,\%$
    $[+4{,}05;+8{,}64]$ su 81 eventi in 23 giorni; per anno $+13{,}3$ / $+4{,}2$ / $+10{,}9\,\%$. È una prima occhiata
    su una famiglia mai guardata prima, quindi un risultato post hoc.
  - QC1 di oggi (§8): in 17 giorni d'annuncio su 23 (74 %) almeno una moneta ritirata aveva un perpetual su Kraken
    Futures o Hyperliquid all'istante dell'annuncio; 27 eventi su 94.
- **Contro.**
  - Il prezzo del perpetual Kraken non è il prezzo spot Binance: libro sottile, indice composto da altre venue,
    bande di prezzo. La teoria del progetto dice che l'informazione di prezzo si trasferisce con $\eta^2_B=\rho^2\eta^2_F$
    (DF §7): serve la misura sulle stampe Kraken.
  - Kraken stessa può ritirare il perpetual o ridurre la leva.
  - Il funding di un corto in una moneta che crolla può essere molto negativo (i corti pagano): conta per detenzioni
    di ore.
  - L'elenco pubblico degli annunci arriva con 7,5 s di ritardo medio e 13,5 s al p90 (`annwatch`, DERIVATO dalla
    cache): l'ingresso realistico è a 30–60 s, non a 3 s.
- **Limite.** $m_{hi}=6{,}5\,\%$ (il valore a 30 s, già post hoc), costo 0,8 %, $\sigma_e=8\,\%$ (CONGETTURA dalla
  mediana e dall'86 % di positivi), $\kappa=0{,}74$ (quota dei giorni coperti), leva 2: crescita 0,18 % per giorno di
  calendario (0,10 % a leva 1). Per +0,5 % servirebbe $m^*=15\,\%$ per giorno d'annuncio, oppure 2,7 volte più giorni
  d'annuncio coperti. **Il vincolo è la frequenza**: 23 giorni in 943.
- **Probabilità a priori.**
  - $p=0{,}60$ che l'effetto statistico sia reale anche sugli annunci 2022–2023: c'è un meccanismo, una misura
    2024–2026 con limite inferiore lontano da zero, e tre anni con segno concorde. Contro: è post hoc, quindi va
    ristretto (DF S4), e qui uso un effetto alternativo del 3 %, la metà.
  - $p=0{,}35$ che resti un netto positivo sulla venue dell'utente al ritardo realistico.
  - Potenza della conferma all'indietro: 14 giorni d'annuncio nel 2022–2023 (contati dai soli titoli), deviazione per
    giorno circa 6,7 % (dall'IC 2024–2026) ⇒ 0,51 contro un effetto vero del 3 %, 0,97 contro il 6,5 %.
- **Misura falsificante.** Media per giorno $\le0$ a 30 s sugli annunci 2022–2023; oppure, sulle stampe Kraken degli
  stessi eventi, una cattura netta $\le0$ o inferiore alla metà di quella spot.
- **Rischi di misura.**
  - Post hoc: la regola va fissata **prima** di scaricare un prezzo del 2022–2023, e nessuna variante si sceglie su
    quella finestra.
  - Gli eventi 2024–2026 sono già stati guardati sui prezzi Binance, ma non su Kraken.
  - Omonimi di ticker; rinomine su Kraken (XBT).
  - L'archivio pubblico degli annunci inizia il 2022-02-17 (catalogo 161, già scaricato in `direction_3/data`).

### J. Competenza di dominio su eventi tecnici

- **Meccanismo.** Uno studente di astronomia e matematica può valutare la probabilità di riuscita di un lancio, di una
  missione o di una lettura di dati clinici meglio del mercato delle opzioni.
- **Contro.** Gli eventi sono rari (circa 10 l'anno), le opzioni sui titoli coinvolti sono care attorno agli eventi
  (volatilità implicita alta: il mercato prezza già la binarietà), e la competenza non è verificabile prima: il track
  record si costruisce in anni.
- **Limite.** 0,05 % al giorno con il 10 % del NAV in premi. **Probabilità a priori** $p=0{,}10$, potenza trascurabile
  su 20 eventi.
- **Misura falsificante.** Rendimento medio delle opzioni comprate $\le0$ su un registro di previsioni scritte prima.
- **Rischi di misura.** Selezione degli eventi dopo averne visto l'esito; ricordare male le proprie previsioni (serve
  un registro con hash prima dell'evento).

## 6. Ordinamento motivato

### 6.1 Come ragiono la probabilità a priori (DISCOVERY_FRONTIER)

Per ogni scenario separo due grandezze.

- $p$: probabilità soggettiva che esista un effetto netto positivo sullo strumento dell'utente. La parto dalla
  letteratura e la riduco per tre motivi:
  - il decadimento dopo la pubblicazione ($-26\,\%$ fuori campione, $-58\,\%$ dopo la pubblicazione, McLean–Pontiff,
    LETTO);
  - l'adozione degli LLM (Lopez-Lira e Tang: Sharpe da 6,54 a 1,22);
  - il costo delle small cap.
- La **potenza** del disegno di conferma: dall'informazione $G=\frac n{\mathrm{deff}}\frac{(\mu/\sigma)^2}2$ con un
  effetto alternativo $\mu$ ristretto (per I la metà di quello post hoc), potenza
  $\Phi(\sqrt{2G}-z_{0,95})$ (DF Prop. 6.1, 6.3(d)).

Allora $P(\text{passa})=p\cdot\text{potenza}+(1-p)\alpha$ e $P(\text{vero}\mid\text{passa})=p\cdot\text{potenza}/P(\text{passa})$.
Con tre conferme in parallelo uso $\alpha/3$: per DF Teo. 4.5 la molteplicità non cambia gli odds a priori ma alza la
soglia di $\log3$ nat. Il fatto che la scelta dei tre fra dieci sia fatta su ipotesi e non su dati non consuma dati;
ma le ipotesi ($m_{hi}$, $p$) le ha scritte chi sceglie, ed è un rischio di selezione dichiarato.

| # | crescita al limite, %/g (leva) | $m^*/m_{hi}$ | $G$ (nat) | potenza | P(passa) | P(vero \| passa) | P(passa) con α/3 | prodotto crescita × P(passa) | posto |
|---|---|---|---|---|---|---|---|---|---|
| I | 0,183 | 2,3 | 1,40 | 0,51 | 0,33 | 0,94 | 0,20 | 0,060 | **1** |
| D | 0,404 | 1,1 | 1,29 | 0,48 | 0,12 | 0,63 | 0,06 | 0,046 | **2** |
| B | 0,334 | 1,1 | 0,73 | 0,33 | 0,08 | 0,47 | 0,04 | 0,028 | **3** |
| C | 0,102 | 1,9 | 0,87 | 0,37 | 0,15 | 0,76 | 0,07 | 0,015 | 4 |
| H | 0,058 | 1,9 | 0,07 | 0,10 | 0,05 | 0,10 | 0,02 | 0,003 | 5 |
| A | 0,033 | 2,5 | 0,28 | 0,19 | 0,08 | 0,55 | 0,03 | 0,003 | 6 |
| J | 0,048 | 6,7 | 0,01 | 0,07 | 0,05 | 0,13 | 0,02 | 0,002 | 7 |
| G | 0,013 | 5,7 | 0,84 | 0,37 | 0,13 | 0,71 | 0,06 | 0,002 | 8 |
| E | 0,014 | 3,4 | 0,48 | 0,25 | 0,06 | 0,21 | 0,02 | 0,001 | 9 |
| F | 0,011 | 2,6 | 0,31 | 0,20 | 0,06 | 0,17 | 0,02 | 0,001 | 10 |

(I in avanti, sul perpetual dell'utente: $G=0{,}90$ su 13 giorni coperti in 24 mesi, potenza 0,38, P(passa) 0,17.)

### 6.2 Perché questi tre

- **I primo.** È l'unico con un effetto misurato su dati veri, un meccanismo che non è una gara di secondi, uno
  strumento accessibile per il 74 % dei giorni (QC1) e una conferma possibile su dati mai guardati (14 giorni
  d'annuncio nel 2022–2023). Costa poche ore e zero euro: il codice di annreact fa già quasi tutto. Il suo limite (0,18 %
  al giorno) è vincolato dalla frequenza, non dall'effetto.
- **D secondo.** Ha il limite più alto, $m^*/m_{hi}=1{,}1$, dati gratuiti, ed è informazione nel senso pieno del campo:
  costruire con un LLM un dato (il calendario) che altri pagano. La sua debolezza è la letteratura assente; ma la
  costruzione del calendario (D0) si valida **senza guardare un rendimento**, quindi il primo passo non consuma nulla.
- **B terzo.** Stessa logica di D (documenti primari, lettore marginale umano), limite quasi uguale, ma probabilità più
  bassa e potenza della finestra 2026-01…07 insufficiente per effetti sotto lo 0,6 %. Riusa il codice EDGAR di D e gli
  scorer del Lettore: va dopo D.
- **C escluso dai tre, pur avendo la probabilità più alta fra le azioni.** Lontano dall'obiettivo ($m^*/m_{hi}=1{,}9$) e
  anomalia notissima. È il candidato giusto se la domanda diventa "quale rendimento più basso è dimostrabile".
- **A escluso.** Il disegno non può dimostrare l'effetto che cerca ($G=0{,}28$ nat). E0 resta utile come misura di
  capacità dell'LLM sui testi, a costo quasi nullo.
- **Posti 5–8 indistinguibili**: i prodotti stanno entro un fattore 2 e dipendono da ipotesi grossolane.

### 6.3 Robustezza dell'ordine

- **Senza CFD sulle small cap** ($L=1$): I 0,032, D 0,024, B 0,014, C 0,009. L'ordine dei primi quattro non cambia.
- **$p$ di I dimezzata** (0,30): P(passa) 0,19, prodotto 0,034: resta primo.
- **$p$ di D raddoppiata** (0,30): D passa davanti a I. In ogni caso sono entrambi fra i tre scelti.

## 7. Bozze di pre-registrazione

Regole comuni, da congelare nella sessione successiva **prima** di scaricare un solo prezzo delle finestre di conferma:

- la regola e l'elenco degli eventi (con il loro sha256) vanno committati, spinti e scritti come riga 1 di un registro
  dedicato;
- nessun dato dal 2026-08-01 (`crypto/holdout.py` per le cripto; per le azioni un controllo equivalente su ogni data
  letta); `HoldoutViolation` mai catturata;
- i dati nuovi vanno in cartelle nuove di `quantdesk-data`;
- un cancello fallito chiude lo scenario, senza varianti sulla stessa finestra;
- si riportano sempre $T$, la stima, l'intervallo, l'MDE e la potenza;
- nessun pacchetto esistente si modifica: si importano in sola lettura (`crypto.annreact`, `reader`, `research`,
  `agent.measure_v4`).

### 7.1 I — corto sui ritiri di Binance (regola $R_{\rm DL}$)

**Domanda.** La discesa dopo un annuncio di ritiro dallo spot di Binance, misurata a 30 s, esiste anche negli annunci
2022–2023 e sopravvive sul perpetual di una venue dell'utente, ai prezzi peggiori e ai costi reali?

**Eventi.**
- Fonte: catalogo 161 di Binance, già scaricato in `docs/research/direction_3/data/binance_announcements_delisting.csv`
  (titoli e orari, tagliati al 2026-07-31).
- Famiglia `DELIST_SPOT` di `classify_delisting`, ticker da `tickers_delisting`; $t_0$ = `release_ms`.
- Condizione: una coppia spot `<T>USDT` con scambi nel giorno UTC precedente (come annreact).
- Finestra di conferma: **2022-02-17 → 2023-12-31**, 14 giorni d'annuncio e 42 ticker prima del filtro (contati qui dai
  soli titoli).
- La tabella degli eventi si costruisce dai soli metadati e il suo sha256 entra nella riga 1 del registro.
- Per i registri del repo, i prezzi di questi eventi non sono mai stati calcolati: va ricontrollato con una ricerca
  nei registri prima del congelamento.

**Regola.**
- Barre da 1 secondo (spot `1s` dell'archivio Binance, equivalenti alle barre da `aggTrades`: E0b di annreact).
- Entrata: **vendita al minimo** della prima barra con apertura in $[s_0+30,\,s_0+35)$ s.
- Uscita: **riacquisto al massimo** della prima barra in $[s_0+300,\,s_0+305)$ s.
- $G=\ln(\text{entrata}/\text{uscita})$, lordo. Nessuna barra nella finestra ⇒ evento senza esito, contato.
- Unità d'inferenza: il **giorno d'annuncio** (media equipesata degli eventi del giorno), perché un annuncio ritira più
  monete insieme e non sono indipendenti.
- Secondarie, solo riportate: ingresso a 60 s; uscita a 3600 s; media per moneta.

**Cancello C-DL** (colpo unico, sui prezzi spot Binance). Passa se e solo se valgono tutte e quattro:
1. media delle medie giornaliere $\ge+1{,}0\,\%$;
2. limite inferiore unilaterale al 95 % (bootstrap sui giorni, 2000 estrazioni, seme 20261119) $>+0{,}3\,\%$;
3. media $>0$ nel 2022 e nel 2023 prese separatamente;
4. media $>0$ senza i 2 giorni migliori.

Se fallisce, la direzione è chiusa.

| effetto vero (media per giorno) | 2 % | 3,25 % | 4 % | 6,5 % |
|---|---|---|---|---|
| potenza della condizione 2 (ES $\approx1{,}79\,\%$ = 6,7 %/$\sqrt{14}$) | 0,24 | 0,50 | 0,66 | 0,97 |

Il cancello decide solo se l'effetto è $\gtrsim3\,\%$. Un fallimento con un effetto vero dell'1–2 % è probabile, ma a
1–2 % lordo il netto su Kraken (costo 0,8 %) sarebbe comunque vicino a zero: il cancello è tarato su ciò che serve.

**Cancello G-DL1** (trasferimento, solo dopo C-DL).
- Eventi: le monete con perpetual Kraken all'istante dell'annuncio, cioè i 24 eventi 2024–2026 di QC1
  (`results/qc1_delist_coverage.csv`, colonna `kraken`) più quelli del 2022–2023 trovati con lo stesso metodo prima
  di leggere prezzi.
- Prezzi: le esecuzioni pubbliche di Kraken Futures in $[t_0,\,t_0+400]$ s; senza esecuzioni nella storia (NON
  VERIFICATO per il 2024), le candele da 1 minuto. Vendita al prezzo **più basso** in $[t_0+30,\,t_0+90]$ s, riacquisto
  al **più alto** in $[t_0+300,\,t_0+360]$ s; esecuzioni con maker `Assignment`/`Unwind` escluse (come THINBOOK).
- Costi: commissione taker per lato (0,05 % in `FORCED_FLOW.md`, da riverificare).
- Passa se la media netta per giorno coperto è $>+0{,}5\,\%$, è almeno la metà di $G$ spot sugli stessi eventi e ha il
  limite inferiore al 90 % $>0$. Potenza 0,58 contro un effetto netto vero del 3 % (17 giorni coperti).
- **Dichiarato:** l'esito Binance degli eventi 2024–2026 è già noto, i prezzi Kraken no; è un test "semi-cieco".

**Cancello G-DL2** (in avanti, carta, sulla venue scelta).
- `annwatch` (già nel repo) sul computer dell'utente, più un registratore delle esecuzioni pubbliche Kraken per le
  monete coperte.
- Fill di carta: vendita alla stampa più bassa in $[t_{\rm rilevato}+5,\,t_{\rm rilevato}+65]$ s, riacquisto alla più
  alta in $[t_0+300,\,t_0+360]$ s.
- Decisione con un e-valore (martingala di test, DF §2): prodotto di $(1+\lambda r_d)$ con $\lambda=2$ fissato; si
  rifiuta "media $\le0$" quando supera $1/\alpha=20$; si chiude per inutilità dopo 24 mesi.
- Potenza circa 0,38 su 13 giorni coperti: **lento, ed è dichiarato**.
- Portafoglio: 1000 USDT, nozionale $f\times$NAV diviso fra le monete coperte del giorno (al più 3), leva $\le2$,
  liquidazione simulata al prezzo peggiore del minuto.

### 7.2 D — corsa prima delle decisioni FDA (regola $R_{\rm PDUFA}$)

**Domanda.** Comprare una biotech piccola 20 sedute prima della data PDUFA nota pubblicamente e venderla due sedute
prima rende più del buy-and-hold delle stesse biotech, al netto dei costi?

**Stadio D0 — calendario, nessun rendimento.**
- Ricerca a testo pieno di EDGAR (copre dal 2001, VERIFICATO) per "PDUFA" negli 8-K e negli EX-99.1, dal 2016-01 al
  2026-07.
- Estrazione con un LLM, guidata da espressioni regolari, di: CIK, ticker, farmaco, data PDUFA, istante di
  accettazione del documento che la rivela, rinvii.
- Validazione:
  - su 100 eventi a caso, la data è giusta in $\ge95\,\%$ dei casi (seconda lettura da un altro modello e controllo
    dell'utente su 20);
  - richiamo $\ge70\,\%$ contro le approvazioni di Drugs@FDA (openFDA, VERIFICATO) delle società piccole.
- D0 riporta il numero di eventi per anno **prima** di leggere un prezzo. Con meno di 300 eventi nella finestra di
  conferma ci si ferma (potenza insufficiente).

**Universo all'ingresso.** Azioni ordinarie USA con capitalizzazione fra 50 milioni e 5 miliardi (azioni in
circolazione dall'ultimo 10-Q × chiusura precedente), prezzo $\ge2$ USD, controvalore mediano a 20 sedute
$\ge1$ milione.

**Regola.**
- $T$ = l'ultima data PDUFA nota all'istante di decisione (accettazione del documento $\le$ 09:00 ET del giorno
  d'ingresso).
- Acquisto all'apertura di $T-20$ sedute (calendario `agent.nyse`); vendita alla chiusura di $T-2$.
- Se un esito anticipato (approvazione, lettera di risposta completa, rinvio) è depositato prima dell'uscita, si esce
  all'apertura successiva alla sua accettazione: il salto si conta, è la lettura pessimistica.
- Al più 3 posizioni da 1/3 del NAV; a parità vince la $T$ più vicina, poi il CIK più basso; cassa a zero.
- Costi: metà spread Abdi–Ranaldo (21 coppie, pavimento 2 bp) per lato, commissione $\max(0{,}35;\,0{,}0035\cdot$
  azioni$)$ USD per ordine, tassa SEC.
- Benchmark: buy-and-hold equipesato, ribilanciato ogni mese, delle biotech dell'universo (SIC 2834/2836); criterio
  = il minimo fra l'eccesso e il netto assoluto.

**Finestre e dati.**
- Esplorazione 2016-01 → 2020-12: ogni rendimento guardato è un trial nel registro.
- Conferma **2021-01-01 → 2026-07-31** (uscite entro il 2026-07-31).
- Prezzi da **una sola fonte con i delistati**. Alpaca Basic ha la storia dal 2016 (VERIFICATO), i delistati sono NON
  VERIFICATI; Massive Starter (29 USD/mese) ha solo 5 anni, quindi per il 2021 serve Developer (79 USD/mese,
  VERIFICATO dal JSON della pagina) per un mese.

**Cancello D1** (colpo unico). Passa se e solo se valgono tutte e quattro:
1. eccesso netto medio per evento $\ge+1{,}0\,\%$;
2. limite inferiore unilaterale al 95 % (grappoli per settimana) $>0$;
3. media $>0$ nel 2021–2023 e nel 2024–2026 separatamente;
4. media $>0$ senza i 5 eventi migliori.

Si riporta la simulazione del NAV su 1000 € (crescita, drawdown) accanto a $m^*$. ES $\approx0{,}93\,\%$ ($\sigma_e=20\,\%$,
$n=550$, deff 1,2, CONGETTURE); MDE 2,3 %; potenza 0,48 contro un effetto vero dell'1,5 %, 0,85 contro il 2,5 %.

### 7.3 B — 8-K delle small cap senza agenzie (regola $R_{\rm 8K}$)

**Eventi.**
- 8-K (non 8-K/A) accettati fra le 16:00 ET della seduta $d-1$ e le 08:30 ET di $d$.
- Emittenti con capitalizzazione fra 50 milioni e 2 miliardi; esclusi gli 8-K con soli item 5.07 o 9.01.
- Nessun titolo Benzinga sul ticker in Alpaca News con `created_at` fra l'accettazione meno 12 ore e le 09:00 ET di $d$.

**Punteggio.**
- Un LLM (`gemini-3.1-flash-lite`, cutoff gennaio 2025) legge il testo degli item e l'EX-99.1 (primi 6000 token).
- Risponde YES/NO/UNKNOWN alla domanda "il titolo salirà nelle prossime due sedute?". Il prompt è versionato con
  hash, come `reader_score_v1.md`.
- Baseline sugli stessi eventi: dizionario Loughran–McDonald, controllo casuale, "tutti gli eventi".

**Regola.**
- Acquisto all'apertura di $d$ degli eventi YES: al più 3; con più candidati si sceglie a caso con seme fisso.
- Vendita alla chiusura di $d+1$. Solo lato lungo. Costi e benchmark come D.

**Finestre.** Sviluppo 2025-07-01 → 2025-12-31; conferma **2026-01-02 → 2026-07-31** (145 sedute).

**Cancello B1** (colpo unico).
1. Eccesso netto medio degli eventi YES $\ge+0{,}3\,\%$, con limite inferiore al 95 % $>0$ (grappoli per giorno).
2. Differenza appaiata LLM − dizionario $>0$.

Con circa 870 eventi, $\sigma_e=6\,\%$ e deff 1,5: ES 0,25 %, MDE 0,62 %, potenza 0,33 contro uno 0,3 % vero.
**Sottodimensionato** sotto lo 0,6 %: è dichiarato, e per questo B è terzo.

**Riuso** in sola lettura: `reader/scorers.py`, `reader/timing.py`, `research/ic.py`, `agent.measure_v4`; il codice
EDGAR di D.

## 8. La verifica rapida eseguita: QC1

**Domanda.** Le monete che Binance ritira si possono vendere allo scoperto su una venue dell'utente? È l'ostacolo
dichiarato in `ANNOUNCEMENTS.md` §9 ("un solo evento su 94 ha un perpetual Kraken"), che lì era stato verificato
con le liste di oggi.

**Pre-registrazione.** Riga 1 di `registry.jsonl` (hash `8b85ea70…`), commit `5bd7089` spinto prima di qualunque
richiesta. Regola: una moneta è "quotata a $t_0$" se nelle 48 ore **prima** dell'annuncio Hyperliquid ha almeno un
record di funding (`fundingHistory`) oppure Kraken Futures ha almeno una candela oraria di `PF_<T>USD`. Si leggono
solo gli orari, nessun prezzo; ogni finestra finisce a $t_0\le$ 2026-07-31; controlli di `crypto.holdout` su finestre
e orari.

**Risultato** (riga 2; `results/qc1_delist_coverage.json`).

| | Kraken Futures | Hyperliquid | almeno una |
|---|---|---|---|
| eventi (94) | 24 (25,5 %) | 4 (4,3 %) | **27 (28,7 %)** |
| giorni d'annuncio (23) | 16 (69,6 %) | 3 (13,0 %) | **17 (73,9 %)** |
| per anno, eventi: 2024 / 2025 / 2026 | 29 / 26 / 22 % | 6 / 0 / 6 % | 32 / 26 / 28 % |

Verdetto secondo la regola pre-registrata: "parzialmente eseguibile" ($0{,}15\le\kappa_{\rm eventi}<0{,}40$). Per una
strategia per giorno d'annuncio conta però la quota dei giorni (74 %), che uso nel limite.

**Limiti di QC1.**
- Hyperliquid risponde 500 a una moneta sconosciuta (controllo positivo: BTC 200 con 48 record, XEM 500), e un 500
  transitorio non si distingue: la quota è un limite inferiore.
- Su Kraken i nomi possono differire (XBT): altro limite inferiore.
- Le candele di Kraken comprendono segnaposto a volume zero: "quotata" non vuol dire liquida.
- Omonimi di ticker non controllati.
- Perché QC1 trova 24 eventi su Kraken dove `ANNOUNCEMENTS.md` ne contava uno. Quel conteggio
  (`docs/research/direction_3/count_confirmation_events.py`, colonna `kraken_perp_before`) leggeva la lista degli
  strumenti Kraken **del giorno della sessione** (`openingDate`). Un perpetual ritirato da Kraken dopo l'annuncio di
  Binance non compare in quella lista, mentre la storia delle candele lo conserva (BOND, REN, BLZ…). È verificato sul
  codice, non sulla lista di oggi, che non ho letto perché è un dato posteriore al 2026-08-01.
- Conseguenza pratica: Kraken tende a ritirare anche lui il perpetual. Quanto tempo resta negoziabile dopo l'annuncio
  Binance non è misurato; per un'uscita a 300 s conta poco, per detenzioni di giorni molto.

## 9. Che cosa non è verificato

**Accessi e costi** (`sources/costs_access_data.md`):
- il margine minimo di 2000 USD e l'impossibilità di vendere allo scoperto sul conto a contanti;
- i CFD IBKR sulle small cap (universo, leva 5:1, finanziamento, disponibilità del prestito per i corti);
- l'applicazione della nuova regola FINRA a IBKR Ireland;
- la sessione notturna per i clienti UE;
- l'importo della FINRA TAF;
- la compensazione delle minusvalenze in 4 anni per le azioni;
- la commissione taker attuale di Kraken Futures e la leva concessa sui perpetual per i retail SEE;
- i permessi per le opzioni USA sul conto dell'utente.

**Dati:**
- il campo `acceptanceDateTime` e la diffusione degli 8-K depositati dopo le 17:30 ET;
- i delistati su Alpaca;
- la completezza delle barre dei delistati su Massive;
- la storia delle versioni di ClinicalTrials.gov via API;
- che l'FDA non pubblichi le date PDUFA;
- la soglia e l'orario degli annunci DoD;
- i limiti del tier gratuito di Gemini per Flash-Lite e la lettura dei termini SEE per l'uso personale;
- la granularità e i limiti delle pageview Wikimedia;
- la storia delle esecuzioni pubbliche di Kraken Futures prima del 2025.

**Letteratura** (`sources/literature.md`):
- le cifre di Lakonishok–Lee, Bernard–Thomas e Chordia;
- ogni numero sulla corsa pre-PDUFA;
- i rendimenti dopo i ritiri dal listino cripto (nessun articolo trovato; −26,3 % a 24 ore solo da fonte secondaria);
- gli studi dopo la regola 13D a 5 giorni;
- l'effetto di inclusione negli S&P 400/600 dopo il 2010;
- gli 8-K depositati dopo la chiusura.

**Ipotesi di questo documento:** tutti i $m_{hi}$, $\sigma_e$, $p$, $\nu$, gli effetti alternativi e i deff di
`bounds.py` sono CONGETTURE, tranne $\kappa$ di I (MISURATO, QC1) e gli effetti DL 2024–2026 (MISURATI, annreact,
post hoc).

## 10. Passo successivo, modello consigliato, azioni per te

**Sessione successiva: Opus 5.5, con Sonnet per l'impianto dei dati.** Lo scenario I prima, perché costa meno e decide
di più. Il cancello C-DL è a colpo unico: è il punto in cui serve il modello più forte, mentre Sonnet scarica, verifica
i `.CHECKSUM` e costruisce le barre.

1. Congelare $R_{\rm DL}$ ed elenco eventi 2022–2023 (§7.1), spingere.
2. Eseguire C-DL.
3. Se passa: QC1 sugli eventi 2022–2023, poi G-DL1 sulle stampe Kraken.
4. Se passa anche G-DL1: consegnare all'utente `annwatch` + registratore delle esecuzioni per G-DL2.

Durata stimata 3–4 ore. D (§7.2) in una sessione a parte: lo stadio D0 (calendario) è lavoro meccanico adatto a
Sonnet, il congelamento e D1 a Opus. B dopo D.

**Azioni per te (sul conto, nessuna sessione serve):**
1. IBKR: margine minimo per il conto, permesso di vendita allo scoperto, CFD su azioni USA (universo delle small cap,
   leva, finanziamento), permessi per le opzioni.
2. Kraken Futures: leva concessa a te sui perpetual, commissione taker attuale, se le monete in via di ritiro restano
   negoziabili.
3. Fare girare `annwatch` dal tuo computer (`docs/crypto/annreact/`, ANNOUNCEMENTS §11.2): misura il ritardo reale
   dell'annuncio, che decide l'ingresso a 30 o a 60 s.

**Che cosa non fare.** Nessuna variante sugli eventi DL 2024–2026 (già guardati); nessun aumento della leva per
avvicinare l'obiettivo (Prop. 3.1: la leva non crea Sharpe); nessun abbonamento dati prima che D0 abbia contato gli
eventi.

## Appendice — riprodurre

```bash
cd backend && python ../docs/research/scenarios_information/qc1_delist_coverage.py run      # solo dopo prereg; aggiunge una riga al registro
```

```bash
python docs/research/scenarios_information/bounds.py      # dalla radice del repo; scrive results/bounds.json
```

```bash
cd backend && python -m research.registry verify ../docs/research/scenarios_information/registry.jsonl
```

Per rifare QC1 senza toccare il registro, copia la cartella. Ambiente: Python 3.13, numpy, pandas, scipy, httpx.
