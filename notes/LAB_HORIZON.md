# Months ahead: rating drift candidates (origin 60-120 days before each event)

## MPO: 32 events, 2,143 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0032 [-0.0115, +0.0054] | 10 of 32 | 2.930 | 0.80 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.948 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | +0.0054 [+0.0004, +0.0105] | 18 of 32 | 2.932 | 0.79 |
| ... + wander beyond that level | +0.0054 [+0.0002, +0.0109] | 18 of 32 | 2.932 | 0.79 |
| ... + wander + PDGA number | +0.0056 [+0.0004, +0.0109] | 17 of 32 | 2.943 | 0.79 |
| + December drift fit, its pull to the mean | +0.0018 [+0.0001, +0.0037] | 20 of 32 | 2.934 | 0.77 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0066 [+0.0032, +0.0102] | 22 of 32 | 2.917 | 0.79 |
| + reversion, refitted on play | -0.0001 [-0.0060, +0.0060] | 17 of 32 | 2.925 | 0.77 |
| + reversion + catch-up | +0.0012 [-0.0065, +0.0091] | 22 of 32 | 2.960 | 0.77 |
| + age (where known) | -0.0007 [-0.0055, +0.0031] | 17 of 32 | 2.980 | 0.77 |
| + PDGA number | -0.0003 [-0.0035, +0.0026] | 14 of 32 | 2.954 | 0.77 |
| + the rating's move over the six months before | -0.0005 [-0.0045, +0.0031] | 16 of 32 | 2.965 | 0.77 |
| + reversion + catch-up + PDGA number + age | +0.0055 [-0.0010, +0.0127] | 16 of 32 | 2.972 | 0.77 |
| Stale + spread by rating + wander | +0.0045 [+0.0004, +0.0095] | 15 of 32 | 2.922 | 0.79 |
| + reversion + catch-up + PDGA number + age + wander | +0.0091 [+0.0014, +0.0177] | 17 of 32 | 2.956 | 0.78 |
| + PDGA number + wander | +0.0049 [+0.0003, +0.0095] | 18 of 32 | 2.941 | 0.79 |
| At-event rating (not knowable months ahead) | +0.0200 [+0.0067, +0.0335] | 21 of 32 | 2.883 | 0.78 |
| At-event rating, spread level refitted (the ceiling) | +0.0239 [+0.0099, +0.0379] | 21 of 32 | 2.872 | 0.79 |

## FPO: 30 events, 941 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0285 [-0.0440, -0.0139] | 9 of 30 | 2.249 | 0.78 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.262 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | +0.0107 [-0.0003, +0.0212] | 18 of 30 | 2.257 | 0.81 |
| ... + wander beyond that level | +0.0103 [-0.0045, +0.0244] | 18 of 30 | 2.251 | 0.83 |
| ... + wander + PDGA number | +0.0269 [-0.0033, +0.0581] | 19 of 30 | 2.398 | 0.82 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 30 | 2.262 | 0.78 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0086 [+0.0026, +0.0146] | 19 of 30 | 2.256 | 0.80 |
| + reversion, refitted on play | +0.0220 [-0.0018, +0.0457] | 17 of 30 | 2.276 | 0.79 |
| + reversion + catch-up | +0.0315 [+0.0104, +0.0511] | 22 of 30 | 2.400 | 0.78 |
| + age (where known) | -0.0009 [-0.0161, +0.0128] | 17 of 30 | 2.281 | 0.78 |
| + PDGA number | +0.0201 [-0.0107, +0.0502] | 16 of 30 | 2.415 | 0.78 |
| + the rating's move over the six months before | -0.0026 [-0.0164, +0.0122] | 15 of 30 | 2.309 | 0.78 |
| + reversion + catch-up + PDGA number + age | +0.0562 [+0.0226, +0.0883] | 21 of 30 | 2.422 | 0.78 |
| Stale + spread by rating + wander | +0.0093 [-0.0043, +0.0228] | 18 of 30 | 2.249 | 0.83 |
| + reversion + catch-up + PDGA number + age + wander | +0.0583 [+0.0261, +0.0914] | 20 of 30 | 2.422 | 0.80 |
| + PDGA number + wander | +0.0273 [-0.0053, +0.0578] | 18 of 30 | 2.389 | 0.82 |
| At-event rating (not knowable months ahead) | +0.0895 [+0.0679, +0.1109] | 27 of 30 | 2.116 | 0.81 |
| At-event rating, spread level refitted (the ceiling) | +0.0878 [+0.0609, +0.1141] | 25 of 30 | 2.114 | 0.84 |

# Months ahead: rating drift candidates (origin 150-240 days before each event)

