"""
crypto/mm — C1 market-making replay (simulation only; no order, no key, no private endpoint anywhere).

  events.py     normalised streaming events (Book, Trade, Gap) and the time-ordered merge
  sources.py    streaming readers: recorder files (crypto/record format) and USDⓈ-M bulk bookTicker + trades
  rec_split.py  the PROPOSED frozen split for recorded data (C1_THEORY §6.3) — explicit parameter, never implied
  policies.py   P0 touch, P1 GLFT frozen on dev, P2 GLFT with causal online estimates, null
  simulator.py  event-driven simulator under the strict fill rule, many (policy, latency) agents per pass
  calibrate.py  dev-only estimation (intensities, sigma, bandwidth, depth-conditional markout, tick)
  report.py     report.md + CSV per day and policy, inference (HAC, bootstrap, BH, MDE), registry line
  synthetic.py  a GLFT market with known truth written in the real recorder / bulk formats (tests)
  __main__.py   CLI: python -m crypto.mm calibrate|replay

Maths lives in models/market_making (pure); this package only does I/O and orchestration.
"""
