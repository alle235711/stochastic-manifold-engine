# Audit teorico: draft_s1.md, goal.py, sim.py

Metodo: derivazioni rifatte a mano; numeri ricalcolati con codice indipendente (scritto in /tmp, non usa le funzioni di goal.py
per la tabella 1.1); MC di sim.py contro le forme chiuse (10-40k percorsi, sigma = 0,2, s = 0,4, b = 2,3514).
Severita: ERRORE (sbagliato o fuorviante), IMPRECISO (sovrastimato, ipotesi mancante, arrotondamento), OK.

## A. Matematica di draft_s1.md

- **OK** Prop. 1 (§1.1). Derivata, concavita (seconda derivata $-2a/(x^3\sqrt T)<0$), $x^\ast=1{,}3077$, massimo
  $\Phi(s-\sqrt{2\ln b})$. Mediana 0,717 e $P(W_T<1/2)=0{,}391$ a $x^\ast$, $s=0{,}4$: confermati.
  *IMPRECISO*: manca l'ipotesi $b>e^{rT}$ ($a>0$); con $a\le0$ la formula di $x^\ast$ non esiste.
- **OK** Prop. 2 (§1.2). Formula del primo passaggio e limite $1/b$ per $x\to\infty$ corretti. *IMPRECISO*: vale solo con
  monitoraggio continuo. Con 2016 passi/anno e $x=2{,}85$ la sim da 0,492 contro 0,507 (bias ~ $0{,}58\,x\sqrt{dt}$ sulla barriera),
  da dichiarare accanto alla tabella. A $s=0$ il sup non e raggiunto (cresce in $x$); `x_star_hit` restituisce un $x$ arbitrario (15,8) su un plateau.
- **OK** Prop. 3, passi del teorema: densita $dQ/dP=e^{-sB_T-s^2T/2}$ (segno coerente con la deriva $r+xs$); $B_T\sim N(-sT,T)$ sotto $Q$;
  supermartingala (Fatou, $W\ge0$); Markov; Neyman-Pearson; $c=-sT-\sqrt T\Phi^{-1}(\alpha)$; $P(A)=\Phi(\Phi^{-1}(\alpha)+s\sqrt T)$.
  Tutto verificato. La soglia in termini di $\tilde B=B+st$ vale $-\sqrt T\Phi^{-1}(\alpha)$: non dipende da $s$, quindi
  la politica non dipende dall'*entita* di $s$. Con $b=2$ e $r=0$ la soglia e 0; $P^\ast$ ricalcolato (0,425/0,584/0,791 ecc.) = tabella.
- **IMPRECISO** Prop. 3, "non dipende da $s$". Falso per il segno: per $s<0$ il claim ottimo e $b\mathbf 1\{B_T\le c\}$, quindi
  $x^\ast$ ha segno $-$ (corto). La formula $\varphi/(\Phi\sqrt{T-t})$ e il valore assoluto. La politica richiede anche $s$ *costante e noto nel segno*.
  Fix: scrivere $x^\ast=\operatorname{sgn}(s)\,\varphi(\eta)/(\Phi(\eta)\sqrt{T-t})$ e aggiungere "in unita di volatilita del Browniano".
- **ERRORE (sovrastima)** "Il tetto vale anche con ... salti ... come limite superiore, purche esista una misura martingala con quella
  densita". Con salti il mercato e incompleto e un premio per il rischio di salto cambia il compensatore sotto $Q$: la densita
  $e^{-sB_T-\dots}$ non rende martingala l'attivo, e la formula con $s$ = Sharpe diffusivo **non e un limite superiore**; il limite
  corretto e un inf su tutte le misure martingala (Foellmer-Leukert), in generale piu alto. Per costi, tetti di leva e
  ribilanciamento discreto (sottoclassi di strategie, ricchezza minore) l'affermazione e giusta. Fix: separare i due casi; per i salti
  "non coperto dalla prova".
- **IMPRECISO** "Sharpe variabile ... $(\int\theta^\top\theta\,dt)^{1/2}$ ... incluso il valore di un segnale di timing". Vale solo
  per coefficienti **deterministici** (come dice la parentesi). Un segnale di timing rende $\theta_t$ aleatorio: $dP/dQ$ non e
  gaussiana, il tetto non e $\Phi(\Phi^{-1}+\sqrt{\int\theta^2})$ e il teorema non lo copre. Fix: togliere la frase o dichiararla CONGETTURA.
- **IMPRECISO** Ipotesi mancanti in Prop. 3: $r$ costante, $W_0=1$ senza prelievi, filtrazione del solo Browniano (un'informazione
  extra non negoziabile rompe la completezza), $b>e^{rT}$ (altrimenti $P^\ast=1$). L'*uguaglianza* richiede completezza e leva
  illimitata: $x^\ast\sim1/\sqrt{T-t}\to\infty$ vicino a $T$, e $\sim\sqrt{2\ln(1/W)}$ vicino a 0. Con un tetto di leva il tetto non e raggiunto.
