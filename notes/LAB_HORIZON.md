# Months ahead: rating drift candidates (origin 60-120 days before each event)

## MPO: 32 events, 2,143 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0101 [-0.0167, -0.0037] | 11 of 32 | 2.930 | 0.80 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.918 | 0.80 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0068 [-0.0135, -0.0004] | 13 of 32 | 2.948 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | -0.0014 [-0.0041, +0.0010] | 16 of 32 | 2.932 | 0.79 |
| ... + wander beyond that level | -0.0014 [-0.0041, +0.0010] | 16 of 32 | 2.932 | 0.79 |
| ... + wander + PDGA number | -0.0013 [-0.0049, +0.0023] | 15 of 32 | 2.943 | 0.79 |
| + December drift fit, its pull to the mean | +0.0014 [-0.0001, +0.0031] | 20 of 32 | 2.913 | 0.80 |
| + December drift fit, pull and spread (retired) | +0.0019 [-0.0004, +0.0046] | 18 of 32 | 2.919 | 0.81 |
| + reversion, refitted on play | +0.0002 [-0.0049, +0.0058] | 18 of 32 | 2.934 | 0.80 |
| + reversion + catch-up | +0.0013 [-0.0055, +0.0083] | 23 of 32 | 2.965 | 0.80 |
| + age (where known) | -0.0002 [-0.0042, +0.0031] | 18 of 32 | 2.924 | 0.79 |
| + PDGA number | +0.0001 [-0.0025, +0.0026] | 14 of 32 | 2.935 | 0.80 |
| + the rating's move over the six months before | -0.0002 [-0.0038, +0.0030] | 15 of 32 | 2.922 | 0.80 |
| + reversion + catch-up + PDGA number + age | +0.0050 [-0.0005, +0.0112] | 17 of 32 | 2.951 | 0.80 |
| Stale + spread by rating + wander | +0.0000 [+0.0000, +0.0000] | 1 of 32 | 2.918 | 0.80 |
| + reversion + catch-up + PDGA number + age + wander | +0.0050 [-0.0005, +0.0112] | 17 of 32 | 2.951 | 0.80 |
| + PDGA number + wander | +0.0001 [-0.0025, +0.0026] | 14 of 32 | 2.935 | 0.80 |
| At-event rating (not knowable months ahead) | +0.0177 [+0.0057, +0.0296] | 21 of 32 | 2.865 | 0.80 |
| At-event rating, spread level refitted (the ceiling) | +0.0171 [+0.0039, +0.0295] | 22 of 32 | 2.872 | 0.79 |

## FPO: 30 events, 941 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0391 [-0.0611, -0.0184] | 13 of 30 | 2.249 | 0.78 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.259 | 0.81 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0105 [-0.0192, -0.0012] | 12 of 30 | 2.262 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | +0.0001 [-0.0021, +0.0024] | 14 of 30 | 2.257 | 0.81 |
| ... + wander beyond that level | -0.0002 [-0.0058, +0.0057] | 14 of 30 | 2.251 | 0.83 |
| ... + wander + PDGA number | +0.0164 [-0.0096, +0.0404] | 14 of 30 | 2.398 | 0.82 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 30 | 2.259 | 0.81 |
| + December drift fit, pull and spread (retired) | +0.0020 [-0.0026, +0.0063] | 15 of 30 | 2.257 | 0.82 |
| + reversion, refitted on play | +0.0187 [-0.0030, +0.0399] | 17 of 30 | 2.288 | 0.82 |
| + reversion + catch-up | +0.0270 [+0.0094, +0.0438] | 22 of 30 | 2.400 | 0.81 |
| + age (where known) | -0.0010 [-0.0144, +0.0106] | 17 of 30 | 2.263 | 0.81 |
| + PDGA number | +0.0176 [-0.0089, +0.0414] | 16 of 30 | 2.406 | 0.81 |
| + the rating's move over the six months before | -0.0022 [-0.0145, +0.0103] | 15 of 30 | 2.303 | 0.81 |
| + reversion + catch-up + PDGA number + age | +0.0488 [+0.0197, +0.0765] | 21 of 30 | 2.429 | 0.81 |
| Stale + spread by rating + wander | -0.0003 [-0.0060, +0.0058] | 12 of 30 | 2.250 | 0.83 |
| + reversion + catch-up + PDGA number + age + wander | +0.0488 [+0.0197, +0.0765] | 21 of 30 | 2.429 | 0.81 |
| + PDGA number + wander | +0.0167 [-0.0093, +0.0406] | 14 of 30 | 2.397 | 0.82 |
| At-event rating (not knowable months ahead) | +0.0787 [+0.0598, +0.0983] | 27 of 30 | 2.113 | 0.83 |
| At-event rating, spread level refitted (the ceiling) | +0.0773 [+0.0579, +0.0971] | 27 of 30 | 2.114 | 0.84 |

