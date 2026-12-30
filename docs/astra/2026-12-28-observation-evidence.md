# ASTRA | 28 December 2026 measurement tables

[Session findings and paper results](2026-12-28-live-validation.md)

Read timing cells as **sample count / median / p95 / maximum**, in milliseconds. P95 uses nearest rank. Each stage has its own denominator. A dash means no usable sample. Timestamps are IST. First refers to 67f06d28, second to dc1680f5. Groups use the original decision time, split at 10:11:24.413. The source and timeframe are known. We cannot verify which asset an existing personal tab loaded.

## Decision recording

Cut rows include quiet decisions and startup. Local means the separate WebSocket observer. Processing runs after the scheduled evidence window. The recorder measures acknowledgement after the decision. Clock rows are counted once per lane.

| Index | Build | Lane | Close to decision | Decision to acknowledgement |
| --- | --- | --- | --- | --- |
| NIFTY | First | strict | 52 / 10262 / 10504 / 10547 | 52 / 3 / 25 / 285 |
| NIFTY | First | local | 52 / 10265 / 10649 / 10658 | 52 / 3 / 17 / 28 |
| NIFTY | First | s5 | 52 / 10012 / 10134 / 10228 | 52 / 2 / 6 / 8 |
| NIFTY | Second | strict | 288 / 10265 / 10755 / 11249 | 288 / 5 / 312 / 439 |
| NIFTY | Second | local | 288 / 10268 / 11630 / 12104 | 288 / 7 / 157 / 366 |
| NIFTY | Second | s5 | 229 / 10019 / 10049 / 10373 | 229 / 4 / 12 / 103 |
| SENSEX | First | strict | 52 / 10262 / 10521 / 10611 | 52 / 3 / 219 / 286 |
| SENSEX | First | local | 52 / 10265 / 10585 / 10635 | 52 / 3 / 20 / 257 |
| SENSEX | First | s5 | 1 / 10026 / 10026 / 10026 | 1 / 1 / 1 / 1 |
| SENSEX | Second | strict | 288 / 10264 / 10712 / 11144 | 288 / 6 / 59 / 416 |
| SENSEX | Second | local | 288 / 10268 / 11688 / 13810 | 288 / 5 / 47 / 336 |

## Generated events

Each ID appears once per producer. A candidate can progress through multiple states. Feed and ingest clocks exist for a subset. A WATCH may be intrabar. EARLY is provisional. No S3 shadow or second master winner was available to time. Invalidation includes tick and candle decisions.

| Index | Build | Stage | Producers | Close to decision | Decision to available | Close to available | Feed to ingest | Ingest to available |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NIFTY | First | setup | S1 4, S5 2 | 6 / 10523 / 10572 / 10572 | 6 / 15 / 16 / 16 | 6 / 10538 / 10588 / 10588 | - | - |
| NIFTY | Second | setup | S1 2 | 2 / 10667 / 10667 / 10667 | 2 / 36 / 36 / 36 | 2 / 10703 / 10703 / 10703 | - | - |
| NIFTY | Second | armed | S6 2 | 2 / 11698.5 / 11803 / 11803 | 2 / 177 / 199 / 199 | 2 / 11875.5 / 12002 / 12002 | - | - |
| NIFTY | Second | watch | S1 13, S5 2 | - | 15 / 0 / 1 / 1 | - | 15 / 94 / 109 / 109 | 15 / 4 / 12 / 12 |
| NIFTY | Second | early | S1 52 | 52 / 3098.5 / 3368 / 3391 | 52 / 0 / 1 / 1 | 52 / 3098.5 / 3368 / 3391 | - | 52 / 9 / 23 / 138 |
| NIFTY | Second | invalidated | S1 13, S5 2, S6 2 | 2 / 11681 / 12104 / 12104 | 17 / 0 / 351 / 351 | 2 / 11974.5 / 12340 / 12340 | 1 / 107 / 107 / 107 | 1 / 0 / 0 / 0 |
| NIFTY | Second | signal | S5 1 | 1 / 10011 / 10011 / 10011 | 1 / 4 / 4 / 4 | 1 / 10015 / 10015 / 10015 | - | - |
| SENSEX | Second | setup | S1 6 | 6 / 13244 / 13576 / 13576 | 6 / 55 / 67 / 67 | 6 / 13277 / 13631 / 13631 | - | - |

## Chart coverage

