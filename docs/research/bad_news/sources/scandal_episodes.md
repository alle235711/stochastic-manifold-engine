# Episodi scandalo / reputazione S&P 500, 2006-2015 (nota sul metodo)

File: `scandal_episodes.csv` (29 episodi). Raccolta da ricerche web mirate e da pagine Wikipedia, comunicati e articoli.

Metodo: elenco di casi noti (da memoria) poi verifica uno a uno con ricerca/fetch; la data e quella letta nelle fonti, nessun prezzo o rendimento e stato consultato o copiato. VERIFICATO = data letta in una fonte; NON VERIFICATO = data approssimata (limite superiore) o appartenenza all'indice non controllata.

Limiti di copertura (importanti):
- Non e una lista completa: le ricerche generiche per anno ("CEO resigns affair" ecc.) hanno dato quasi solo casi fuori finestra (Intel 2018, Priceline 2016, Kroger 2025). Il metodo e stato quindi per nome di caso, con forte bias verso casi famosi.
- Pochi casi di tipo (a) personali veri; i casi (b) sono la maggioranza (16 su 29). Solo 2 di tipo (c), perche i denial di notizie false sono difficili da trovare per ricerca generica; Bear Stearns e borderline (voci poi rivelatesi fondate, quasi strutturale).
- L'ora (timing) e nota solo per pochi casi (Hurd dopo la chiusura; Jobs durante la seduta; Amazon/WikiLeaks); per gli altri e "ignoto" e va ricavata da feed intraday/EDGAR.
- Le date VERIFICATO sono spesso quelle di articoli datati o URL, non sempre il primo istante pubblico: la prima notizia puo precedere di ore o giorni (es. Wal-Mart/Roehm: data del licenziamento; RadioShack: data dell'ammissione al Star-Telegram).
- Gran parte delle fonti e stata letta tramite risultati di ricerca (snippet riassunti) piu alcune pagine Wikipedia aperte; non tutte le URL sono state aperte integralmente.
- Appartenenza all'S&P 500 al momento NON controllata per nessun caso con strumento dedicato; dubbi espliciti su Whole Foods (2007) e Abercrombie (2013). Il caso Thain (BofA, 2009-01-22) e riportato in gran parte da memoria: la data non e confermata dalle fonti lette.
- Casi b di tipo "decisione commerciale impopolare" (Verizon fee, BofA debit fee, Lowe's, Amazon/WikiLeaks) sono al margine della definizione (b): decidere se tenerli.
- Esclusi consapevolmente: accounting, enforcement, recall, M&A (es. Wal-Mart Messico 2012, Target data breach).