# Months ahead: rating drift candidates (origin 150-240 days before each event)

## MPO: 24 events, 1,637 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0157 [-0.0348, -0.0028] | 4 of 24 | 3.013 | 0.79 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.976 | 0.79 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0130 [-0.0243, -0.0022] | 10 of 24 | 3.006 | 0.76 |
| Stale + spread by rating, its level refitted for the next event | -0.0023 [-0.0049, +0.0000] | 13 of 24 | 2.984 | 0.79 |
| ... + wander beyond that level | +0.0006 [-0.0087, +0.0103] | 10 of 24 | 2.985 | 0.82 |
| ... + wander + PDGA number | +0.0013 [-0.0094, +0.0126] | 9 of 24 | 2.978 | 0.82 |
| + December drift fit, its pull to the mean | +0.0000 [-0.0043, +0.0046] | 10 of 24 | 2.985 | 0.79 |
| + December drift fit, pull and spread (retired) | +0.0034 [-0.0054, +0.0141] | 11 of 24 | 2.982 | 0.81 |
| + reversion, refitted on play | -0.0129 [-0.0219, -0.0050] | 6 of 24 | 3.025 | 0.78 |
| + reversion + catch-up | -0.0133 [-0.0246, -0.0032] | 5 of 24 | 3.037 | 0.78 |
| + age (where known) | -0.0071 [-0.0218, +0.0065] | 9 of 24 | 3.041 | 0.78 |
| + PDGA number | +0.0003 [-0.0037, +0.0050] | 10 of 24 | 2.986 | 0.79 |
| + the rating's move over the six months before | +0.0049 [+0.0001, +0.0106] | 12 of 24 | 3.013 | 0.80 |
| + reversion + catch-up + PDGA number + age | -0.0133 [-0.0284, -0.0002] | 7 of 24 | 3.050 | 0.78 |
| Stale + spread by rating + wander | +0.0013 [-0.0079, +0.0109] | 10 of 24 | 2.988 | 0.82 |
| + reversion + catch-up + PDGA number + age + wander | -0.0103 [-0.0273, +0.0061] | 7 of 24 | 3.039 | 0.81 |
| + PDGA number + wander | +0.0020 [-0.0084, +0.0129] | 9 of 24 | 2.986 | 0.82 |
| At-event rating (not knowable months ahead) | +0.0177 [+0.0017, +0.0329] | 18 of 24 | 2.874 | 0.80 |
| At-event rating, spread level refitted (the ceiling) | +0.0157 [-0.0021, +0.0314] | 17 of 24 | 2.881 | 0.79 |

## FPO: 18 events, 597 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0380 [-0.0621, -0.0161] | 6 of 18 | 2.702 | 0.77 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.695 | 0.80 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0112 [-0.0216, +0.0005] | 9 of 18 | 2.701 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | -0.0022 [-0.0037, -0.0005] | 4 of 18 | 2.696 | 0.80 |
| ... + wander beyond that level | -0.0009 [-0.0039, +0.0025] | 7 of 18 | 2.701 | 0.80 |
| ... + wander + PDGA number | +0.0126 [-0.0137, +0.0408] | 8 of 18 | 2.702 | 0.79 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 18 | 2.695 | 0.80 |
| + December drift fit, pull and spread (retired) | -0.0013 [-0.0137, +0.0097] | 8 of 18 | 2.709 | 0.83 |
| + reversion, refitted on play | -0.0176 [-0.0541, +0.0211] | 8 of 18 | 2.641 | 0.79 |
| + reversion + catch-up | -0.0145 [-0.0537, +0.0259] | 9 of 18 | 2.578 | 0.79 |
| + age (where known) | -0.0108 [-0.0336, +0.0117] | 8 of 18 | 2.714 | 0.79 |
| + PDGA number | +0.0130 [-0.0133, +0.0404] | 9 of 18 | 2.708 | 0.78 |
| + the rating's move over the six months before | +0.0109 [+0.0047, +0.0181] | 15 of 18 | 2.721 | 0.80 |
| + reversion + catch-up + PDGA number + age | +0.0139 [-0.0262, +0.0572] | 10 of 18 | 2.593 | 0.79 |
| Stale + spread by rating + wander | +0.0009 [-0.0015, +0.0035] | 3 of 18 | 2.701 | 0.80 |
| + reversion + catch-up + PDGA number + age + wander | +0.0137 [-0.0262, +0.0570] | 10 of 18 | 2.594 | 0.79 |
| + PDGA number + wander | +0.0125 [-0.0139, +0.0404] | 8 of 18 | 2.702 | 0.79 |
| At-event rating (not knowable months ahead) | +0.1088 [+0.0792, +0.1368] | 18 of 18 | 2.381 | 0.84 |
| At-event rating, spread level refitted (the ceiling) | +0.1067 [+0.0766, +0.1355] | 18 of 18 | 2.383 | 0.85 |