Each pane cell is **direct receipt count / first eligible frame count**. All personal samples are from the 5m chart. The independent 1m monitor switches to an exact option. An option can mount after a shared page receipt, so a frame does not require a second pane receipt. A zero is unmeasured. It cannot establish a missed call. Opening-range TEST markers were checked separately.

| Index | Build | Stage | Events | Personal index | Personal option | Monitor index | Monitor option |
| --- | --- | --- | --- | --- | --- | --- | --- |
| NIFTY | First | setup | 6 | 2 / 2 | 1 / 1 | 6 / 6 | 1 / 0 |
| NIFTY | Second | setup | 2 | 2 / 0 | 0 / 0 | 2 / 2 | 0 / 1 |
| NIFTY | Second | armed | 2 | 2 / 0 | 0 / 0 | 2 / 2 | 1 / 2 |
| NIFTY | Second | watch | 15 | 15 / 2 | 0 / 0 | 15 / 15 | 13 / 15 |
| NIFTY | Second | early | 52 | 52 / 12 | 0 / 0 | 52 / 52 | 52 / 52 |
| NIFTY | Second | invalidated | 17 | 16 / 2 | 0 / 0 | 16 / 16 | 16 / 15 |
| NIFTY | Second | signal | 1 | 1 / 1 | 0 / 0 | 1 / 1 | 1 / 1 |
| SENSEX | Second | setup | 6 | 0 / 0 | 0 / 0 | 6 / 6 | 0 / 3 |

## Browser timing

Warm means the pane was visible by decision time. Cold means opened, changed or made visible afterward. First frame uses the earliest valid sample per event and pane. A badge comes from a canvas draw. Native denotes an estimated in-viewport frame for an arrow. Neither measures physical screen presentation. Direct receipts below include events without a frame. Matched receipt series use only framed events, including shared page arrivals.

| Index | Build | Pane | Stage | Available to direct receipt |
| --- | --- | --- | --- | --- |
| NIFTY | First | chart/index | setup | 2 / 268 / 268 / 268 |
| NIFTY | First | chart/option | setup | 1 / 268 / 268 / 268 |
| NIFTY | First | monitor/index | setup | 6 / 60 / 275 / 275 |
| NIFTY | First | monitor/option | setup | 1 / 36 / 36 / 36 |
| NIFTY | Second | chart/index | setup | 2 / 51 / 51 / 51 |
| NIFTY | Second | monitor/index | setup | 2 / 55 / 55 / 55 |
| NIFTY | Second | chart/index | armed | 2 / 426 / 481 / 481 |
| NIFTY | Second | monitor/index | armed | 2 / 415 / 465 / 465 |
| NIFTY | Second | monitor/option | armed | 1 / 465 / 465 / 465 |
| NIFTY | Second | chart/index | watch | 15 / 24 / 44 / 44 |
| NIFTY | Second | monitor/index | watch | 15 / 21 / 44 / 44 |
| NIFTY | Second | monitor/option | watch | 13 / 25 / 44 / 44 |
| NIFTY | Second | chart/index | early | 52 / 94 / 276 / 462 |
| NIFTY | Second | monitor/index | early | 52 / 93 / 274 / 479 |
| NIFTY | Second | monitor/option | early | 52 / 93 / 274 / 479 |
| NIFTY | Second | chart/index | invalidated | 16 / 20.5 / 705 / 705 |
| NIFTY | Second | monitor/index | invalidated | 16 / 21 / 652 / 652 |
| NIFTY | Second | monitor/option | invalidated | 16 / 21 / 652 / 652 |
| NIFTY | Second | chart/index | signal | 1 / 602 / 602 / 602 |
| NIFTY | Second | monitor/index | signal | 1 / 608 / 608 / 608 |
| NIFTY | Second | monitor/option | signal | 1 / 608 / 608 / 608 |
| SENSEX | Second | monitor/index | setup | 6 / 53 / 58 / 58 |

### NIFTY frames

