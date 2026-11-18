# Quale vantaggio è costruibile per questo utente, e quanto vale

Data: 2026-11-17. Ramo `research/advantages` (da `main`). Sessione di ragionamento e fonti: nessun ordine, nessuna chiave,
nessun endpoint di conto; nessuna modifica a `backend/agent/`, ai pacchetti `crypto` esistenti, ai protocolli congelati o
a `quantdesk-data`. Nulla dal 2026-08-01 è stato letto. Una sola misura su dati di mercato, esplorativa e pre-registrata
(funding, periodo discovery: §7.1). Materiali: `docs/research/advantages/` — note di fonte per argomento
(`sources/*.md`, ogni fatto con URL, citazione e stato VERIFICATO / NON VERIFICATO), `carry_magnitude.py` e il suo
registro `registry_advantages.jsonl` (catena di hash, 2 righe), `bounds.py` (l'aritmetica di tutti i limiti, senza dati),
`latency_probe.py` (lo script per il tuo computer, §11).

Etichette delle affermazioni, come in `CEILING_THEORY.md`: **DIMOSTRATO**, **DERIVATO FORMALMENTE** (un passaggio non
rigoroso dichiarato), **MISURATO** (numero del progetto, con la fonte), **CONGETTURA**. Etichette delle fonti esterne:
**VERIFICATO** (pagina primaria letta oggi), **NON VERIFICATO** (frammento di ricerca, fonte secondaria o pagina non
raggiungibile). Le letture delle pagine passano da un modello che le riassume: i numeri vanno ricontrollati sulla pagina
prima di usarli per decidere un'operazione.

## 0. Esito in breve

| Vantaggio | Forma concreta per te | Verdetto | Costo per costruirlo | Limite superiore al rendimento netto | Misura che lo falsificherebbe | Tocca il periodo riservato? |
|---|---|---|---|---|---|---|
| **Velocità** — reagire in secondi agli annunci di quotazione | programma che compra 2–3 s dopo un annuncio Binance | **non costruibile** | il canale ≤ 3 s non è accessibile (flusso ufficiale con chiave Binance; fornitori ≥ 500 USD/mese, NON VERIFICATO); 40–80 h di sviluppo | $\le0{,}04\,\%$/giorno (copertura delle venue ≈ 10 %); $0{,}40\,\%$ solo ai prezzi Binance con canale ≤ 3 s e copertura totale, che non hai | un canale **diverso dall'elenco pubblico** (che ha un minimo di 13,5 s al 90° percentile) con p90 $\le5$ s, misurato come fa `annwatch`, **e** copertura $\ge50\,\%$ degli eventi su una tua venue | no (solo orari, nessun prezzo) |
| **Velocità** — corse fra venue, colpire quotazioni vecchie | VPS vicino al motore, ordini IoC | **non costruibile** | 5–100 €/mese, 80+ h | $0$: chi non è il primo non incassa nulla (§4.3) | il tuo ritardo di feed sotto il tempo di reazione di chi vince oggi le corse su Kraken (storia delle stampe, §4.4) | no |
| **Costo** — commissioni più basse del concorrente marginale | Lighter "standard" (0/0, ritardo 300 ms), maker su Hyperliquid (1,5 bp), maker su Kraken (2 bp, NON VERIFICATO per i perpetual cripto) | **non costruibile** | 0 €; nessuna fascia a rimborso raggiungibile | $\le$ (scarto di commissione) × (rotazione da maker): 0 su Kraken e Hyperliquid; su Lighter $\le0{,}4$ bp per unità, servirebbero 250× il capitale al giorno di fill | markout dei tuoi fill passivi con 300 ms di ritardo contro quelli dei maker veloci | sì (fill reali o registrati: dopo un protocollo) |
| **Informazione** — dati pubblici elaborati meglio | modelli del progetto, testo/notizie con LLM, dati on-chain | **non costruibile** per i dati di mercato (misurato: zero ai costi reali); **non determinabile** per testo/notizie | 10–20 h/settimana; LLM gratuito | $\le0{,}36\,\%$/giorno **a costo zero** per la migliore famiglia misurata (KQ5), $0$ da 1 bp; testo: ignoto | E0 del Lettore (IC a 1 e 5 giorni, finestra di sviluppo) | no |
| Bilancio (premio per il rischio di finanziamento: carry coperto) | corto perpetual + lungo spot su BTC/ETH | **costruibile** | 0 €, 3 h/settimana | **$\approx0{,}03\,\%$/giorno lordo** a 2:1 (BTC $0{,}026$, ETH $0{,}032$; misurato, discovery), prima dei costi; quasi zero nel 2022 | il funding medio della finestra di validazione (prova congelata) | no |
| Piccolezza (capacità che i grandi non usano) | libri sottili, quotazioni profonde | **non costruibile** (misurato) | — | $+0{,}03\,\%$ per giro $[-0{,}07;+0{,}15]$; quotazioni profonde $<1$ USD/giorno | — | — |
| Anomalie di regole delle venue | stati degeneri del funding di Kraken, bande di prezzo | **non determinabile** | registratore di libri, 20+ h | $\le0{,}10\,\%$/giorno nel caso migliore, su poche settimane l'anno | libro ordini registrato con protocollo scritto prima | sì |
| Sussidi (punti, airdrop, rimborsi promozionali) | volume su DEX con programmi a punti | **non determinabile** (lotteria) | commissioni e rischio di controparte | ignoto ex ante | nessuna misura onesta ex ante | — |
| Orizzonte lungo (premi di fattore) | trend, momentum su barre giornaliere | costruibile, ma non è un tuo vantaggio | 3 h/settimana | Sharpe 1 ⇒ $\le0{,}14\,\%$/giorno a Kelly pieno, con drawdown enormi | — | — |

**Le cinque risposte.**

1. **Nessuno dei tre vantaggi (velocità, costo, informazione) è costruibile con le tue risorse, in nessuna cella della
   griglia.** Il motivo è lo stesso nei tre casi e si scrive in una riga (§2, Prop. 1): in un mercato con libero accesso
   guadagna solo chi sta *meglio del concorrente marginale* nella dimensione che conta; tu sei, per costruzione delle
   venue che puoi usare, peggiore o uguale in ciascuna: più lento (la venue stessa vende la velocità: Lighter fa pagare
   0,4 bp ai maker e 2,8 bp ai taker a chi vuole cancellare senza attesa e colpire in 140 ms invece di 300), con
   commissioni più alte di chi ha le fasce a volume, e senza un'informazione che altri non abbiano.
2. **L'unico rendimento positivo costruibile è un premio, non un vantaggio**: il carry del funding su BTC/ETH coperto,
   circa $0{,}03\,\%$ al giorno lordo sul capitale con la leva 2:1 che la dichiarazione ESMA rende probabile sui perpetual regolamentati (§3.2, §7.1).
   È trenta volte sotto l'obiettivo, prima dei costi, delle imposte (26 % sui derivati) e dei mesi in cui il funding è
   negativo.
3. **L'1 % al giorno non è raggiungibile in nessuno scenario della griglia.** Il limite più alto fra quelli misurati è
   la reazione agli annunci *ai prezzi di Binance, con un canale da 3 secondi e tutte le monete eseguibili*: $0{,}40\,\%$
   al giorno, e per l'1 % servirebbero $0{,}22$ eventi utili al giorno, 2,4 volte tutti gli annunci FL+SL di Binance.
   Con i tuoi canali e le tue venue lo stesso limite è $\le0{,}04\,\%$.
4. **Dove la risposta cambia nella griglia** (§8): non cambia il verdetto, cambia ciò che è sensato. Con 1000 USDT ogni
   euro di infrastruttura pesa più di ogni limite misurato (20 €/mese = $0{,}077\,\%$ del capitale al giorno; 100 €/mese
   = $0{,}38\,\%$), e il tempo pesa ancora di più se lo valuti come ora di lezione (3 h/settimana a 20 €/h = $1\,\%$ del
   capitale al giorno). Con 10 000 USDT le soglie si dividono per dieci: 20 €/mese diventano compatibili con il carry,
   100 €/mese no. Fuori dalla griglia, un canale d'annunci pagato (≥ 500 USD/mese, NON VERIFICATO) richiederebbe un
   capitale di almeno 40 000 USDT per non mangiarsi il limite (§9).
5. **Passo successivo** (§12): misure tue, non del sandbox — `latency_probe.py` e `annwatch` dal tuo computer e la
   lista di controllo dei conti (§11). Non servono ragionamenti nuovi: **Sonnet** basta per eseguirle e riassumerle.
   **Opus** solo se una di quelle misure contraddice un verdetto (per esempio un canale d'annunci sotto i 3 secondi
   con copertura delle venue sopra il 50 %), perché allora va scritta una pre-registrazione nuova.

## 1. Che cosa è già misurato (dalle fonti, non dai riassunti)

| Direzione | Che cosa c'era di lordo | Costo e latenza assunti | Che cosa lo ha annullato | Fonte |
|---|---|---|---|---|
| C1, market making passivo (SKLUSDT) | mezza forchetta | maker 2 bp, regola di fill per attraversamento | markout $-3{,}5$/$-5$ bp contro una forchetta pari alla commissione | `C1_THEORY.md`, `DIRECTION_2.md` §1.1 |
| F1, funding estremo | carry $+0{,}5$…$+2{,}8\,\%$ in 24 h | taker | il prezzo scende uno a uno con il carry; Kelly del libro $0{,}14\,\%$/giorno a costo zero | `DIRECTION.md` §2.3 |
| Libri sottili Kraken, funding coperto | funding $+0{,}59\,\%$ per giro | maker Kraken 2 bp; copertura su Hyperliquid 0,095 % per lato (taker 4,5 bp + mezza forchetta 5 bp); latenza 5 s | selezione avversa $-0{,}50\,\%$, copertura $-0{,}19\,\%$: netto $+0{,}03\,\%$ $[-0{,}07;+0{,}15]$; G3 $0{,}095\,\%$/giorno | `THINBOOK.md` §0, §5.4 |
| Crolli da liquidazione (A′) | $+0{,}90\,\%$ per cascata, in campione | taker, entrata 5 min dopo | non confermato: $-0{,}04\,\%$ $[-0{,}92;+0{,}79]$ | `FORCED_FLOW.md` §0 |
| Perpetual su azioni (KQ1–KQ4, KQ6) | scarti fra venue $+0{,}085\,\%$; flusso a mercato che paga 21 bp ai maker | 0,20 % per giro di quattro gambe | sotto il costo; i maker di Kraken incassano $+0{,}0$ bp $[-1{,}9;+2{,}3]$ contro il prezzo esterno perché gli IoC si riprendono tutto | `DIRECTION_3.md` §2.1 |
| Ampiezza oraria (KQ5) | 1–2 bp l'ora, rotazione 145 %/h | da 0 a 7,5 bp | Sharpe $1{,}6$ a costo **zero**, $-0{,}7$ a 1 bp | `DIRECTION_3.md` §2.2, `quickcheck_breadth.json` |
| Annunci di quotazione (C1 annreact) | $+3{,}74\,\%$ per evento entrando 2–3 s dopo (prezzi Binance) | 0,10–0,80 % per giro | non eseguibile da te: ogni secondo costa $\approx0{,}5\,\%$, a 30 s zero; elenco pubblico con ritardo minimo medio 7,5 s; 0 dei 10 eventi che fanno il 96 % erano quotati su una tua venue; 2026 negativo | `ANNOUNCEMENTS.md` §4, §6, §11 |

Due lezioni ne seguono, e sono le due metà della Prop. 1 qui sotto. (a) Tre volte su tre un reddito che chiunque può
incassare era **il prezzo di un costo** (immediatezza, assicurazione, selezione avversa): netto zero. (b) L'unico numero
confermato diverso da zero (gli annunci) è **una funzione della latenza**, decrescente, che a 30 secondi vale zero e che
nel 2026 è già negativa a 3 secondi: un vantaggio di velocità misurato in secondi, che si restringe ogni anno.

## 2. Un quadro unico: il vantaggio è la distanza dal concorrente marginale

### 2.1 La contabilità

Sia una *classe di opportunità* (gli annunci, la forchetta di un libro, la base fra due venue). Ogni partecipante ha un
tipo $\theta$ (latenza $\ell$, costo per unità di nozionale $c$, insieme d'informazione $\mathcal F$). Per unità di
nozionale, il valore atteso lordo che il tipo $\theta$ cattura è $m(\theta)$ e il suo costo è $c(\theta)$.

**Ipotesi Z (libero accesso).** I partecipanti entrano finché il partecipante *marginale* $\theta_M$ ha guadagno netto
nullo: $m(\theta_M)=c(\theta_M)$ (con $c$ comprensivo dei costi fissi ripartiti).

**Proposizione 1 (rendita dell'inframarginale; DIMOSTRATO, identità sotto Z).** Per ogni tipo $\theta_U$,
$$\pi_U:=m(\theta_U)-c(\theta_U)=\underbrace{[m(\theta_U)-m(\theta_M)]}_{\text{velocità o informazione}}\;+\;\underbrace{[c(\theta_M)-c(\theta_U)]}_{\text{costo}},$$
e il rendimento giornaliero sul capitale $W$ è
$$R_U\le\pi_U^+\,\frac{Q_U}{W}-\frac{B}{W},\qquad Q_U\le\min\big(L\,W\,n,\ \phi\,V\big),$$
con $Q_U$ il nozionale giornaliero eseguibile (leva $L$, rotazioni al giorno $n$, quota $\phi$ del flusso $V$ che ti
può toccare) e $B$ il costo fisso giornaliero (infrastruttura, dati). *Dim.* Si aggiunge e toglie
$m(\theta_M)-c(\theta_M)=0$. $\square$

È contabilità, ma sposta la domanda da "c'è un edge?" a "**in quale dimensione sei inframarginale, e di quanto?**". Z è
falsificabile, e le misure del progetto la confermano dove sono state fatte: i maker di Kraken incassano zero contro il
prezzo esterno (KQ4), il funding dei libri sottili vale esattamente la selezione avversa (THINBOOK §5.4), il carry
estremo è prezzato (F1). Dove Z sembra violata (annunci 2024–2025: cattura positiva fino a 10 s) la Prop. 1 la legge
come rendita del più veloce rispetto a un marginale che sta intorno ai 30 s — e nel 2026, con C1 negativo già a 3 s,
il marginale si è spostato sotto i 3 s.

### 2.2 Velocità su eventi

Per una famiglia di eventi con cattura media $m(\ell)$ (log-rendimento lordo entrando con latenza $\ell$ e uscendo a
orizzonte fisso, ai prezzi peggiori del secondo), deviazione standard $\sigma$ per evento, costo di giro $c$, frequenza
$\nu$ al giorno, quota $\kappa$ degli eventi eseguibile su una tua venue e leva massima $L$:

**Corollario 2 (DERIVATO FORMALMENTE: sviluppo del logaritmo al secondo ordine; per una legge data il valore esatto è
$\max_f E\log(1+f(r-c))$, CT §4.1).**
$$g(\ell)\ \le\ \nu\,\kappa\,\max_{0\le f\le L}\Big[f\,(m(\ell)-c)-\tfrac12f^2\sigma^2\Big],\qquad
\frac{\partial g}{\partial\ell}=\nu\,\kappa\,f^*\,m'(\ell).$$
Con i numeri misurati di C1 ($m(3\text{ s})=3{,}74\,\%$, $\sigma=11{,}97\,\%$, $\nu=86/943=0{,}091$, $c=0{,}10\,\%$):
$0{,}40\,\%$/giorno a $L=2$ e $\kappa=1$, controllato dalla simulazione G2 di `ANNOUNCEMENTS.md` §5 ($0{,}42\,\%$ a
$f=2$ con costo $0{,}10\,\%$, una posizione per volta). Il valore marginale di un secondo, con $m'\approx-0{,}5\,\%$/s, è $\approx0{,}09\,\%$/giorno per secondo a
$\kappa=1$ — ma con $\kappa\approx0{,}1$ è un centesimo di punto.

### 2.3 Corse

**Proposizione 3 (chi non è il primo non incassa; DIMOSTRATO sotto l'ipotesi "il primo ordine prende tutto").** Se
un'opportunità di valore $V$ va al primo ordine che arriva al motore e almeno un concorrente ha latenza quasi certamente
inferiore alla tua, il tuo guadagno atteso dalla corsa è $V\cdot P(\ell_U<\min_j\ell_j)=0$, meno il costo dei tentativi
falliti (nullo per un IoC respinto, negativo per un maker colpito). *Dim.* Immediata. $\square$ È la lettura di
Budish–Cramton–Shim (2015) sulle corse di latenza (letteratura citata a memoria, non riletta oggi). KQ4 ne mostra la
firma sui dati: gli IoC che colpiscono quotazioni rimaste indietro si prendono $7{,}7$ bp per stampa dai maker di
Kraken. Le corse sono vinte da qualcuno; la domanda è solo se quel qualcuno può essere un computer di casa in Italia.

### 2.4 Costo nella fornitura di liquidità

Il maker marginale fissa la mezza forchetta a $s/2=f_M+a(\ell_M)+i_M$ (commissione, selezione avversa alla sua latenza,
costo d'inventario). Per te $\pi_U=s/2-f_U-a(\ell_U)-i_U$, quindi
$$\pi_U=(f_M-f_U)-\big[a(\ell_U)-a(\ell_M)\big]-(i_U-i_M).$$

**Proposizione 4 (DERIVATO FORMALMENTE).** $a(\ell)$ è non decrescente nella latenza di revisione: una quotazione che
può essere spostata solo dopo $\ell$ è colpita in tutti gli stati in cui lo è una che si sposta prima, più quelli in
cui il valore la supera nell'intervallo. Nel modello gaussiano a ritardo la scala è $\sigma\sqrt\ell$ (CT §4.2, sul
modello di C2 §4.1). Quindi per chi è più lento del marginale $\pi_U\le f_M-f_U$: **un vantaggio di costo vale al più lo scarto
di commissione, e solo se non sei più lento.** Il rendimento è $\le(f_M-f_U)^+\times$ (rotazione da maker al giorno).

### 2.5 Informazione

Dalla teoria del progetto (DIMOSTRATO lì): crescita $\le$ informazione estratta meno turnover per costo
(CT Teo. 2.5), e per chi deve ancora trovarla crescita $\le D$, l'informazione apprendibile, con lo stesso $D$ che
limita gli errori di ogni test (DF Teo. 2.1, Cor. 2.4). Per l'obiettivo serve $n_hI_h\ge\ln1{,}01=0{,}00995$ nat al
giorno (CT Cor. 5.1) e, con un costo di 10 bp, una correlazione di almeno $0{,}10$ fra segnale e rendimento orario
(CT Cor. 5.4, tabella del §5, per un'attività al 4 % di volatilità giornaliera): un $R^2$ dell'1 % sull'ora, che nessuna famiglia provata nel progetto ha mostrato.

### 2.6 Costi fissi e tempo

**Proposizione 5 (soglia; identità).** Un costo fisso di $B$ €/mese su un capitale $W$ toglie $B/(30{,}4\,W)$ al
giorno, indipendentemente dalla strategia. Con 1 USDT $\approx0{,}86$ € (ipotesi, NON VERIFICATO), da `bounds.py`:

| capitale | 20 €/mese | 100 €/mese | 431 €/mese (≈ 500 USD) | 3 h/sett. a 20 €/h | 10 h/sett. | 20 h/sett. |
|---|---|---|---|---|---|---|
| 1000 USDT | $0{,}077\,\%$/giorno | $0{,}38\,\%$ | $1{,}65\,\%$ | $1{,}0\,\%$ | $3{,}3\,\%$ | $6{,}6\,\%$ |
| 10 000 USDT | $0{,}008\,\%$ | $0{,}038\,\%$ | $0{,}16\,\%$ | $0{,}10\,\%$ | $0{,}33\,\%$ | $0{,}66\,\%$ |

Il valore orario (20 €/h, una tariffa di ripetizione plausibile, NON VERIFICATO) è un tuo parametro, non un mio
giudizio: se il tempo lo spendi volentieri come studio, la colonna non conta. Ma l'obiettivo stesso, su 1000 USDT, vale
circa 10 USD al giorno.

### 2.7 L'aritmetica dell'1 %

Da `DIRECTION.md` §1 e `bounds.py`: $\ln1{,}01$ al giorno richiede uno Sharpe annuo di $2{,}7$ a Kelly pieno (il
capitale oscilla del 14 % al giorno), $5{,}1$ con un'oscillazione del 4 %, $9{,}7$ con il 2 %. Un premio di fattore
con Sharpe 1 dà al più $0{,}14\,\%$/giorno a Kelly pieno; il migliore Sharpe misurato nel progetto su un libro
eseguibile (KQ5, un'ora di ritardo) è $1{,}6$ **a costo zero**: $\le0{,}36\,\%$/giorno.

## 3. Le tue risorse, verificate

Fonti complete in `docs/research/advantages/sources/` (`kraken.md`, `venues.md`, `regulation_tax.md`,
`infra_data_ibkr.md`). Qui solo ciò che entra nei verdetti.

### 3.1 Venue

| Venue | Commissioni alla fascia base (maker / taker) | Rimborsi ai maker | Leva per te | API | Stato |
|---|---|---|---|---|---|
| Kraken spot (Pro) | **0,40 % / 0,80 %** fino a 2 500 USD di volume a 30 giorni; 0,20 / 0,35 % da 25 000 USD | nessuno sullo spot cripto (solo xStocks, fasce alte) | — | sì | VERIFICATO (vista non italiana). Correzione: `DIRECTION_3.md` assumeva 0,40 % per lato anche da taker |
| Kraken derivati SEE (Payward Europe Digital Solutions (CY) Ltd, CySEC 342/17) | 0,02 % / 0,05 % | negativi solo da 250 milioni USD a 30 giorni (tabella promozionale xStocks/indici); programma LP con rimborsi fino a 2 bp, accesso con modulo o referente commerciale, idoneità dei clienti al dettaglio NON VERIFICATA | tabella Kraken: 10× sulle taglie piccole; **ESMA: 2:1 per i CFD su cripto** (sotto) | piattaforma con REST/WS/FIX; che i conti SEE la possano usare: NON VERIFICATO | entità e requisiti VERIFICATI; commissioni cripto base NON VERIFICATE: tabella SEE dei perpetual cripto non ottenuta, versioni contrastanti nei frammenti; la tabella verificata (xStocks, indici, materie prime) parte da 0,020 / 0,050 % |
| Hyperliquid | perpetual 0,015 % / 0,045 %; spot 0,04 % / 0,07 % | da −0,1 bp solo con $\ge0{,}5\,\%$ di tutto il volume maker | fino al massimo del mercato; nessuna regola ESMA (non autorizzata) | sì, pubblica; 1200 di peso al minuto per IP, 1 richiesta per USDC scambiato | commissioni e limiti VERIFICATI; termini d'uso non leggibili (pagina JS): NON VERIFICATO che l'Italia non sia esclusa |
| Lighter | conto standard **0 / 0** con ritardo imposto: taker 300 ms, cancellazione 300 ms; premium 0,004 % / 0,028 % con taker a 140 ms | — | — | sì | commissioni e ritardi VERIFICATI; termini e giurisdizioni NON TROVATI |
| OKX SEE (X-Perps, OKX Europe Markets Ltd, MFSA) | 0,02 % / 0,05 % | nessuno visto | fino a 10× (pubblicità) | sì | VERIFICATO l'ente; disponibilità per l'Italia NON VERIFICATA |
| Binance | — | — | — | **nessuna API per te** (tuo fatto); il flusso ufficiale degli annunci richiede chiave + firma HMAC | requisito della chiave VERIFICATO; stop dei servizi SEE dal 2026-07-01 solo da fonte secondaria |
| IBKR (Irlanda) | futures CME Micro Bitcoin 0,85 USD a contratto + borsa; cripto spot 0,12–0,18 % | — | margine di borsa (futures, non CFD) | sì (TWS) | tutto NON VERIFICATO (pagine IBKR 403 dal sandbox) |

### 3.2 Norme e imposte (rilevanti per il netto)

| Fatto | Valore | Stato |
|---|---|---|
| ESMA, dichiarazione del 24 febbraio 2026 (ESMA35-243228190-8024) | i perpetual "are likely to fall within the scope" delle misure sui CFD: leva massima, avviso di rischio, chiusura al 50 % del margine, protezione dal saldo negativo; il nome "perpetual", la sede di negoziazione e il funding sono irrilevanti | VERIFICATO |
| Leva massima per i CFD su cripto, clienti al dettaglio | 2:1 (margine iniziale 50 % del nozionale; decisione temporanea ESMA 2019/155, allegato I, **scaduta** e sostituita da misure nazionali permanenti che la rispecchiano, secondo la nota della dichiarazione ESMA) | VERIFICATO (decisione ESMA e nota); delibera CONSOB 20976/2019 non letta (captcha) |
| Conflitto aperto | la tabella di margine di Kraken SEE offre ancora 10× sulle taglie piccole; se Kraken si adegua all'ESMA, la tua leva sui perpetual cripto diventa 2:1 | rischio regolamentare, non risolto |
| Imposta sulle plusvalenze da cripto-attività (spot) | **33 %** dal 2026 ("aliquota ordinaria", L. 199/2025 art. 1 c. 28); 26 % per i token di moneta elettronica in euro; franchigia di 2 000 € abolita; costi non deducibili | 33 % come aliquota ordinaria VERIFICATO; la data d'inizio solo da stampa |
| Derivati su cripto (CFD, futures) | redditi diversi art. 67 c. 1 lett. c-quater, **26 %**, quadro RT (Circolare 30/E del 2023) | VERIFICATO; i perpetual su DeFi (Hyperliquid) e il funding non sono trattati: NON VERIFICATO |
| Perdite | le minusvalenze da cripto spot si riportano per 4 anni contro plusvalenze cripto (VERIFICATO); che **non** compensino altri redditi diversi, e che le perdite sui derivati (c-quater, art. 68 c. 5) non compensino le plusvalenze cripto spot, è una lettura | NON VERIFICATO (la seconda parte) |
| Bollo / imposta sul valore delle cripto | 2 per mille l'anno; quadro RW sempre | VERIFICATO |
| MiCA in Italia | regime transitorio finito al più tardi il 30 giugno 2026 (CONSOB, comunicazione 16/25) | VERIFICATO |
| Hyperliquid oscurata in Italia? | nessuna traccia nelle pagine CONSOB lette né nell'elenco ADM; controllo parziale | NON VERIFICATO in modo esaustivo |
| Trading algoritmico in conto proprio | esente da MiFID II salvo tecniche HFT (co-locazione, prossimità, accesso elettronico diretto ad alta velocità) o membership della sede (art. 2(1)(d)) | testo VERIFICATO; la lettura per un privato con API è un'inferenza |
| Reagire a un annuncio pubblico più in fretta degli altri | non è abuso di informazioni privilegiate: MiCA art. 87 richiede informazione "not made public" | testo VERIFICATO; lettura = inferenza |
| Polymarket, Kalshi | nell'elenco ADM dei siti inibiti (valido dal 25 novembre 2026) | VERIFICATO |
| Tasso privo di rischio | T-bill USA a 13 settimane 4,26 % (16 nov. 2026) = $0{,}012\,\%$/giorno; €STR ≈ 2,44 % | VERIFICATO / NON VERIFICATO |

Conseguenza per tutti i limiti che seguono: un rendimento di cripto spot perde un terzo all'imposta, uno di perpetual su
una venue regolamentata un quarto; e per prudenza la leva su quei perpetual va letta a 2:1, non a 10:1 (rischio
regolamentare aperto: la tabella di Kraken dice ancora 10×).

### 3.3 Infrastruttura e dati

| Fatto | Valore | Stato |
|---|---|---|
| VPS più economico | Hetzner da 5,49 €/mese (Germania, Finlandia, Singapore, USA; **niente Tokyo**) | VERIFICATO (solo prezzo d'ingresso) |
| VPS a Tokyo | AWS Lightsail 2 vCPU / 4 GB ≈ 20–24 USD/mese | NON VERIFICATO |
| Dove stanno i motori | Hyperliquid: 24 validatori in AWS Tokyo (monitor Glassnode); Binance: AWS Tokyo secondo più fonti; Kraken: non trovato | NON VERIFICATO |
| Latenza fra regioni cloud | Milano–Francoforte 12,4 ms; Milano–Tokyo 217,5 ms (AWS, aggregatore) | fonte secondaria; la linea di casa aggiunge il proprio ritardo |
| Latenza dichiarata da Hyperliquid | mediana 0,2 s, 99° percentile 0,9 s "from a geographically co-located client" | VERIFICATO |
| Dati storici a pagamento | Tardis.dev, solo perpetual: 350 USD/mese (piano accademico, solo fatturazione trimestrale o annuale) o 700 (piano "Solo") | VERIFICATO |
| Flusso di notizie veloce | Tree of Alpha 500 USD/mese (livello base) | NON VERIFICATO (pagina ufficiale non trovata) |

## 4. Velocità

### 4.1 Forme concrete

- **V1. Reazione agli annunci in pochi secondi.** È l'unica forma con un valore misurato (`ANNOUNCEMENTS.md`). Richiede
  tre pezzi: (a) sapere dell'annuncio entro 2–3 s; (b) una venue dove la moneta è già quotata a $t_0$ e che puoi usare
  con un'API; (c) un programma armato in anticipo.
- **V2. Corse fra venue.** Vedere il prezzo muoversi su Binance o Hyperliquid e colpire su Kraken le quotazioni rimaste
  indietro (ordini IoC), o quotare e ritirare prima di essere colpiti.
- **V3. Reagire in un secondo ai flussi pubblici** (liquidazioni, grandi stampe). La versione lenta (5 minuti) è A′,
  non confermata; quella veloce è una corsa (V2).

### 4.2 Che cosa costa

| Pezzo | Opzioni accessibili | Latenza | Costo |
|---|---|---|---|
| Canale degli annunci | elenco pubblico Binance (`annwatch`) | **minimo derivato: media 7,5 s, 90° percentile 13,5 s** (cache CloudFront da ~120 s su 8 chiavi; `ANNOUNCEMENTS.md` §11.2) | 0 € |
| | flusso ufficiale WebSocket degli annunci | non misurata | richiede chiave e firma Binance: **non accessibile** |
| | Telegram ufficiale, X | non misurata | 0 € (Telegram) |
| | aggregatori di notizie | dichiarata sotto il secondo, non misurata | ≥ 500 USD/mese (NON VERIFICATO): fuori griglia |
| Venue d'esecuzione | Kraken perpetual, Hyperliquid, OKX SEE, Kraken spot | — | 0,05 % (Kraken perp, NON VERIFICATO) … 0,80 % (Kraken spot taker) per lato |
| Rete | casa (Italia) | ~12 ms verso Francoforte, ~220 ms verso Tokyo (fra regioni cloud) | 0 € |
| | VPS a Singapore (Hetzner) o Tokyo (AWS) | pochi ms dal motore se nella stessa regione | 5–25 €/mese |
| Sviluppo | programma armato, test, monitoraggio | — | 40–80 h con Claude Code (stima mia), poi 1–3 h/settimana |

### 4.3 Limite superiore

V1, dal Cor. 2 con i numeri di C1 (`bounds.py`):

| latenza d'entrata e prezzo | $\kappa=1$ (tutte le monete eseguibili) | $\kappa=0{,}1$ (copertura misurata) |
|---|---|---|
| 3 s, peggiore del secondo (C1) | $0{,}40\,\%$/giorno (leva 2) | $0{,}04\,\%$ |
| 10 s, peggiore del secondo | $0{,}21\,\%$ | $0{,}02\,\%$ |
| 5 s di incertezza, peggiore stampa (regola G1) | $0{,}04\,\%$ | $0{,}004\,\%$ |
| 30 s | $0{,}01\,\%$ | $0{,}001\,\%$ |

Tre fattori, ognuno da solo sufficiente a chiudere. (i) **Il canale**: dall'elenco pubblico non si scende sotto 7,5 s
in media e 13,5 s al 90° percentile, cioè fra la riga dei 10 s e quella dei 30 s, e con la regola severa (incertezza
di qualche secondo sull'istante) già la riga dei 5 s è vicina a zero. (ii) **La copertura**: dei 10 eventi che fanno il 96 % di C1, nessuno era
quotato a $t_0$ su Kraken perpetual, Hyperliquid o OKX SEE; degli 85, 8 avevano un perpetual Kraken, con media
$-0{,}79\,\%$; quindi $\kappa\approx0{,}1$ è ottimistico. (iii) **La deriva**: il 2026 è negativo ($-1{,}06\,\%$ con
C1, $-2{,}93\,\%$ $[-5{,}98;-0{,}09]$ con G1); con la Prop. 1, il concorrente marginale è già sotto i 3 s.

V2: $0$ per la Prop. 3, salvo essere il più veloce. Tre fatti dicono che non lo saresti: la venue che vende la velocità
(Lighter) la prezza a 140–300 ms, cioè molto più dei millisecondi che separano chi corre; Hyperliquid dichiara 0,2 s
di latenza mediana per un cliente già co-locato; fra le regioni cloud di Milano e Tokyo ci sono 218 ms, e la tua linea
ne aggiunge.

### 4.4 Che cosa lo falsificherebbe

1. **Per V1**, due misure, entrambe senza prezzi: il ritardo con cui *tu* vedi un annuncio (`annwatch` dal tuo computer,
   4–8 settimane: sull'elenco pubblico serve a confermare il minimo derivato di 13,5 s al 90° percentile, quindi non può
   cambiare il verdetto; può cambiarlo solo un **altro** canale con 90° percentile $\le5$ s, misurato allo stesso modo); e la copertura delle venue sugli
   annunci recenti (solo metadati degli strumenti). Se entrambe passassero, la terza misura è l'esecuzione sulla tua
   venue, che si fa solo in avanti, cioè nel periodo riservato, e quindi dopo un protocollo scritto prima.
2. **Per V2**, una misura storica che non tocca il periodo riservato: sulle stampe pubbliche di Kraken (`thinbook_v1`,
   `ffkraken_v2`) e sulle `aggTrades` di Binance prima del 2026-08-01, la distribuzione del ritardo fra un movimento su
   Binance e l'IoC che colpisce su Kraken. Se quel ritardo fosse di secondi e il tuo ritardo di feed (da
   `latency_probe.py`) di decine di millisecondi, la Prop. 3 non chiuderebbe più V2. Mi aspetto il contrario.

### 4.5 Verdetto

**Non costruibile.** V1 è chiusa dal canale (non hai un accesso ≤ 3 s) e dalla copertura (le monete che contano non
erano sulle tue venue), indipendentemente da ore e budget della griglia; V2 e V3 sono corse che un privato non vince.
Il limite che ne segue è $\le0{,}04\,\%$ al giorno nel caso più generoso.

## 5. Costo

### 5.1 Forme concrete

- **C1. Una venue o una fascia con commissioni più basse dei concorrenti.** Lighter standard (0 / 0); maker su Hyperliquid
  (1,5 bp) o Kraken (2 bp, NON VERIFICATO sui perpetual cripto); Kraken+ (0 % fino a 10 000 USD al mese, ma solo nell'app e nel web, **non** su Kraken Pro né
  via API: VERIFICATO).
- **C2. Eseguire passivamente un segnale direzionale** invece di attraversare la forchetta (CT Prop. 4.10).
- **C3. Costi indiretti**: imposte (26 % sui derivati contro 33 % sulle cripto spot), finanziamento, bollo.

### 5.2 Che cosa costa

Zero euro: le commissioni le fissa la venue. Ma le fasce non sono raggiungibili: nella tabella verificata dei derivati
Kraken (perpetual su xStocks, indici e materie prime, promozione dal 12 novembre 2026 al 10 febbraio 2027; quella dei
perpetual cripto non è stata ottenuta) la prima riduzione parte da 5 milioni USD a 30 giorni (0,0175 / 0,045 %), i rimborsi di Hyperliquid chiedono lo 0,5 % di tutto il
volume maker della venue, quelli di Kraken un accordo istituzionale.

### 5.3 Limite superiore

Dalla Prop. 4: $\pi_U\le f_M-f_U$. Su Kraken e Hyperliquid paghi quanto o più dei maker che hanno le fasce a volume:
$f_M-f_U\le0$, nessuna rendita. Su Lighter il conto standard paga 0 contro 0,4 bp del maker premium, ma non può
cancellare per 300 ms: in quell'intervallo BTC (3 % al giorno) si muove di $\sigma\sqrt\ell\approx0{,}56$ bp, la stessa
scala dello sconto. La venue ha messo un prezzo alla velocità, e il prezzo è quello giusto per costruzione: per
guadagnare l'1 % al giorno con uno scarto di 0,4 bp servirebbero fill passivi per **250 volte il capitale ogni giorno**
senza selezione avversa in più dei maker veloci (con 2 bp di scarto, 50 volte).

C2 non crea rendita: il costo passivo effettivo è $f_M-\delta+a(x,\delta)$, misurato positivo su SKLUSDT (C1) e pari al
funding sui libri sottili (THINBOOK). KQ5 dice quanto varrebbe un costo nullo per la migliore famiglia di segnali
misurata: Sharpe 1,6, $\le0{,}36\,\%$/giorno a Kelly pieno ($0{,}32\,\%$ a 2:1), con un costo di pareggio di circa
**0,7 bp per unità di rotazione comprensivo di mezza forchetta**, che nessuna esecuzione da taker raggiunge. L'unica
cella del progetto sopra l'1 % al giorno è KQ5 *senza ritardo e a costo zero* ($1{,}63\,\%$): chiede insieme velocità
nulla e costo nullo, ed è contaminata (la stessa stampa entra nel segnale e nel prezzo d'ingresso). È la forma più
chiara della complementarità fra i due vantaggi: alle scale brevi servono entrambi, e chi li ha entrambi è un market
maker professionale.

### 5.4 Che cosa lo falsificherebbe

Il markout dei tuoi fill passivi su Lighter (300 ms) o Hyperliquid contro quello dei maker veloci, a parità di
quotazione. Richiede fill reali o un registratore del libro: tutto nel periodo riservato, quindi solo con un protocollo
scritto prima. Senza conto non si misura.

### 5.5 Verdetto

**Non costruibile.** Il costo più basso che puoi ottenere è la commissione zero con un ritardo imposto, e il ritardo
costa quanto lo sconto. Le imposte vanno nella direzione opposta (sono un costo che i concorrenti non residenti non
hanno). Limite: $\le0$ su Kraken e Hyperliquid, $\le0{,}4$ bp per unità di fill su Lighter.

## 6. Informazione

### 6.1 Forme concrete

- **I1. Modelli sui dati pubblici di mercato.** Undici backtest dei modelli del progetto (rumore o non-alfa), cinque
  direzioni e sette delle otto verifiche rapide: zero (l'ottava, KQ8, è la reazione agli annunci: velocità, §4). La migliore famiglia misurata è KQ5 (sopra).
- **I2. Testo e notizie letti da un LLM.** Il Lettore (slice R2/R3 ed E0) misura l'IC delle notizie sulle azioni USA;
  la finestra di sviluppo è pronta, il risultato non è nel repository.
- **I3. Trasparenza on-chain** (posizioni e prezzi di liquidazione su Hyperliquid). È pubblica per tutti: è elaborazione,
  non informazione privata. La versione misurata (A′, open interest come indicatore di flusso forzato) non è confermata.
- **I4. Competenze di dominio** (matematica, astronomia). Il mercato dove conterebbero (eventi scientifici sui mercati di
  previsione) è inaccessibile: Polymarket e Kalshi sono nell'elenco ADM (VERIFICATO).
- **I5. Informazione non pubblica**: esclusa, è abuso di mercato (MiCA art. 89).

### 6.2 Che cosa costa

Zero euro (dati pubblici, Gemini gratuito nella quota del Lettore), 10–20 h/settimana. Il costo vero è statistico: con
$K$ prove la crescita apprendibile è una call sull'evidenza con strike $\log K$ (DF Teo. 3.1); sul periodo discovery,
fra 100 candidati, lo Sharpe minimo dimostrabile è $1{,}85$ (DF §6.1).

### 6.3 Limite superiore

$\le0{,}36\,\%$/giorno a costo zero (KQ5), $0$ con 1 bp; per il testo nessun numero. La teoria chiede, per l'obiettivo,
$R^2\approx1\,\%$ sull'ora con 10 bp di costo (CT §5).

### 6.4 Che cosa lo falsificherebbe

E0 del Lettore (`docs/reader/R2_R3_E0.md`): IC di Spearman a 1 e 5 giorni sulla finestra di sviluppo, senza toccare il
periodo riservato. Un IC tale da dare, a 26 % d'imposta e ai costi delle azioni USA su IBKR, un netto positivo
riaprirebbe I2 come candidato da confermare.

### 6.5 Verdetto

**Non costruibile** per I1, I3, I4, I5; **non determinabile** per I2 (si decide con E0).

## 7. Altre categorie, distinte dalle tre

### 7.1 Bilancio: il premio per finanziare la leva altrui (carry)

Non è un vantaggio (chiunque può incassarlo) ma un **premio per un rischio**: chi è corto sul perpetual e lungo sullo
spot presta bilancio a chi vuole leva lunga. È l'unica categoria con un rendimento positivo costruibile da te, e l'ho
misurata.

*Misura (esplorativa, pre-registrata).* `docs/research/advantages/carry_magnitude.py`; riga 1 del registro
`registry_advantages.jsonl` (commit `37f67da`, spinto prima di leggere un solo funding: l'ordine è attestato dalla sessione, nel repository resta
solo l'ordine delle righe), riga 2 il risultato.
`explore_v1`, periodo discovery (2020-01-01 ≤ t < 2025-01-01), solo tassi di funding, nessun prezzo. Funding ricevuto
da un corto, somma giornaliera:

| | media %/giorno | annuo semplice | giorni positivi | peggiori 30 giorni | per anno 2020 / 21 / 22 / 23 / 24 | sul capitale a 2:1 | a 10:1 |
|---|---|---|---|---|---|---|---|
| BTCUSDT | $0{,}039$ | 14,4 % | 89 % | $-1{,}31\,\%$ | 0,047 / 0,084 / 0,011 / 0,022 / 0,033 | $0{,}026$ | $0{,}036$ |
| ETHUSDT | $0{,}048$ | 17,4 % | 91 % | $-1{,}78\,\%$ | 0,075 / 0,103 / 0,002 / 0,023 / 0,036 | $0{,}032$ | $0{,}043$ |
| media equipesata (257 simboli con ≥ 365 giorni) | $0{,}038$ | 13,7 % | — | — | 0,051 / 0,106 / −0,013 / 0,011 / 0,034 | $0{,}025$ | $0{,}034$ |

Mediana delle medie per simbolo $0{,}030\,\%$/giorno (quartili $0{,}019$–$0{,}043$). Il capitale per unità di nozionale
coperto è $1+1/L$ (spot pagato per intero, margine $1/L$ sul perpetual), da cui il fattore $L/(L+1)$.

*Lettura.* Il limite superiore lordo è **circa $0{,}03\,\%$ al giorno sul capitale a 2:1**, cioè 0,3 USD al giorno su
1000 USDT e 3 USD su 10 000; tolto il rendimento della liquidità in dollari ($0{,}012\,\%$/giorno) ne resta poco più
della metà, e nel 2022 era quasi zero. I costi (quattro gambe, ribilanciamenti quando il corto va in perdita su un
rialzo e il margine si consuma) vanno sottratti, e l'imposta al 26 % sul derivato pure; le plusvalenze della gamba
spot sono al 33 % e, per come leggo l'art. 68 TUIR (lettura NON VERIFICATA, §3.2), non si compensano con le perdite
del perpetual: in un rialzo paghi il 33 % sullo spot senza poter dedurre la perdita del corto. Scegliere i simboli o i momenti a
funding alto è F1, già chiuso: lì il carry è prezzato dal prezzo.

**Verdetto: costruibile**, a costo quasi nullo (3 h/settimana, 0 €), con un limite trenta volte sotto l'obiettivo.
Rispetto al buy-and-hold la posizione ha esposizione nulla per costruzione: batte il buy-and-hold quando il mercato
scende, perde quando sale.

### 7.2 Piccolezza: la capacità che i grandi non usano

L'idea (`DIRECTION.md` §1): redditi da $10^3$–$10^5$ USD al giorno sono troppo piccoli per un operatore grande. La
Prop. 1 dice che la piccolezza è un vantaggio solo se non ci sono altri piccoli: THINBOOK li ha trovati (il funding vale
esattamente la selezione avversa), KQ6 ha misurato le quotazioni profonde ($<1$ USD/giorno). **Non costruibile
(misurato).**

### 7.3 Anomalie di regole

Gli stati "degeneri" del funding di Kraken (tasso al tetto con segno opposto al premio del mark, 0,3 % delle ore-simbolo)
e le bande di prezzo ai lanci (+15 %) sono regole, non informazione. THINBOOK §8: nel caso migliore $0{,}10\,\%$ al
giorno, su poche monete e poche settimane l'anno, e se si possa aprire una posizione da 100 USD in quegli stati non è
determinabile senza il libro ordini. **Non determinabile**, piccolo per natura; si misura solo registrando il libro
(periodo riservato, protocollo prima).

### 7.4 Sussidi

Punti, airdrop, gare di volume, rimborsi promozionali: la venue paga per il volume con un token di valore futuro ignoto.
Il valore atteso per dollaro di volume non è stimabile ex ante, e una stima ex post sugli airdrop passati soffre della
selezione dei sopravvissuti (si ricordano quelli andati bene). Fiscalmente sono redditi da cripto-attività (33 %),
legalmente si ottengono su venue non autorizzate. **Non determinabile**; non lo considero un vantaggio ma una lotteria
sponsorizzata.

### 7.5 Accesso e segmentazione

Essere un cliente SEE è uno svantaggio, non un vantaggio: niente Binance, leva 2:1 sui perpetual regolamentati, 33 %
sulle cripto spot. La segmentazione potrebbe creare scarti fra le venue SEE e quelle globali: KQ1 li ha misurati sotto i
costi. **Non costruibile.**

### 7.6 Orizzonte lungo

Premi di fattore (trend, momentum) a barre giornaliere: Sharpe tipici $\lesssim1$, quindi $\le0{,}14\,\%$ al giorno a
Kelly pieno con drawdown del 50 % e oltre. Accessibili a tutti, non un vantaggio tuo; rispetto al buy-and-hold il
segno non è garantito. Non misurato qui.

## 8. La griglia: ore × budget × capitale

### 8.1 Che cosa costa costruire ciascuno, e in quanto tempo

Ore di sviluppo con Claude Code: stime mie, non misure. Settimane = ore / (ore settimanali) alle tre colonne della
griglia.

| | denaro | ore | settimane a 3 / 10 / 20 h | rischio legale | rischio operativo |
|---|---|---|---|---|---|
| V1 annunci | 0–25 €/mese (VPS facoltativo); un canale veloce costa ≥ 500 USD/mese (fuori griglia) | 40–80 | 13–27 / 4–8 / 2–4 | reagire a un annuncio pubblico non è abuso (MiCA art. 87, lettura); le venue con copertura più ampia non sono autorizzate nell'UE (nessuna tutela MiFID, possibile oscuramento) | ordini in pochi secondi su monete che saltano del 15 %; al limite di banda l'esecuzione a quel prezzo non è garantita (`ANNOUNCEMENTS.md` §11.1); chiavi di trading da custodire |
| V2 corse | 5–100 €/mese | 80–150 | 27–50 / 8–15 / 4–8 | **possibile obbligo di autorizzazione**: la MiFID II esenta il conto proprio salvo chi applica tecniche HFT (infrastruttura di prossimità + alta frequenza di messaggi, art. 2(1)(d)(iii) e 4(1)(40), VERIFICATO); i perpetual di Kraken sono strumenti finanziari su un MTF; le soglie di messaggi (regolamento delegato 2017/565, art. 19) non sono state rilette | inventario e quotazioni vecchie colpite; disconnessioni |
| Costo (Lighter, maker Hyperliquid) | 0 € | 10–20 | 3–7 / 1–2 / 1 | venue non autorizzate; termini di Lighter non trovati; la dichiarazione ESMA rende "probabilmente" CFD i perpetual offerti al dettaglio UE | rischio di controparte e di ponte (bridge); nessuna protezione dal saldo negativo |
| Informazione (E0 del Lettore) | 0 € (quota gratuita di Gemini, chiave di un LLM, non di trading) | 5–10 per eseguirlo (il codice c'è) | 2–3 / 1 / 1 | nessuno | nessuno (è una misura) |
| Carry su Kraken SEE | 0 € | 5–10, poi ~1 h/settimana | 2–3 / 1 / 1 | venue regolamentata: leva 2:1, chiusura al 50 % del margine, protezione dal saldo negativo (se Kraken applica le misure ESMA) | **a 2:1 il corto viene chiuso con un rialzo di circa il 25 %** (margine iniziale 50 % del nozionale, chiusura sotto la metà): serve ribilanciare vendendo spot, e ogni vendita realizza plusvalenze al 33 % mentre la perdita del corto sta in un altro cesto (lettura NON VERIFICATA) |

### 8.2 Le celle

| | 0 €/mese | 20 €/mese | 100 €/mese |
|---|---|---|---|
| **3 h/settimana** | eseguire misure (`annwatch`, `latency_probe`), carry manuale | come a sinistra + VPS: utile solo per misurare la latenza dal VPS | idem; nessun vantaggio nuovo |
| **10 h/settimana** | + E0 del Lettore (informazione, testo) | + registratore su VPS (libri, periodo riservato, dopo un protocollo) | + dati storici? Tardis costa ≥ 350 USD/mese: fuori griglia |
| **20 h/settimana** | + sviluppo di un programma V1 (inutile senza canale ≤ 3 s) | idem | idem; un canale d'annunci veloce resta fuori griglia (≥ 500 USD/mese, NON VERIFICATO) |

| | 1000 USDT | 10 000 USDT |
|---|---|---|
| carry a 2:1 (lordo) | 0,26 USD/giorno; 20 €/mese lo superano (0,077 %/giorno) | 2,6 USD/giorno; 20 €/mese pesano 0,008 %/giorno, 100 €/mese 0,038 % (più del carry) |
| V1 con copertura misurata | $\le0{,}4$ USD/giorno | $\le4$ USD/giorno |
| futures CME Micro Bitcoin via IBKR (0,1 BTC a contratto, specifica non riletta) | un contratto supera il capitale: non dimensionabile | dimensionabile a 1 contratto |
| fasce di commissione | irraggiungibili | irraggiungibili (5 milioni USD a 30 giorni per la prima riduzione nella tabella Kraken verificata) |

**Dove la risposta cambia.** Il verdetto di nessuna riga cambia dentro la griglia: ore e budget non comprano né un canale
d'annunci ≤ 3 s, né la copertura delle venue, né il primo posto nelle corse, né un'informazione privata. Cambia ciò che
conviene fare: (i) con 1000 USDT qualunque spesa fissa supera ogni limite misurato tranne V1 ai prezzi di Binance, quindi
il budget giusto è 0 €; (ii) con 10 000 USDT un VPS da 5–20 € è sostenibile per *misurare*, non per guadagnare;
(iii) le ore servono a misurare (E0, latenze), non a costruire un vantaggio.

## 9. L'1 % al giorno: in quale scenario?

**In nessuno della griglia.** Il limite più alto fra quelli misurati è V1 con canale ≤ 3 s e tutte le monete eseguibili:
$0{,}40\,\%$/giorno ai prezzi di Binance, con la leva 2. Per l'1 % servirebbero, insieme:

| condizione | valore necessario | dove sei |
|---|---|---|
| eventi utili al giorno con la cattura di C1 | $\ge0{,}22$ | 0,09 (Binance FL+SL 2024–26), 0,06 nel 2026 |
| latenza del canale | $\le3$ s | ≥ 7,5 s in media dall'elenco pubblico |
| copertura delle venue | $\approx1$ | $\le0{,}1$ |
| cattura non erosa dall'affollamento | quella del 2024–25 | 2026 negativo |
| costo fisso del canale | $\ll0{,}4\,\%$ del capitale al giorno | 500 USD/mese ⇒ capitale ≥ 4 000 USDT con $\kappa=1$, ≥ 40 000 con $\kappa=0{,}1$ |

Le prime quattro righe non dipendono dalle risorse della griglia. Fuori dalla griglia, un'organizzazione con un canale
sotto il secondo, conti su molte venue (anche non SEE) e annunci di più exchange (Upbit, Coinbase, OKX, Bybit) potrebbe
arrivare all'ordine di grandezza: è il mestiere delle società di trading sulle notizie, e la Prop. 1 dice che anche per
loro la rendita è la distanza dal secondo più veloce.

## 10. Che cosa non è verificato

- **Fonti.** Le pagine sono state lette tramite un modello che riassume; i NON VERIFICATO sono elencati per fatto in
  `sources/`. I più importanti per te: commissioni cripto base dei derivati Kraken SEE (0,02 / 0,05 %), disponibilità
  dell'API dei derivati per i conti SEE, leva effettiva offerta a un cliente al dettaglio italiano dopo la dichiarazione
  ESMA, termini d'uso di Hyperliquid e Lighter per l'Italia, delibera CONSOB 20976/2019, data d'inizio del 33 %,
  trattamento fiscale dei perpetual DeFi e del funding, prezzi IBKR, prezzo di Tree of Alpha.
- **La pagina Kraken è stata vista da un nodo non italiano**: le commissioni e i prodotti mostrati a un residente
  italiano possono differire.
- **Le latenze** sono fra regioni cloud o dichiarate dalle venue; la tua non è misurata (§11).
- **Le proposizioni 1 e 3** dipendono da ipotesi dichiarate (libero accesso; il primo prende tutto); la 4 è derivata,
  non dimostrata in generale; il Cor. 2 è un'approssimazione al secondo ordine, controllata da una simulazione (G2).
- **Il carry** è una media 2020–2024 di Binance (non di Kraken, dove il funding per i tuoi perpetual può differire),
  lordo; la finestra di validazione non è stata letta.
- **La copertura delle venue** ($\kappa$): per i 10 eventi più grandi è verificata su Kraken perpetual, Hyperliquid e
  OKX SEE (0 su 10, `ANNOUNCEMENTS.md` §11.1); per gli 85 si sa solo che 8 avevano un perpetual Kraken (§7, punto 3,
  che non dice come sono stati individuati); per gli altri 75 la presenza su Hyperliquid e OKX non è misurata.
  $\kappa\approx0{,}1$ è quindi una stima, non una misura.
- **Il valore orario** del tuo tempo (20 €/h) e il cambio (0,86 € per USDT) sono ipotesi mie.
- **Le stime di ore di sviluppo** sono giudizi, non misure.
- **Audit.** Un controllo di sola lettura (un secondo modello, Sonnet) ha confrontato ogni numero con la sua fonte nel
  repository: i numeri tornano (carry, soglie, limiti sugli eventi, C1, THINBOOK, KQ5, latenze del sandbox); 13 rilievi
  di formulazione, etichetta o citazione, tutti corretti in questa versione. Non è un audit del ragionamento: le
  proposizioni del §2 non sono state ricontrollate da un altro modello.

## 11. Script per te, e che cosa riportarmi

Le misure che dipendono da dove sei non si fanno dal sandbox (è in un datacenter). Nessuno di questi script usa chiavi,
endpoint di conto o ordini, e **nessuno salva prezzi**: tengono solo orari, ritardi aggregati e codici di risposta,
quindi non consumano il periodo riservato.

### 11.1 `latency_probe.py` — quanto sei lontano dalle venue e dai loro flussi

`docs/research/advantages/latency_probe.py`, solo libreria standard di Python ≥ 3.10; test
`backend/tests/test_advantages_latency_probe.py` (nessuna rete, server finti locali). Misura: lo scarto del tuo
orologio da server NTP pubblici; per ogni host (Kraken spot e futures, Hyperliquid, Binance, OKX SEE, Coinbase, Upbit,
Lighter, Bybit UE) i tempi di connessione TCP, di stretta di mano TLS e della prima risposta, con i codici HTTP (un 403
o un 451 è un blocco geografico); per i flussi pubblici di scambi (Binance, Hyperliquid, Kraken spot e futures, OKX SEE,
Coinbase) il ritardo fra l'orario dell'exchange e l'arrivo da te, in quantili.

Istruzioni (Linux; su macOS e Windows uguale, salvo l'orologio):

1. Orologio sincronizzato: `timedatectl` deve dire `System clock synchronized: yes` (altrimenti vedi
   `ANNOUNCEMENTS.md` §11.2, punto 1).
2. Una prova breve per vedere che funziona:
   ```bash
   python3 docs/research/advantages/latency_probe.py run --quick --label casa-prova
   ```
3. Le misure vere: tre esecuzioni complete da casa, in tre momenti diversi (mattina, sera, durante un'apertura di
   Wall Street alle 15:30 italiane), con un'etichetta che dica il tipo di linea:
   ```bash
   python3 docs/research/advantages/latency_probe.py run --label casa-fibra-sera
   ```
4. Facoltativo, se hai un VPS: la stessa esecuzione dal VPS, con l'etichetta della regione.

**Che cosa riportarmi:** i file `latency_probe_<data>.json` prodotti (contengono solo ritardi, codici e la versione di
Python e del sistema operativo; nessun indirizzo della tua macchina) e il tipo di connessione. Che cosa ne leggerò:
per ogni flusso il ritardo mediano e al 90° percentile; se Binance o Bybit rispondono 403/451 dall'Italia; quanto
guadagneresti spostandoti su un VPS.

*Prova dal sandbox* (`results/latency_probe_sandbox.json`, `--quick`, un datacenter probabilmente negli USA, dietro un
proxy che intercetta il traffico: i tempi di connessione non valgono nulla, il server NTP non risponde, quindi i
ritardi non sono corretti per l'orologio; serve solo a dire che i lettori dei messaggi funzionano). Ritardo mediano
fra orario dell'exchange e arrivo: Coinbase 20 ms (226 stampe), Kraken futures 55 ms (12), Kraken spot 88 ms (32),
**Hyperliquid 351 ms** (82; 90° percentile 467 ms). Binance spot e futures rispondono 451 e Bybit UE 403 (blocchi
geografici di quel datacenter, non necessariamente tuoi); OKX SEE: connessione WebSocket rifiutata sulla porta 8443
(il sandbox probabilmente blocca le porte diverse dalla 443). Non verificati sulla documentazione: l'host pubblico di
Lighter (`mainnet.zklighter.elliot.ai`), l'host WebSocket SEE di OKX, la porta 443 per i flussi Binance; i lettori
di Binance e OKX sono provati solo sui test, non sul flusso vero. Se uno di questi dà 0 messaggi da casa, il file lo
dice nell'elenco degli errori: riportamelo così com'è.

### 11.2 `annwatch` — quanto tardi vedi un annuncio

Già nel repository (`backend/crypto/annreact/annwatch.py`), istruzioni complete in `ANNOUNCEMENTS.md` §11.2. Va tenuto
acceso 4–8 settimane (almeno 20 annunci). **Che cosa riportarmi:** l'uscita di
`python -m crypto.annreact.annwatch summary` (quantili della latenza, quota dovuta alla cache).

### 11.3 Lista di controllo dei conti (a mano, nessuno script)

Da leggere sulle pagine del tuo conto, senza creare chiavi:

| Venue | Che cosa guardare | Perché |
|---|---|---|
| Kraken Pro | la tua fascia di commissione spot e derivati; se il conto ha i derivati abilitati (questionario superato); **la leva massima che ti viene offerta su un perpetual cripto** (per esempio PF_XBTUSD); se nella pagina delle chiavi API compaiono permessi per i derivati | decide se la leva è 2:1 o 10:1 e se un programma può operare i derivati |
| Kraken app | se compare il prodotto "Perps" a 0,25 % per lato | è un'altra cosa rispetto a Kraken Pro |
| Hyperliquid | se l'interfaccia web blocca l'Italia; la versione e la data dei termini d'uso e se escludono l'UE | rischio legale e operativo |
| Lighter | se l'interfaccia blocca l'Italia; termini d'uso | idem |
| OKX | se il tuo paese vede gli X-Perps e con quale leva | venue regolamentata alternativa |
| IBKR | se hai i permessi per i futures CME e la commissione mostrata per il Micro Bitcoin | alternativa regolamentata, tassata al 26 % |
| Binance (app) | se puoi ancora comprare e depositare, o solo prelevare | stato reale dopo il 2026-07-01 |

**Che cosa riportarmi:** la tabella compilata (sì/no e numeri), senza schermate di dati personali.

## 12. Passo successivo e modello consigliato

1. **Tu** (fuori dalle sessioni): `latency_probe.py` tre volte, `annwatch` per 4–8 settimane, la lista di controllo.
2. **Una sessione Sonnet** (lavoro meccanico, nessun ragionamento nuovo): leggere i tuoi file e aggiornare le tabelle
   §3 e §4 con i tuoi numeri; se vuoi, eseguire E0 del Lettore sulla finestra di sviluppo (§6.4), già interamente
   specificata in `docs/reader/R2_R3_E0.md`.
3. **Opus solo se** una misura contraddice un verdetto: un tuo canale d'annunci con 90° percentile ≤ 5 s *e* una
   copertura delle venue sopra il 50 %, oppure un IC di E0 abbastanza grande da superare i costi. Allora va scritta una
   pre-registrazione nuova, e quello è ragionamento.
4. **Che cosa non farei.** Non cercherei una sesta direzione sui dati: la Prop. 1 dice perché ognuna finirebbe come le
   cinque precedenti. La domanda utile che resta è un'altra: quale rendimento più basso è dimostrabile con le tue
   risorse (il carry, misurato qui; l'epoca Elfo v4 è già disegnata per misurare "edge = 0 ± X" senza soglia di
   successo), oppure quale risorsa fuori griglia cambierebbe un verdetto (§9), e se vale il suo prezzo.

## Appendice — riprodurre

```bash
cd backend
```

```bash
DATAKIT_ROOT=/percorso/quantdesk-data/explore_v1 python ../docs/research/advantages/carry_magnitude.py run
```

(rifiuta di girare una seconda volta sullo stesso registro: per rifare i conti, copia la cartella)

```bash
python -m research.registry verify ../docs/research/advantages/registry_advantages.jsonl
```

```bash
python ../docs/research/advantages/bounds.py
```

```bash
python -m pytest tests/test_advantages_latency_probe.py -q
```

| Riga del registro | Studio | Che cosa |
|---|---|---|
| 1 | `advantages.carry_magnitude.prereg` | regola della misura del carry, spinta prima di leggere i dati |
| 2 | `advantages.carry_magnitude` | risultato (esplorativo, discovery, solo funding) |