# Months ahead: rating drift candidates (origin 270-365 days before each event)

## MPO: 23 events, 1,666 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0164 [-0.0353, -0.0040] | 5 of 23 | 2.971 | 0.79 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.936 | 0.80 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0097 [-0.0212, +0.0002] | 13 of 23 | 2.971 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | -0.0009 [-0.0031, +0.0009] | 13 of 23 | 2.945 | 0.80 |
| ... + wander beyond that level | -0.0012 [-0.0089, +0.0069] | 8 of 23 | 2.924 | 0.83 |
| ... + wander + PDGA number | +0.0033 [-0.0056, +0.0116] | 9 of 23 | 2.934 | 0.84 |
| + December drift fit, its pull to the mean | +0.0009 [-0.0088, +0.0111] | 9 of 23 | 2.942 | 0.81 |
| + December drift fit, pull and spread (retired) | +0.0016 [-0.0115, +0.0160] | 10 of 23 | 2.954 | 0.86 |
| + reversion, refitted on play | -0.0143 [-0.0233, -0.0066] | 4 of 23 | 2.930 | 0.79 |
| + reversion + catch-up | -0.0135 [-0.0249, -0.0039] | 8 of 23 | 2.971 | 0.80 |
| + age (where known) | -0.0074 [-0.0176, +0.0026] | 10 of 23 | 2.943 | 0.80 |
| + PDGA number | +0.0051 [-0.0001, +0.0103] | 16 of 23 | 2.919 | 0.80 |
| + the rating's move over the six months before | -0.0005 [-0.0015, +0.0004] | 14 of 23 | 2.946 | 0.80 |
| + reversion + catch-up + PDGA number + age | -0.0129 [-0.0254, -0.0010] | 8 of 23 | 2.948 | 0.80 |
| Stale + spread by rating + wander | -0.0013 [-0.0090, +0.0068] | 8 of 23 | 2.925 | 0.83 |
| + reversion + catch-up + PDGA number + age + wander | -0.0117 [-0.0241, +0.0008] | 7 of 23 | 2.939 | 0.82 |
| + PDGA number + wander | +0.0033 [-0.0056, +0.0114] | 9 of 23 | 2.935 | 0.84 |
| At-event rating (not knowable months ahead) | +0.0310 [+0.0111, +0.0490] | 18 of 23 | 2.733 | 0.81 |
| At-event rating, spread level refitted (the ceiling) | +0.0309 [+0.0100, +0.0491] | 18 of 23 | 2.736 | 0.81 |

## FPO: 22 events, 759 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0718 [-0.0990, -0.0473] | 2 of 22 | 2.500 | 0.74 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.505 | 0.76 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0218 [-0.0328, -0.0120] | 5 of 22 | 2.488 | 0.74 |
| Stale + spread by rating, its level refitted for the next event | -0.0005 [-0.0021, +0.0011] | 7 of 22 | 2.506 | 0.76 |
| ... + wander beyond that level | +0.0027 [-0.0011, +0.0062] | 16 of 22 | 2.513 | 0.78 |
| ... + wander + PDGA number | +0.0609 [+0.0342, +0.0850] | 18 of 22 | 2.592 | 0.80 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 22 | 2.505 | 0.76 |
| + December drift fit, pull and spread (retired) | +0.0115 [-0.0037, +0.0289] | 14 of 22 | 2.479 | 0.84 |
| + reversion, refitted on play | +0.0257 [-0.0050, +0.0535] | 14 of 22 | 2.466 | 0.78 |
| + reversion + catch-up | +0.0386 [+0.0034, +0.0677] | 17 of 22 | 2.574 | 0.78 |
| + age (where known) | +0.0025 [-0.0089, +0.0128] | 11 of 22 | 2.469 | 0.78 |
| + PDGA number | +0.0619 [+0.0356, +0.0854] | 19 of 22 | 2.604 | 0.80 |
| + the rating's move over the six months before | -0.0021 [-0.0034, -0.0009] | 6 of 22 | 2.502 | 0.76 |
| + reversion + catch-up + PDGA number + age | +0.0881 [+0.0517, +0.1239] | 18 of 22 | 2.677 | 0.79 |
| Stale + spread by rating + wander | +0.0020 [-0.0016, +0.0055] | 13 of 22 | 2.511 | 0.78 |
| + reversion + catch-up + PDGA number + age + wander | +0.0881 [+0.0517, +0.1239] | 18 of 22 | 2.677 | 0.79 |
| + PDGA number + wander | +0.0609 [+0.0343, +0.0849] | 18 of 22 | 2.604 | 0.80 |
| At-event rating (not knowable months ahead) | +0.1854 [+0.1546, +0.2191] | 22 of 22 | 2.166 | 0.83 |
| At-event rating, spread level refitted (the ceiling) | +0.1843 [+0.1532, +0.2180] | 22 of 22 | 2.164 | 0.84 |