| Build | Pane | Stage | Frame | Available to matched receipt | Receipt to frame | Decision to frame | Close to frame |
| --- | --- | --- | --- | --- | --- | --- | --- |
| First | chart/index | setup | native warm | 2 / 268 / 268 / 268 | 2 / 13 / 13 / 13 | 2 / 282 / 282 / 282 | 2 / 10310 / 10310 / 10310 |
| First | chart/option | setup | native warm | 1 / 268 / 268 / 268 | 1 / 14 / 14 / 14 | 1 / 283 / 283 / 283 | 1 / 10311 / 10311 / 10311 |
| First | monitor/index | setup | native warm | 6 / 60 / 275 / 275 | 6 / 10 / 28 / 28 | 6 / 103 / 286 / 286 | 6 / 10626 / 10629 / 10629 |
| Second | monitor/index | setup | native warm | 2 / 55 / 55 / 55 | 2 / 16 / 16 / 16 | 2 / 107 / 107 / 107 | 2 / 10774 / 10774 / 10774 |
| Second | monitor/option | setup | native cold | 1 / 55 / 55 / 55 | 1 / 48 / 48 / 48 | 1 / 139 / 139 / 139 | 1 / 10806 / 10806 / 10806 |
| Second | monitor/index | armed | native warm | 2 / 415 / 465 / 465 | 2 / 27.5 / 49 / 49 | 2 / 619.5 / 670 / 670 | 2 / 12318 / 12473 / 12473 |
| Second | monitor/option | armed | native warm | 1 / 465 / 465 / 465 | 1 / 8 / 8 / 8 | 1 / 672 / 672 / 672 | 1 / 12475 / 12475 / 12475 |
| Second | monitor/option | armed | native cold | 1 / 365 / 365 / 365 | 1 / 95 / 95 / 95 | 1 / 615 / 615 / 615 | 1 / 12209 / 12209 / 12209 |
| Second | chart/index | watch | badge warm | 2 / 22.5 / 26 / 26 | 2 / 43.5 / 44 / 44 | 2 / 66 / 69 / 69 | - |
| Second | monitor/index | watch | badge warm | 15 / 21 / 44 / 44 | 15 / 37 / 49 / 49 | 15 / 63 / 83 / 83 | - |
| Second | monitor/option | watch | badge warm | 13 / 25 / 44 / 44 | 13 / 40 / 53 / 53 | 13 / 67 / 85 / 85 | - |
| Second | monitor/option | watch | badge cold | 2 / 11 / 19 / 19 | 2 / 106.5 / 130 / 130 | 2 / 117.5 / 149 / 149 | - |
| Second | chart/index | early | badge warm | 12 / 87 / 223 / 223 | 12 / 7 / 52959 / 52959 | 12 / 103 / 53019 / 53019 | 12 / 3237 / 56110 / 56110 |
| Second | monitor/index | early | badge warm | 52 / 93 / 274 / 479 | 52 / 6 / 18 / 24 | 52 / 99.5 / 295 / 487 | 52 / 3202.5 / 3469 / 3878 |
| Second | monitor/option | early | badge warm | 52 / 93 / 274 / 479 | 52 / 8 / 23 / 1319 | 52 / 101 / 297 / 1798 | 52 / 3204.5 / 3469 / 5189 |
| Second | chart/index | invalidated | badge warm | 2 / 5 / 5 / 5 | 2 / 52719.5 / 105383 / 105383 | 2 / 52724.5 / 105388 / 105388 | - |
| Second | monitor/index | invalidated | badge warm | 14 / 18.5 / 52 / 52 | 14 / 70.5 / 290 / 290 | 14 / 107.5 / 309 / 309 | - |
| Second | monitor/index | invalidated | native warm | 2 / 413.5 / 652 / 652 | 2 / 7 / 9 / 9 | 2 / 714 / 893 / 893 | 2 / 12395 / 12997 / 12997 |
| Second | monitor/option | invalidated | badge warm | 13 / 19 / 52 / 52 | 13 / 74 / 291 / 291 | 13 / 118 / 310 / 310 | - |
| Second | monitor/option | invalidated | native warm | 2 / 413.5 / 652 / 652 | 2 / 9 / 11 / 11 | 2 / 716 / 895 / 895 | 2 / 12397 / 12999 / 12999 |
| Second | chart/index | signal | native warm | 1 / 602 / 602 / 602 | 1 / 165496 / 165496 / 165496 | 1 / 166102 / 166102 / 166102 | 1 / 176113 / 176113 / 176113 |
| Second | monitor/index | signal | native warm | 1 / 608 / 608 / 608 | 1 / 110 / 110 / 110 | 1 / 722 / 722 / 722 | 1 / 10733 / 10733 / 10733 |
| Second | monitor/option | signal | native warm | 1 / 608 / 608 / 608 | 1 / 111 / 111 / 111 | 1 / 723 / 723 / 723 | 1 / 10734 / 10734 / 10734 |

### SENSEX frames

