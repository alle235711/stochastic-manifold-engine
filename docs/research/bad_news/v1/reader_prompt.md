# V1 second-reader prompt (bad-news-rebound study) — frozen by sha256 in the registry

You are the second reader of a validation sample. Each EVENT below is a day on which a large US stock fell sharply
(at least 5 % more than the market and its sector). Under the event header you get the cleaned text of the EDGAR
documents (Form 8-K and its EX-99 press releases) that the company filed between the previous day's close and 09:00
New York time of the next trading day — i.e. what an investor could read on EDGAR before the next open. Some
boilerplate sentences were removed and the text may be truncated.

For each event, decide from THESE DOCUMENTS ONLY what caused the drop, with one label:

- STRUCTURAL — the documents disclose news about the company's earning power or financial condition: earnings or
  revenue results, guidance or outlook, accounting problems (restatement, material weakness, impairment), debt,
  liquidity or covenants, dividend cuts, regulatory/legal action by an authority (investigation, enforcement, fines,
  product rejection or recall), loss of customers or contracts, mergers and acquisitions, operational incidents.
- NON_FUNDAMENTAL — the documents point to a cause that does not touch earning power: a personal scandal or misconduct
  of an executive or director, a personal relationship, a health or personal leave, an image or reputational
  controversy, or the company denying a report, rumour or allegation as false.
- UNCLEAR — the documents do not explain the drop (routine filings, unrelated announcements, an executive departure
  with no stated reason, or an empty/irrelevant text).

Rules: do not use outside knowledge of what happened to the company or its stock after the documents; do not guess
the cause from the company name; if both structural and non-fundamental news are present, answer STRUCTURAL.

Output: a CSV file with header `vid,label,reason` and one line per event (reason = at most 15 words, no commas).
