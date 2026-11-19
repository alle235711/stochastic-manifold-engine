# Aste di apertura e chiusura NYSE e Nasdaq (fonti primarie)

Accesso: 2026-11-18. Tutti gli orari sono New York (ET). Le due sedi hanno regole diverse.
Stati: **VERIFICATO** = documento della borsa letto oggi. **NON VERIFICATO** = snippet.

## NYSE (scheda ufficiale, 2 pp.)
Fonti: https://www.nyse.com/publicdocs/nyse/NYSE_Auctions_Closing_Process_Fact_Sheet.pdf e https://WWW.NYSE.COM/publicdocs/nyse/markets/nyse/NYSE_Opening_and_Closing_Auctions_Fact_Sheet.pdf (stesso testo; data del documento non riportata nel PDF letto).

| Fatto | Valore | Citazione | Stato |
|---|---|---|---|
| Chiusura: cutoff MOC/LOC | 15:50 | "3:50 p.m. Cutoff time for MOC/LOC order entry" | VERIFICATO |
| Chiusura: imbalance regolamentare | pubblicato alle 15:50; poi solo ordini MOC/LOC di segno opposto ("offsetting") fino alle 16:00 | "Systemic publication of MOC/LOC Significant Imbalance is released ... Thereafter only offsetting MOC/LOC orders allowed" | VERIFICATO |
| Chiusura: imbalance informativo | dalle 15:50 fino alla chiusura, ogni 1 secondo se cambia: paired, unpaired, total imbalance, closing only interest price, continuous book clearing price | "disseminated every 1 second if different from the previous publication" | VERIFICATO |
| Modifica/cancellazione | MOC/LOC modificabili e cancellabili fino alle 15:50, poi no | "After 3:50 p.m. cannot be modified or canceled" | VERIFICATO |
| Closing Offset (CO) | solo limite, nessuna validazione contro l'imbalance, cede a tutto il resto | citazione | VERIFICATO |
| Apertura: gateway | ordini accettati dalle 6:30; solo titoli NYSE nell'asta d'apertura | "Only NYSE-listed securities can participate in the opening auction" | VERIFICATO |
| Apertura: diffusione imbalance | dalle 8:00, ogni 1 secondo se cambiato, fino all'apertura del titolo | "Dissemination of Opening information begins" (8:00) | VERIFICATO |
| Apertura: ordini | si possono inserire e cancellare fino all'apertura del titolo (anche dopo le 9:30) | "Orders can be entered and cancelled until the security is opened by the DMM" | VERIFICATO |
| Apertura algoritmica | il DMM puo' aprire in automatico entro il 10% dal prezzo di riferimento | "within 10% of the reference price" | VERIFICATO |
| Altri orari NYSE visti in snippet (15:00, 15:55, 15:58 per cancellazioni) | in conflitto tra fonti; non usare | snippet | NON VERIFICATO |

## Nasdaq
Fonti: https://www.nasdaqtrader.com/content/productsservices/Trading/ClosingCrossfaq.pdf (FAQ Nasdaq, 2 pp.) e https://www.nasdaqtrader.com/Trader.aspx?id=OpenClose

| Fatto | Valore | Citazione | Stato |
|---|---|---|---|
| Chiusura: ordini prima delle 15:50 | MOC, LOC e Imbalance-Only (IO) accettati prima delle 15:50 | "Prior to 3:50 p.m. ET Nasdaq begins accepting Market-On-Close (MOC), Limit-On-Close (LOC), and Imbalance-Only (IO) orders." | VERIFICATO |
| 15:50 | inizia la diffusione anticipata (early) dell'informazione; ordini MOC/LOC/IO ancora accettati ma non modificabili ne' cancellabili | "Early dissemination of closing information begins." | VERIFICATO |
| 15:55 | inizia la diffusione del NOII; Nasdaq smette di accettare ordini MOC; LOC fino alle 15:58, non cancellabili/modificabili dopo la registrazione | "Nasdaq stops accepting MOC orders. LOC orders may be entered until 3:58 p.m. ET" | VERIFICATO |
| NOII dopo le 15:55 | ogni secondo (tra 15:50 e 15:55 ogni 10 secondi, da altra riga della FAQ) | "Between 3:55 p.m. ET and 4:00 p.m. ET, Nasdaq will disseminate the NOII every second" | VERIFICATO |
| Pagina "Opening and Closing Crosses" | indica: imbalance info chiusura dalle 15:50; apertura dalle 9:25; Opening Cross alle 9:30; Closing Cross alle 16:00; trading ed order entry dalle 4:00 | "Dissemination of imbalance information begins" 3:50 p.m. / 9:25 a.m. | VERIFICATO (le due pagine Nasdaq non coincidono sul 15:50 vs 15:55 per l'inizio del NOII completo: l'FAQ distingue early 15:50 e NOII 15:55) |
| Abbonamento ai dati | "This data is available by subscription only via: Nasdaq TotalView" (NOII Nasdaq) | pagina Nasdaq | VERIFICATO |

## IBKR e imbalance via API
| Fatto | Valore | Fonte | Stato |
|---|---|---|---|
| Tick types d'asta | Auction Volume (34), Auction Price (35), Auction Imbalance (36), Regulatory Imbalance (61 nel testo: "The imbalance that is used to determine which at-the-open or at-the-close orders can be entered") | https://interactivebrokers.github.io/tws-api/tick_types.html (doc marcata deprecated) | VERIFICATO (esistenza dei tick; non dice per quali sedi/abbonamenti) |
| Prezzo abbonamenti imbalance IBKR | NYSE Order Imbalances USD 1,00/mese (non-pro); NYSE Arca e NYSE MKT Order Imbalances USD 1,00; NASDAQ TotalView-OpenView USD 16,50; NYSE OpenBook (L2) USD 25,00 | https://www.interactivebrokers.ie/en/pricing/market-data-pricing.php | VERIFICATO (prezzi) |
| Se i tick 34-36 per Nasdaq arrivino col solo TotalView-OpenView | NON TROVATO | - | NON TROVATO |
| Latenza / frequenza dei tick imbalance su IBKR | NON TROVATO (da misurare con un test) | - | NON TROVATO |