## MPO: 24 events, 1,637 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0027 [-0.0155, +0.0097] | 9 of 24 | 3.013 | 0.79 |
| Stale + spread by rating (shipped: the reference) | — | — | 3.006 | 0.76 |
| Stale + spread by rating, its level refitted for the next event | +0.0107 [+0.0017, +0.0206] | 15 of 24 | 2.984 | 0.79 |
| ... + wander beyond that level | +0.0136 [-0.0061, +0.0351] | 13 of 24 | 2.985 | 0.82 |
| ... + wander + PDGA number | +0.0143 [-0.0058, +0.0358] | 11 of 24 | 2.978 | 0.82 |
| + December drift fit, its pull to the mean | +0.0005 [-0.0045, +0.0057] | 12 of 24 | 2.981 | 0.76 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0135 [+0.0025, +0.0263] | 16 of 24 | 2.983 | 0.79 |
| + reversion, refitted on play | -0.0156 [-0.0260, -0.0068] | 6 of 24 | 3.079 | 0.75 |
| + reversion + catch-up | -0.0160 [-0.0286, -0.0047] | 5 of 24 | 3.078 | 0.75 |
| + age (where known) | -0.0089 [-0.0249, +0.0061] | 9 of 24 | 3.073 | 0.75 |
| + PDGA number | -0.0004 [-0.0053, +0.0047] | 10 of 24 | 3.003 | 0.76 |
| + the rating's move over the six months before | +0.0050 [-0.0006, +0.0112] | 12 of 24 | 3.032 | 0.76 |
| + reversion + catch-up + PDGA number + age | -0.0161 [-0.0316, -0.0016] | 7 of 24 | 3.089 | 0.75 |
| Stale + spread by rating + wander | +0.0131 [-0.0059, +0.0340] | 11 of 24 | 2.972 | 0.82 |
| + reversion + catch-up + PDGA number + age + wander | +0.0015 [-0.0221, +0.0244] | 9 of 24 | 3.039 | 0.80 |
| + PDGA number + wander | +0.0136 [-0.0074, +0.0349] | 10 of 24 | 2.974 | 0.82 |
| At-event rating (not knowable months ahead) | +0.0199 [+0.0008, +0.0386] | 18 of 24 | 2.894 | 0.77 |
| At-event rating, spread level refitted (the ceiling) | +0.0287 [+0.0108, +0.0482] | 18 of 24 | 2.881 | 0.79 |

## FPO: 18 events, 597 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0268 [-0.0443, -0.0119] | 5 of 18 | 2.702 | 0.77 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.701 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | +0.0090 [-0.0029, +0.0195] | 9 of 18 | 2.696 | 0.80 |
| ... + wander beyond that level | +0.0103 [-0.0028, +0.0218] | 9 of 18 | 2.701 | 0.80 |
| ... + wander + PDGA number | +0.0239 [-0.0128, +0.0574] | 8 of 18 | 2.702 | 0.79 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 18 | 2.701 | 0.78 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0114 [-0.0039, +0.0247] | 9 of 18 | 2.702 | 0.81 |
| + reversion, refitted on play | -0.0210 [-0.0610, +0.0230] | 8 of 18 | 2.638 | 0.76 |
| + reversion + catch-up | -0.0176 [-0.0626, +0.0281] | 9 of 18 | 2.560 | 0.76 |
| + age (where known) | -0.0131 [-0.0372, +0.0110] | 8 of 18 | 2.720 | 0.76 |
| + PDGA number | +0.0137 [-0.0178, +0.0435] | 9 of 18 | 2.739 | 0.76 |
| + the rating's move over the six months before | +0.0116 [+0.0044, +0.0199] | 14 of 18 | 2.722 | 0.77 |
| + reversion + catch-up + PDGA number + age | +0.0146 [-0.0331, +0.0628] | 10 of 18 | 2.598 | 0.75 |
| Stale + spread by rating + wander | +0.0095 [-0.0014, +0.0195] | 9 of 18 | 2.717 | 0.80 |
| + reversion + catch-up + PDGA number + age + wander | +0.0168 [-0.0324, +0.0663] | 10 of 18 | 2.604 | 0.76 |
| + PDGA number + wander | +0.0235 [-0.0087, +0.0542] | 8 of 18 | 2.696 | 0.78 |
| At-event rating (not knowable months ahead) | +0.1234 [+0.0893, +0.1560] | 18 of 18 | 2.384 | 0.80 |
| At-event rating, spread level refitted (the ceiling) | +0.1179 [+0.0795, +0.1537] | 17 of 18 | 2.383 | 0.85 |