- **OK** Cor. 3.1: soglie 0 / 0,1884 / 0,2502 ricalcolate (0,188 / 0,250). *Cosmetico*: scrivere $|s|\ge$.
- **OK / IMPRECISO** Cor. 3.2 e 0,391. $\varphi(\Phi^{-1}(1/b))=0{,}39193$: si arrotonda a 0,392, non 0,391. "Lo raggiunge puntando tutto"
  e impreciso: lo raggiunge la replica di $b\mathbf 1_A$ con $Q(A)=1/b$ (tutto o niente, ma con leva finita a $s=0$ solo nel limite).
- **OK** $P(W_T<1/2)=1-P^\ast$: vale per l'ottimizzatore, perche $E_Q W_T=e^{rT}$ forza $W_T=0$ fuori da $A$ ($Q$-q.c.).
- **OK** Prop. 4 (formule). Con costruzione LP indipendente (budget, $Q(C)=\Phi(\Phi^{-1}\beta+s)$) la colonna "tetto con $P(W<1/2)\le0{,}2$" coincide
  alla 4a cifra a tutti gli $s$. L'etichetta "DERIVATO" e corretta: l'ottimalita congiunta ($C$ = rapporto piu basso, $A$ = piu alto) segue da una
  Lagrangiana a due moltiplicatori con estremi {0,h,b}, ma non e scritta. *IMPRECISO*: dichiarare $b>h$, $\beta$ vincolante, $q_A+q_C\le1$, e che $P(W<h)$ e stretto (il livello $h$ stesso non conta).
- **OK** Tabella 1.1, **tutte** le righe e colonne (anche s = 0, 0,4, 1,0 richieste). Righe: costante $x^\ast$: 0,0955 / 0,182 / 0,379;
  Kelly: n.d. / 0,0263 / 0,361; stop al bersaglio: 0,4253 ($x\to\infty$) / 0,5066 ($x$=2,85) / 0,6701 ($x$=2,18);
  tetto: 0,4253 / 0,5838 / 0,7915; frontiera ($\beta=0{,}2$): 0,3241 / 0,5155 / 0,7892. Tutto entro 0,001 dal testo (Kelly s=1: 0,361 vs 0,36 nel §1.1.5 ok).
  Lordo e 33 % (0,500/0,655/0,841; 0,401/0,560/0,773) ok.
- **IMPRECISO** §1.6: la tabella dipende da $\sigma_{fis}=0{,}17$ e vol. implicita $0{,}19$ (da `results/theory.json`), **non scritti nel testo**; con $\sigma=0{,}15$ / $0{,}30$ la colonna 3 va da 0,342 a 0,349.
  Il modello suppone anche una $P$ lognormale pura: tutto lo skew e trattato come premio, mentre in parte e asimmetria vera di $S_T$
  (i 5-6 punti sono un limite superiore del costo, non una stima). Il prezzo della digitale con skew e verificato (vedi B).
- **OK** §1.7 tabella carry: i 12 valori ricalcolati coincidono ($0{,}4516-0{,}4253=+2{,}6$ punti).
  **IMPRECISO**: $r$ nel teorema e il tasso di *tutta* la ricchezza; il carry vale solo sul capitale non usato come margine, cioe $r$ variabile in
  $(t,W)$ (circa $r(1-\text{margine})$), per cui la tabella con $r$ costante e un'approssimazione, non un tetto. Inoltre uno Sharpe 5,1
  *negoziabile* entrerebbe nel tetto come $s$; escluderlo e un'ipotesi di capacita, non un teorema. Le righe $r=6\,\%$, $10\,\%$ vanno etichettate IPOTESI.
- **IMPRECISO** Obiettivo netto: $b=1+1/(1-t)$ assume imposta solo sul guadagno, nessun credito per perdita, realizzo a fine anno; con stop
  anticipato e rolling intra-anno l'ipotesi e piu forte (da dichiarare).

## B. Codice

