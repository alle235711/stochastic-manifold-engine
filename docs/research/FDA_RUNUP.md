# Corsa prima delle decisioni FDA (scenario D, stadio D1): pre-registrazione pronta, conferma non eseguita

Data: 2026-11-24. Ramo `research/fda-calendar`. Segue `docs/research/FDA_CALENDAR.md` (stadio D0). **Nessun prezzo e
nessun rendimento di nessuna società del calendario è stato letto**, in nessuna forma.

⟨ESITO_D1⟩

## 1. Passo 1: i prezzi che servirebbero, e chi li ha

D1 chiede rendimenti giornalieri **di tutte** le società del calendario, comprese quelle poi ritirate dal listino,
acquisite o fallite. Prima di leggere un prezzo ho verificato, con soli metadati, (a) quali fonti pubbliche e
gratuite li coprono e (b) quanta parte del campione si perderebbe senza i delistati.

**(a) Fonti.** Rassegna completa, con URL, citazioni e stato in
`docs/research/fda_calendar/sources/price_sources.md` (letta da un subagente Sonnet il 2026-11-23: solo pagine di
documentazione e prezzi; una richiesta per errore a una pagina di quotazioni di Stooq è tornata vuota, nessun valore
visto, ed è dichiarata nel file).

| Fonte | Delistati | Chiave | Costo per uno scarico una tantum (2016 → 2026-07) | Stato |
|---|---|---|---|---|
| Yahoo / yfinance | incompleti, non garantiti; ticker riusati mostrano un'altra società | no | 0 | copertura NON VERIFICATA (solo fonti secondarie), termini "personal use" VERIFICATI |
| Stooq | non determinabile | no | 0 | NON VERIFICATO (pagine vuote) |
| Alpaca Basic | elenco degli asset `inactive` sì; barre dei delistati non documentate | sì | 0 (Plus 99 USD/mese) | in parte VERIFICATO |
| EODHD Historian | "Delisted tickers are available in any of our packages" | sì | **19,99 USD** (un mese) | VERIFICATO (prezzo e dichiarazione) |
| Tiingo Power | documentazione muta sui delistati | sì | 30 USD | VERIFICATO (prezzo) |
| Sharadar SEP (Nasdaq Data Link) | sì, senza sopravvivenza (fonte secondaria) | sì | ~9–39 USD/mese | NON VERIFICATO |
| Polygon / Massive Advanced | `active=false`, `delisted_utc` nei metadati | sì | 199 USD | VERIFICATO (piano) |
| Norgate Platinum | sì dal 1990 (OTC a parte) | abbonamento | 346,50 USD / 6 mesi | VERIFICATO |
| FirstRate Data | "Over 7000 delisted stocks" | no (file a pagamento) | prezzo del pacchetto non letto | VERIFICATO in parte |
| CRSP (WRDS) | riferimento accademico, con rendimenti di delisting | conto istituzionale | dipende dall'università | NON VERIFICATO qui |

**Nessuna fonte gratuita e senza chiave è verificata per i delistati.** Le regole della sessione escludono le
chiavi; quindi con le fonti ammesse stanotte resta solo Yahoo, che non tiene i titoli ritirati.

**(b) Quanto si perderebbe.** ⟨SOPRAVVIVENZA⟩

## 2. La pre-registrazione di D1 (pronta, registrata, non eseguita)

Registrata nel registro dedicato (`docs/research/fda_calendar/registry.jsonl`, studio `fda_calendar.D1.prereg`) con
lo sha256 degli eventi congelati di D0, **prima** che qualunque prezzo sia stato letto. Il testo esatto è
`backend/research/fda_calendar/rules_d1.py`; qui la sintesi.

- **Eventi.** Gli eventi di `fda_calendar_v1/events.jsonl` (sha256 nella riga di congelamento di D0). La data in
  vigore a una seduta $d$ è l'ultima data della storia dell'evento accettata da EDGAR entro le 09:00 ET di $d$
  (`calendar.operative_date`).