| Build | Pane | Stage | Frame | Available to matched receipt | Receipt to frame | Decision to frame | Close to frame |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Second | monitor/index | setup | native warm | 6 / 53 / 58 / 58 | 6 / 24 / 28 / 28 | 6 / 116 / 141 / 141 | 6 / 13358 / 13692 / 13692 |
| Second | monitor/option | setup | native cold | 3 / 53 / 58 / 58 | 3 / 77 / 105 / 105 | 3 / 190 / 222 / 222 | 3 / 13401 / 13766 / 13766 |

## Shadow Flow

One ID per matching setup, armed, watch, early, shadow or signal. The recorded IDs, clocks, strategy, mode and contract fields matched the latency producers. All chain rows used a signed prior delta and were received by decision time. Invalidation is excluded by design. No shadow candidate appeared. Measurements do not create a vote or an order.

| Index | Build | Stage | Premium observations | Outpaced | Book observations | Both lots | Bid held | Opposite faded | Depth available | Master |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NIFTY | First | setup | 6 | 1 | 0 | 0 | 0 | 0 | 0 | 0 |
| NIFTY | Second | setup | 2 | 0 | 2 | 2 | 1 | 1 | 2 | 0 |
| NIFTY | Second | armed | 2 | 1 | 2 | 2 | 0 | 1 | 2 | 0 |
| NIFTY | Second | watch | 15 | 7 | 15 | 15 | 5 | 10 | 15 | 0 |
| NIFTY | Second | early | 52 | 15 | 52 | 52 | 10 | 24 | 52 | 0 |
| NIFTY | Second | signal | 1 | 1 | 1 | 1 | 0 | 1 | 1 | 1 |
| SENSEX | Second | setup | 6 | 1 | 6 | 6 | 2 | 3 | 6 | 0 |

Outpaced means premium growth exceeded both the prior signed delta times the spot move and 1% of the earlier premium. Excess below is the difference from the delta estimate in rupees per unit. These are snapshot changes. Quote ages, worker delay and spreads show count, median, p95 and maximum. The last table gives medians. Queue imbalance does not establish which party initiated a trade.

| Index | Build | Stage | Chain age ms | Book age ms | Spread bp | Availability to shadow result ms |
| --- | --- | --- | --- | --- | --- | --- |
| NIFTY | First | setup | 6 / 25434 / 25494 / 25494 | - | - | 6 / 3692.5 / 5400 / 5400 |
| NIFTY | Second | setup | 2 / 25558 / 25558 / 25558 | 2 / 435 / 435 / 435 | 2 / 29.77 / 32.92 / 32.92 | 2 / 5243.5 / 5246 / 5246 |
| NIFTY | Second | armed | 2 / 26608 / 26717 / 26717 | 2 / 619.5 / 874 / 874 | 2 / 12.495 / 15.74 / 15.74 | 2 / 2938 / 3684 / 3684 |
| NIFTY | Second | watch | 15 / 26458 / 55570 / 55570 | 15 / 99 / 713 / 713 | 15 / 21.56 / 29.27 / 29.27 | 15 / 3502 / 4793 / 4793 |
| NIFTY | Second | early | 52 / 18008.5 / 18277 / 18302 | 52 / 573.5 / 1060 / 1080 | 52 / 24.285 / 28.4 / 78.63 | 52 / 3979 / 5087 / 5363 |
| NIFTY | Second | signal | 1 / 24923 / 24923 / 24923 | 1 / 881 / 881 / 881 | 1 / 23.12 / 23.12 / 23.12 | 1 / 1725 / 1725 / 1725 |
| SENSEX | Second | setup | 6 / 27983 / 28280 / 28280 | 6 / 849 / 929 / 929 | 6 / 25.19 / 28.68 / 28.68 | 6 / 2716 / 2788 / 2788 |

| Index | Build | Stage | Prior delta | Spot pts | Premium INR | Implied INR | Excess INR | Queue | Opposite queue | Depth |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NIFTY | First | setup | 0.0701 | -3.75 | -0.675 | -0.29062 | 0.76255 | - | - | - |
| NIFTY | Second | setup | 0.132 | -2.9 | -1.3 | -0.3828 | -0.9172 | -0.0646 | -0.0646 | 0.0366 |
| NIFTY | Second | armed | -0.4078 | 2.475 | 1.3 | -0.99792 | 2.29792 | -0.03765 | 0.07195 | 0.2172 |
| NIFTY | Second | watch | 0.6778 | 4.25 | 4.55 | 2.88065 | 1.66935 | 0.0392 | -0.0415 | -0.0692 |
| NIFTY | Second | early | 0.68885 | -0.975 | -0.55 | -0.64881 | -0.28536 | 0 | -0.0113 | 0.01675 |
| NIFTY | Second | signal | 0.5555 | 12.1 | 11.05 | 6.72155 | 4.32845 | 0.0594 | -0.1212 | -0.3484 |
| SENSEX | Second | setup | 0.08545 | 4.81 | -3.325 | 0.26414 | -2.20858 | -0.0018 | -0.0018 | 0.0127 |

