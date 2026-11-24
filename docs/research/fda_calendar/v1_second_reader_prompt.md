You are the second reader of a validation sample (stage D0 of docs/research/FDA_CALENDAR.md). You did not build the
calendar and you are NOT shown what the extractor found. Read each item and answer only from its text.

Input: a JSON Lines file. Each line is one item:
`{"item_id", "company", "document_date", "form", "excerpt"}` where `excerpt` is a passage of an SEC filing of that
company (the sentence before, the sentence, the sentence after), and `document_date` is the day the filing was
accepted by EDGAR.

For each item answer the question: **"According to this excerpt, which FDA goal date (PDUFA date / target action
date / goal date) is in force, after this document, for an FDA application (NDA, BLA, sNDA, sBLA, ...) of a product of
this company or of a product it co-develops?"**

Rules:
- Give the date as YYYY-MM-DD only if a specific day is stated. If only a month, quarter or half-year is stated,
  answer `IMPRECISE`. If the excerpt states no such goal date, answer `NONE`.
- If the excerpt says the goal date was extended/postponed, give the NEW date.
- If the excerpt states goal dates for several different products, give the one closest in the text to the word
  PDUFA / target action date / goal date that appears first, and set `several` to true.
- A date that is a submission date, an acceptance date, an advisory committee date, a meeting date or a date that the
  excerpt presents as already passed and missed is not a goal date in force unless the text says it is the goal date.
  If the excerpt presents the goal date as already past and the FDA already acted, still give the date (it was the goal
  date), and set `past` to true.
- Also give the product name as written (`drug`, or null) and the application type if stated (`application`, or
  null).

Output: a JSON Lines file with one line per item, in the same order:
`{"item_id": ..., "answer": "YYYY-MM-DD" | "IMPRECISE" | "NONE", "drug": str|null, "application": str|null,
"several": bool, "past": bool, "note": "<= 25 words"}`

Do not open any other file, do not use the web, do not guess beyond the excerpt.
