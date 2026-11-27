## 5. Che cosa non è verificato

**Fonti** (`sources/*.md`; "VERIFICATO" = pagina primaria letta il 2026-11-27 attraverso il riassuntore di WebFetch,
quindi le citazioni sono quelle restituite dallo strumento):

- **Turbo certificate sull'S&P 500**: esistenza, assenza di marginazione, knock-out a zero, finanziamento
  Euribor 1M + spread dell'emittente e premio per il gap nel prezzo sono VERIFICATI sulla brochure BNP Paribas; lo
  **spread di finanziamento in % annuo**, la forchetta denaro/lettera tipica, gli orari del market maker e la gamma di
  leve sui sottostanti USA sono **NON TROVATI**. I costi 0,05 % per unità di nozionale scambiato e 2 %/anno di spread
  del §3 sono quindi IPOTESI (con lo stress 0,15 % e 3,5 %).
- **Fiscalità dei certificati**: 26 %, redditi diversi compensabili, riporto 4 anni solo da fonti secondarie
  (NON VERIFICATO; la lettera esatta dell'art. 67 TUIR non è stata letta). Derivati via broker estero: 26 %, quadro
  RT, riporto 4 anni VERIFICATO (Ris. 71/E 2016). Legge di bilancio 2027: nessuna modifica su cripto/derivati secondo
  una sintesi secondaria (NON VERIFICATO; testo ufficiale non aperto).
- **Kraken EEA**: la tabella di leva 10×/5×/3,33×/2× è VERIFICATA ma non distingue cliente al dettaglio e
  professionale; dopo la dichiarazione ESMA del 2026-02-24 un perpetual potrebbe essere un CFD (2:1 sulle cripto):
  **NON TROVATO**. Per questo il tetto primario di U2 è 2 e 10 è una sensibilità.
- **IBKR**: CFD sull'indice (finanziamento BM ± 1,5 %), minimo del conto a margine 2000 €, accesso a OESX/XSP e ai
  micro future cripto: tutti NON VERIFICATI (pagine 403).
- **OESX dicembre 2027**: moltiplicatore 10 €/punto e stile europeo VERIFICATI; la presenza della serie dicembre 2027
  NON VERIFICATA.
- **Letteratura**: Browne (1999) VERIFICATO sul testo completo; Föllmer–Leukert, Kulldorff, Dubins–Savage NON
  VERIFICATI (citati per l'enunciato, non usati come premessa: la Prop. 3 è dimostrata qui); segno dei rendimenti
  delle call OTM sull'S&P 500 NON DETERMINATO (due fonti discordi, nessuna letta nel testo).
- **Hyperliquid** e venue non autorizzate nello SEE: escluse dal protocollo (regola dell'utente sull'accesso legale).

**Modello e misure.**

- Il bootstrap prende dai dati solo la forma; lo Sharpe è un parametro e la sua distribuzione di pianificazione è
  quella pre-registrata (prior $\mathcal N(0;0{,}5^2)$ × verosimiglianza del campione). Un'altra prior sposta
  $\bar P$ di circa 0,39 per unità di Sharpe (Cor. 3.2).
- U1 è il mercato USA totale (CRSP), non l'S&P 500, e non contiene il cambio EUR/USD: un veicolo non quanto aggiunge
  circa l'8 % di volatilità (IPOTESI) e abbassa lo Sharpe effettivo di circa il 10 %.
- Il ribilanciamento è a chiusura giornaliera; un turbo può andare in knock-out *dentro* la giornata, e la simulazione
  vede solo il minimo della chiusura. La protezione $W\ge0$ è applicata alla chiusura.
- Lo spread di finanziamento del turbo cambia con lo strike e con l'emittente; qui è costante.
- La distribuzione di pianificazione di U2 (BTC) usa la finestra 2020–2024, la più rialzista della sua storia e nota
  all'autore dai dati d'addestramento: i numeri di U2 vanno letti come curve in $s$, non come una stima.
- La Prop. 4 (frontiera a tre livelli) è DERIVATA FORMALMENTE; la sua politica nel simulatore è una replica numerica.
- Nessuna parte è formalizzata in Lean.
