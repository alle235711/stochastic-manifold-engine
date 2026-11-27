# Letteratura: raggiungere un obiettivo entro una scadenza (fonti)

Accesso: 2026-11-27. Stati: **VERIFICATO** = enunciato letto nel testo del lavoro; **VERIFICATO SULL'ABSTRACT**; **NON VERIFICATO** (snippet, memoria, pagina bloccata).
Gia' VERIFICATO altrove, solo citato: McLean & Pontiff (2016, JF) in `premia_x2/sources/literature_sharpe.md` (-26% fuori campione, -58% dopo la pubblicazione).
Bloccati oggi: core.ac.uk e econstor.eu (Cloudflare/403) per Foellmer-Leukert; SIAM e Springer a pagamento.

## 1. Browne (1999), Adv. Appl. Probab. 31(2): 551-577 — VERIFICATO
Letto il PDF completo (copia scispace.com del testo pubblicato, 27 pagine; https://scispace.com/pdf/reaching-goals-by-a-deadline-digital-options-and-continuous-4cc627vx0s.pdf; DOI 10.1239/aap/1029955147). Simboli greci persi dall'estrazione ma la struttura e' leggibile; Phi = c.d.f. normale (Remark on notation).
- Ipotesi: n azioni + un titolo privo di rischio con tasso r(t) > 0; moto browniano n-dim, controlli ammissibili adattati e non anticipanti; theta(t) = sigma^{-1}(t)(mu(t) - r(t)1) >= 0 ("market price of risk", Sez. 2); obiettivo b > X_0; **nessun vincolo su leva/borrowing** (Sez. 5.1: "ability to borrow an unlimited amount"), nessun costo di transazione, nessun salto.
- Teorema 3.1 (eq. 3.1): V(t,x;b) = Phi( Phi^{-1}( x / (b R(t,T)) ) + sqrt( int_t^T theta'(s) theta(s) ds ) ), R(t,T) = exp(-int_t^T r). Per x >= b R(t,T): V = 1, politica = tutto nel titolo privo di rischio (Remark 3.1).
- Caso a coefficienti costanti (eq. 3.3): V(t,x;b) = Phi( Phi^{-1}( (x/b) e^{r(T-t)} ) + sqrt(theta'theta (T-t)) ). Con un solo titolo, theta = (mu - r)/sigma (rapporto di Sharpe), quindi **V(0,x;b) = Phi( Phi^{-1}(x e^{rT}/b) + theta sqrt(T) )**: forma attesa confermata.
- Politica ottima (3.5, una azione): f*_t = (1/(sigma sqrt(T-t))) b e^{-r(T-t)} phi( Phi^{-1}( (x/b) e^{r(T-t)} ) ), indipendente da mu (solo caso n = 1, costanti).
- Prop. 4.1: la politica dinamica ottima equivale a comprare al tempo 0 una **opzione digitale europea** call con payoff B e strike K* = S_0 exp{(r - sigma^2/2)T - sigma sqrt(T) Phi^{-1}(X_0 e^{rT}/B)}; X_0 e' il prezzo Black-Scholes della digitale. Remark 4.1: l'equivalenza vale solo per n = 1 a coefficienti costanti; nel caso generale la digitale e' sul portafoglio log-ottimo.
- Teorema 3.1 generalizza Kulldorff e Heath (1991) citati nel testo ("[13, Theorem 7]": caso r = 0, sigma = 1).

## 2. Foellmer & Leukert (1999), Finance Stoch. 3: 251-273 — VERIFICATO SULL'ABSTRACT (parziale)
Fonte: https://ideas.repec.org/a/spr/finsto/v3y1999i3p251-273.html (abstract + keyword "Neyman-Pearson lemma"), e risultati di ricerca su Springer (DOI 10.1007/s007800050062). Cosa dice l'abstract: in mercato incompleto la superreplica richiede capitale spesso eccessivo; si cerca una copertura con capitale iniziale vincolato che riesca con probabilita' massima ("quantile hedging", versione dinamica del VaR).
Enunciato di Neyman-Pearson (insieme di successo ottimo = {phi dP*/dP <= a}, con phi la densita' della misura martingala, a scelto per saturare il vincolo di capitale V_0, sotto mercato completo/misura martingala): NON letto nel testo (PDF bloccato); da memoria, **NON VERIFICATO**.

## 3. Kulldorff (1993), SIAM J. Control Optim. 31(1): 52-69; Dubins & Savage
- Kulldorff: dati bibliografici confermati (DOI 10.1137/0331005, https://epubs.siam.org/doi/10.1137/0331005), abstract non accessibile (paywall, "No abstract available" su scilit). Browne (1999) lo cita come caso particolare r = 0 (VERIFICATO nel testo di Browne, vedi 1). Enunciato di Kulldorff: NON VERIFICATO.
- Ross (1989) "Controlling a Process to a Goal in Finite Time", Math. Oper. Res. 14(3): 400; risultato riportato da ricerca: il gioco audace (bold play) e' ottimo per red-and-black/roulette sfavorevoli in tempo continuo con limite di tempo. NON VERIFICATO (snippet).
- Dubins & Savage, *How to Gamble If You Must* (1965): non consultato. Enunciato da memoria (bold play ottimo nei giochi sfavorevoli per massimizzare la probabilita' di raggiungere l'obiettivo): NON VERIFICATO.

## 4. Altri lavori su goal-reaching con vincoli, costi, salti
| Lavoro | Risultato in una riga | Stato |
|---|---|---|
| Krabichler & Wunsch, "Hedging Goals", arXiv:2105.07915 (2021, preprint) https://arxiv.org/abs/2105.07915 | massimizzare la probabilita' di raggiungere l'obiettivo (quantile hedging) e minimizzare lo shortfall atteso (efficient hedging) danno la stessa politica; metodo model-free con reinforcement learning, descritto come primo approccio algoritmico che trova soluzioni ottime **con costi di transazione** | VERIFICATO SULL'ABSTRACT |
| Cvitanic & Karatzas (1999) (citato in Krabichler-Wunsch) | dualita' convessa per esistenza della soluzione, forme esplicite per casi con un solo titolo | NON VERIFICATO (di seconda mano) |
| Spivak & Cvitanic (1999) | citato da Krabichler-Wunsch come altro approccio al goal-reaching; titolo/contenuto non trovati | NON TROVATO |
| Browne (1999) "Beating a moving target", Finance Stoch. 3: 275-294 | nel testo letto di Browne (1) il benchmark stocastico e' trattato (abstract); riferimento esatto non verificato | VERIFICATO SULL'ABSTRACT per il tema; riferimento NON VERIFICATO |
Nessun lavoro con vincoli di leva o salti letto: **NON TROVATO**. Browne 1999 assume leva illimitata: con tetto di leva (es. 2:1) la formula (3.3) e' solo un limite superiore, non dimostrato qui.

## 5. Rendimenti di call OTM su indici
| Lavoro | Cosa dice | Stato |
|---|---|---|
| Bakshi, Madan & Panayotov (2010), JFE 97(1): 130-154, DOI 10.1016/j.jfineco.2010.03.009 | se il pricing kernel e' a U, i claim con payoff sul lato alto hanno rendimenti attesi **negativi** oltre una soglia di strike (legata alla pendenza del kernel nel tratto crescente); evidenza su call S&P 500, call su indici internazionali, call digitali, upside variance, "kernel call": "broadly supports". Dimensione numerica non letta | VERIFICATO SULL'ABSTRACT (https://ideas.repec.org/a/eee/jfinec/v97y2010i1p130-154.html) |
| Coval & Shumway (2001), J. Finance 56(3): 983-1009, DOI 10.1111/0022-1082.00352 | abstract: rendimenti attesi delle call superiori a quelli del sottostante e crescenti con lo strike; put sotto il tasso privo di rischio; straddle ATM a beta zero perdono circa 3% a settimana (da estratto parziale) | NON VERIFICATO (snippet RePEc/typeset.io) |
| Constantinides, Jackwerth & Savov | rigettano l'ipotesi di Coval-Shumway per call S&P 500 ma non per put, notando dati mancanti scartati | NON VERIFICATO (snippet) |
Segno: BMP (abstract) = negativo per call molto OTM; Coval-Shumway = positivo e crescente con lo strike (abstract). Le due fonti non vanno fuse in un numero: grandezza NON TROVATA.

## 6. Decadimento dei premi e Deflated Sharpe Ratio
- McLean & Pontiff (2016): gia' VERIFICATO in literature_sharpe.md.
- Bailey & Lopez de Prado (2014), "The Deflated Sharpe Ratio", J. Portfolio Management 40(5): copia d'autore http://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf (PDF scaricato; pdftotext perde i simboli ma conserva struttura, Z, Euler-Mascheroni, Eq. (1)-(2)). Struttura letta: DSR = Z[ (SR^ - SR0) sqrt(T-1) / sqrt(1 - g3 SR^ + (g4-1)/4 SR^2) ] (Eq. 2; g3 skewness, g4 kurtosis dei rendimenti della strategia scelta, T lunghezza campione, Z c.d.f. normale), SR0 = sqrt(V[{SR_n}]) ( (1-gamma) Z^{-1}(1-1/N) + gamma Z^{-1}(1-1/(N e)) ) (Eq. 1/2), gamma ~ 0,5772 Euler-Mascheroni, N numero di prove indipendenti, V[{SR_n}] varianza degli SR stimati tra le prove. Testo: "DSR is a PSR where the rejection threshold is adjusted to reflect the multiplicity of trials." Verifica simbolo per simbolo (es. se SR^ o SR0 compare nel denominatore) NON possibile dal testo estratto: **VERIFICATO nella struttura, simboli esatti NON VERIFICATI**.

## Non verificato / da fare
1. Enunciato Neyman-Pearson di Foellmer-Leukert; Kulldorff 1993; Dubins-Savage; Spivak-Cvitanic; Cvitanic-Karatzas.
2. Dimensione dei rendimenti delle call OTM S&P 500 (BMP, Coval-Shumway); nessun numero dal testo.
3. Estensioni con leva limitata, costi, salti (solo Krabichler-Wunsch per i costi, abstract).
4. Formula DSR: riga esatta da ricontrollare sul PDF originale (non sull'estrazione testuale).