### goal.py
- **OK** `p_terminal_constant`, `x_star_terminal`, `p_terminal_max_constant`, `terminal_quantities_constant`: coincidono con Prop. 1.
- **OK** `p_hit_constant`: formula di Prop. 2, secondo termine in spazio log (`log_ndtr`), corretto; requisito $x>0$ non controllato.
- **OK** `p_ceiling` (usa $|s|$), `martingale_bound`, `three_level` (budget, ordine, soglie $c_A,c_C$ indipendenti da $s$), `frontier_given_loss`: ricalcolati.
- **OK** `digital_call_probability`: verificata la formula $e^{-rT}[N(d_2)-\varphi(d_1)\sqrt T\,\text{skew}\,e^{-m}]$ contro la differenza finita di
  $-\partial C/\partial K$ con smile $\sigma(m)=\sigma_i+\text{skew}\cdot m$ (0,0570949 vs 0,0570949). Segno ($\text{skew}<0$ rende la digitale piu cara), $F/K=e^{-m}$, bisezione sul prezzo e $P(\ln S_T/F\ge m)$ giusti.
  **IMPRECISO**: bisezione su $[-3,3]$ senza controllo di monotonia del prezzo (con skew forte il prezzo puo non essere monotono) ne di convergenza; `price_per_unit` non include `cost`.
- **IMPRECISO** `sharpe_for_ceiling`: per $p<e^{rT}/b$ restituisce $s<0$ (inutile con $|s|$); dovrebbe sollevare errore o restituire 0. `x_star_hit` a $s=0$: massimo non attingibile (v. sopra).

### sim.py
- **ERRORE (latente)** `Policy.lock` ha default `True` e per `kind=="const"` viene letto: `Policy("const", x=1.308)` **si ferma al bersaglio**,
  contro il docstring ("never stops"). Misurato: 0,4212 invece di 0,1837 (forma chiusa 0,182). `x2_2027.py` passa `lock=False` ai const, quindi i risultati attuali non sono toccati, ma e una trappola.
  Fix: default `lock=False` per `const`, oppure `kind=="const"` forza `lock=False`.
- **OK** Ricorsione: $W'=(W-tc)(1+r/P)+N(R-\text{fin}/P)$, $N_{drift}=N(1+R+r/P)$, costo su $|N-N_{drift}|$, fee fissa per ordine, stop netto del costo di uscita,
  liquidazione finale. Con 2016 passi/anno: const 0,1837 vs 0,1820 (SE ~0,004), browne 0,5637 vs 0,5838 (discretizzazione + soglia di rovina, v. sotto).
- **OK** EWMA causale: `sig_hat` usa `var` prima di $R_t$, aggiornato dopo; `tau=(n-t)/P`. Nessun look-ahead. Emivita: $\lambda=1-2^{-1/hl}$ corretto. (`sigma_known` e sigma vera: look-ahead voluto, solo per test.)
- **OK** Banda: se non si scambia $N=N_{drift}$ e il costo e 0; stop e chiusura sono sempre eseguiti. `three_level`: $c_A,c_C$ calcolati con $s=0$ (corretto: indipendenti da $s$) e `_three_level_x` ricostruisce $V(t,y)$ e la vol $\partial_yV/V$ come nel testo (budget iniziale $=1$ verificato).
- **OK** `block_bootstrap_paths`: Sharpe di popolazione esattamente $s$ (verificato 0 e 0,7). *Impreciso minore*: `(pos+1)%m` incolla la fine all'inizio del campione.
- **IMPRECISO** `three_level` in sim non converge alla forma chiusa a passo giornaliero: $P(W\ge b)=0{,}452$ vs 0,507 (252 passi/anno, $q_C=0{,}3$, $h=0{,}5$); $P(W<h)$ = 0,33 vs 0,178 perche i percorsi sul pavimento
  cadono a $h\pm\epsilon$ (coltello). Le simulazioni vanno valutate con soglia sotto il pavimento (come fa x2_2027 con $h_{pol}=0{,}55$, $h_{eval}=0{,}5$) e con un test di convergenza in $P$. `p_below_half` usa l'argomento `h`, non `Policy.h`.
- **IMPRECISO** Pavimento di rovina 0,01 (default) chiude percorsi che a $W\le0{,}01$ avrebbero ancora probabilita minima di risalire: bias $-0{,}0012$ su browne (0,5625 vs 0,5637). Per $r>0$ il lock usa `b_eval`, non $be^{-r\tau}$ (innocuo: $x\to0$ vicino).
  Nessuna logica per $s<0$ (nessuna posizione corta): la sim non testa il $|s|$ del teorema.
- **OK** `hit` non include il valore dopo la liquidazione finale; `p_target` si (netto costi di chiusura). Coerente.

## C. Priorita per la correzione
1. Salti: togliere o riformulare (ERRORE). 2. Default `lock` di `const` (ERRORE latente). 3. Segno di $s$ nella politica e ipotesi di Prop. 3 (completezza, leva illimitata, $b>e^{rT}$).
4. Frase sul timing (solo $\theta$ deterministico). 5. §1.6: dichiarare $\sigma$ e dire che 5-6 punti e un limite. 6. §1.7: $r$ variabile, etichetta IPOTESI. 7. 0,391 -> 0,392; test di convergenza per three_level.