- **Sedute** = i giorni con una barra giornaliera di SPY nella fonte prezzi (nessun import da `agent/`).
- **Ingresso** all'apertura della 20ª seduta prima di $s(T)$ (prima seduta $\ge T$). **Uscita** alla chiusura della
  2ª seduta prima di $s(T)$; **uscita anticipata** all'apertura successiva all'accettazione di un esito (approvazione
  o CRL) o di una nuova data dello stesso evento, se arriva prima: il salto si conta (lettura pessimistica della
  bozza).
- **Universo all'ingresso.** Prezzo $\ge2$ USD; capitalizzazione 50 milioni – 5 miliardi (azioni dall'ultimo
  `dei:EntityCommonStockSharesOutstanding` accettato prima dell'ingresso × chiusura precedente); controvalore mediano
  a 20 sedute $\ge1$ milione USD.
- **Libro.** Al più 3 posizioni da 1/3 del NAV, nessun ribilanciamento, cassa a zero; a parità vince la $T$ più vicina,
  poi il CIK più basso.
- **Ciclo di vita.** Delisting in corso: ultimo prezzo; delisting per insolvenza senza prezzo successivo: ultima
  chiusura × 0,70 (correzione di Shumway, pessimistica); acquisizione: corrispettivo in contanti; sospensione
  all'ingresso: evento saltato e contato.
- **Costi** (dichiarati prima): metà spread Abdi–Ranaldo (21 sedute, pavimento 2 bp) per lato; commissione IBKR
  Tiered max(0,35; 0,0035 × azioni) USD; tassa SEC 0,0000206 sulle vendite. Griglia di sensibilità: spread ×1, ×2, ×3;
  commissione Fixed.
- **Statistica.** Eccesso netto (log) per evento rispetto al buy-and-hold equipesato delle biotech (SIC 2834/2836)
  nella stessa fascia di capitalizzazione, ribilanciato ogni mese, sullo stesso intervallo; media sugli eventi;
  **grappoli per data d'ingresso** (bootstrap dei grappoli, B = 10 000, seme 20261124); robustezza per settimana ISO.
- **Finestre.** Esplorazione 2016-01-01 → 2020-12-31 (al più **10 occhiate** registrate, con un elenco chiuso di
  varianti ammesse: ingresso −30/−20/−15/−10, uscita −1/−2/−3, ritardo minimo 0/5 sedute); conferma
  **2021-01-01 → 2026-07-31**, un colpo.
- **Cancello C1.** Passa se e solo se: (1) media $\ge+1{,}0\,\%$ per evento; (2) limite inferiore unilaterale al
  95 % $>0$; (3) media $>0$ nel 2021–2023 e nel 2024–2026-07 separatamente; (4) media $>0$ senza i 5 eventi migliori.
  Se fallisce lo scenario D è chiuso per questa regola.
- **Sempre riportati:** $n$, grappoli, per anno, per terzile di capitalizzazione, senza i 1/3/5 migliori, MDE, eventi
  persi per motivo, uscite anticipate per tipo.
- **Portafoglio** su 1000 €: conto a contanti (leva 1) e, separatamente, CFD su azioni fino a 5:1 (finanziamento =
  tasso di riferimento + 3 % annuo); NAV giornaliero, media di Newey–West, drawdown, confronto con la liquidità
  (€STR) e con il NASDAQ Biotechnology Index.

⟨POTENZA⟩

**Differenze dalla bozza del §7.2 di `SCENARIOS_INFORMATION.md`**: grappoli per data d'ingresso invece che per
settimana (il compito chiede "grappoli per data"; la settimana resta come robustezza); trattamento esplicito di
delisting, acquisizioni e sospensioni; occhiate esplorative contate e varianti chiuse; esito e rinvio presi dal testo
degli 8-K (`outcome.py`), non da fonti FDA.

## 3. Che cosa servirebbe per eseguire D1

⟨SERVIREBBE⟩