# Months ahead: rating drift candidates (origin 270-365 days before each event)

## MPO: 23 events, 1,666 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0067 [-0.0195, +0.0049] | 9 of 23 | 2.971 | 0.79 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.971 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | +0.0088 [+0.0000, +0.0186] | 11 of 23 | 2.945 | 0.80 |
| ... + wander beyond that level | +0.0085 [-0.0082, +0.0269] | 9 of 23 | 2.924 | 0.83 |
| ... + wander + PDGA number | +0.0130 [-0.0046, +0.0311] | 9 of 23 | 2.934 | 0.84 |
| + December drift fit, its pull to the mean | +0.0016 [-0.0090, +0.0131] | 9 of 23 | 2.925 | 0.77 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0158 [-0.0013, +0.0339] | 13 of 23 | 2.930 | 0.82 |
| + reversion, refitted on play | -0.0173 [-0.0290, -0.0087] | 4 of 23 | 2.977 | 0.76 |
| + reversion + catch-up | -0.0164 [-0.0295, -0.0054] | 6 of 23 | 3.040 | 0.77 |
| + age (where known) | -0.0093 [-0.0214, +0.0017] | 10 of 23 | 2.985 | 0.76 |
| + PDGA number | +0.0048 [-0.0010, +0.0110] | 14 of 23 | 2.974 | 0.76 |
| + the rating's move over the six months before | -0.0014 [-0.0027, -0.0005] | 9 of 23 | 2.985 | 0.77 |
| + reversion + catch-up + PDGA number + age | -0.0158 [-0.0292, -0.0019] | 7 of 23 | 3.035 | 0.76 |
| Stale + spread by rating + wander | +0.0083 [-0.0091, +0.0271] | 9 of 23 | 2.925 | 0.84 |
| + reversion + catch-up + PDGA number + age + wander | -0.0015 [-0.0217, +0.0189] | 6 of 23 | 2.922 | 0.82 |
| + PDGA number + wander | +0.0129 [-0.0056, +0.0310] | 8 of 23 | 2.927 | 0.84 |
| At-event rating (not knowable months ahead) | +0.0349 [+0.0128, +0.0563] | 18 of 23 | 2.726 | 0.78 |
| At-event rating, spread level refitted (the ceiling) | +0.0406 [+0.0215, +0.0596] | 19 of 23 | 2.736 | 0.81 |

## FPO: 22 events, 759 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0500 [-0.0679, -0.0321] | 3 of 22 | 2.500 | 0.74 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.488 | 0.74 |
| Stale + spread by rating, its level refitted for the next event | +0.0212 [+0.0104, +0.0309] | 17 of 22 | 2.506 | 0.76 |
| ... + wander beyond that level | +0.0245 [+0.0110, +0.0380] | 17 of 22 | 2.513 | 0.78 |
| ... + wander + PDGA number | +0.0827 [+0.0499, +0.1140] | 18 of 22 | 2.592 | 0.80 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 22 | 2.488 | 0.74 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0343 [+0.0140, +0.0553] | 16 of 22 | 2.483 | 0.81 |
| + reversion, refitted on play | +0.0283 [-0.0047, +0.0584] | 14 of 22 | 2.473 | 0.75 |
| + reversion + catch-up | +0.0429 [+0.0032, +0.0767] | 17 of 22 | 2.579 | 0.76 |
| + age (where known) | +0.0014 [-0.0118, +0.0136] | 10 of 22 | 2.449 | 0.74 |
| + PDGA number | +0.0693 [+0.0379, +0.0954] | 18 of 22 | 2.683 | 0.76 |
| + the rating's move over the six months before | -0.0038 [-0.0053, -0.0023] | 3 of 22 | 2.497 | 0.73 |
| + reversion + catch-up + PDGA number + age | +0.0994 [+0.0601, +0.1372] | 18 of 22 | 2.722 | 0.76 |
| Stale + spread by rating + wander | +0.0193 [+0.0060, +0.0332] | 14 of 22 | 2.508 | 0.78 |
| + reversion + catch-up + PDGA number + age + wander | +0.1000 [+0.0582, +0.1397] | 18 of 22 | 2.722 | 0.77 |
| + PDGA number + wander | +0.0804 [+0.0512, +0.1082] | 19 of 22 | 2.683 | 0.80 |
| At-event rating (not knowable months ahead) | +0.2106 [+0.1740, +0.2494] | 22 of 22 | 2.153 | 0.79 |
| At-event rating, spread level refitted (the ceiling) | +0.2061 [+0.1665, +0.2470] | 22 of 22 | 2.164 | 0.84 |