## Raw input coverage

Each series has 344 expected minutes ending 09:16 through 14:59. Each source is counted separately. A document may contain a gap. A recovered minute can help only a later decision. Separate zero-volume futures receipts must be explicitly flat. The two baskets share cash keys. Do not sum them as unique stocks.

| Index | Feed | Documents | Spot | Traded future | Flat future | Cash 1 | Cash 2 | Cash 3 | Cash 4 | Cash 5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| NIFTY | REST | 303 | 303 | 217 | 0 | 303 | 292 | 280 | 280 | 293 |
| NIFTY | WS | 344 | 344 | 298 | 0 | 322 | 321 | 324 | 321 | 322 |
| SENSEX | REST | 303 | 303 | 19 | 5 | 303 | 292 | 280 | 280 | 293 |
| SENSEX | WS | 344 | 344 | 31 | 0 | 322 | 321 | 324 | 321 | 322 |

## Signal eligibility and rejection counts

The 10:11:39 checkpoint covers the last decision made at 10:11 on the first build. The next 10:12 decision belongs to the second build. Strict and local are alternative assessments of the same market. A dash means no due decision. The S5 reference is part of its watch count. The one confirmed signal is listed separately in the event tables.

| Index | Strategy | Lane | Checks | Data gaps | First build reasons | Second build reasons |
| --- | --- | --- | --- | --- | --- | --- |
| NIFTY | S1 | strict | 63 | 63 | missing futures prefix 7, missing timed delta 2 | missing futures prefix 54 |
| NIFTY | S1 | local | 63 | 12 | missing futures prefix 5, no expansion 1, pair warmup 3 | delta out of band 3, missing futures prefix 7, no directional confirmation 1, no expansion 40, pair warmup 3 |
| NIFTY | S2 | strict | 57 | 57 | missing futures prefix 6 | missing futures prefix 51 |
| NIFTY | S2 | local | 57 | 15 | missing futures prefix 5, volume warmup 1 | incomplete rank snapshot 4, missing futures prefix 6, no reclaim 32, volume warmup 9 |
| NIFTY | S3 | strict | 60 | 0 | - | not expiry day 60 |
| NIFTY | S4 | strict | 50 | 0 | - | not expiry day 50 |
| NIFTY | S4 | local | 50 | 0 | - | not expiry day 50 |
| NIFTY | S5 | strict | 280 | 0 | reference frozen 1, watching 51 | watching 227 |
| NIFTY | S6 | strict | 54 | 54 | missing futures prefix 6 | missing futures prefix 48 |
| NIFTY | S6 | local | 54 | 9 | missing futures prefix 5, six bar warmup 1 | armed 2, arm expired 2, missing futures prefix 4, no divergence 38, wait snapback 2 |
| SENSEX | S1 | strict | 63 | 63 | missing futures prefix 9 | missing futures prefix 54 |
| SENSEX | S1 | local | 63 | 56 | conflicting future window 9 | missing futures prefix 47, no expansion 2, pair warmup 5 |
| SENSEX | S2 | strict | 57 | 57 | missing futures prefix 6 | missing futures prefix 51 |
| SENSEX | S2 | local | 57 | 50 | conflicting future window 6 | first cycle morning 2, missing futures prefix 44, no reclaim 4, outside top three 1 |
| SENSEX | S3 | strict | 60 | 0 | - | not expiry day 60 |
| SENSEX | S4 | strict | 50 | 0 | - | not expiry day 50 |
| SENSEX | S4 | local | 50 | 0 | - | not expiry day 50 |
| SENSEX | S5 | strict | 1 | 1 | missing previous bar 1 | - |
| SENSEX | S6 | strict | 54 | 54 | missing futures prefix 6 | missing futures prefix 48 |
| SENSEX | S6 | local | 54 | 54 | conflicting future window 6 | missing futures prefix 41, missing member prefix 7 |

Sources include the 15:53 IST master, latency and forward checkpoints, local latency and Flow collections for this date and both release records. Recalculation reproduced every count and timing distribution in both per-index latency summaries. All 539 pre-switch fingerprints across the strategy journals, manifests and TEST records matched the post-switch release and final retained prefixes. No ticks, credentials or raw option paths are included.
