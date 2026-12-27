# Months ahead: rating drift candidates (origin 60-120 days before each event)

## MPO: 32 events, 2,143 player-events with an origin

| candidate | log score gain [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread | — | — | 2.930 | 0.80 |
| Stale + spread by rating (shipped) | +0.0032 [-0.0055, +0.0114] | 22 of 32 | 2.948 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | +0.0086 [+0.0018, +0.0156] | 23 of 32 | 2.932 | 0.79 |
| ... + wander beyond that level | +0.0086 [+0.0023, +0.0154] | 23 of 32 | 2.932 | 0.79 |
| ... + wander + PDGA number | +0.0088 [+0.0017, +0.0162] | 22 of 32 | 2.943 | 0.79 |
| + December drift fit, its pull to the mean | +0.0050 [-0.0046, +0.0140] | 22 of 32 | 2.934 | 0.77 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0098 [+0.0019, +0.0178] | 22 of 32 | 2.917 | 0.79 |
| + reversion, refitted on play | +0.0031 [-0.0086, +0.0141] | 21 of 32 | 2.925 | 0.77 |
| + reversion + catch-up | +0.0044 [-0.0070, +0.0159] | 20 of 32 | 2.960 | 0.77 |
| + age (where known) | +0.0025 [-0.0080, +0.0114] | 18 of 32 | 2.980 | 0.77 |
| + PDGA number | +0.0029 [-0.0074, +0.0123] | 23 of 32 | 2.954 | 0.77 |
| + the rating's move over the six months before | +0.0027 [-0.0062, +0.0110] | 18 of 32 | 2.965 | 0.77 |
| + reversion + catch-up + PDGA number + age | +0.0087 [-0.0036, +0.0199] | 20 of 32 | 2.972 | 0.77 |
| Stale + spread by rating + wander | +0.0078 [+0.0017, +0.0140] | 22 of 32 | 2.922 | 0.79 |
| + reversion + catch-up + PDGA number + age + wander | +0.0123 [+0.0019, +0.0226] | 19 of 32 | 2.956 | 0.78 |
| + PDGA number + wander | +0.0081 [+0.0011, +0.0151] | 22 of 32 | 2.941 | 0.79 |
| At-event rating (not knowable months ahead) | +0.0232 [+0.0062, +0.0394] | 23 of 32 | 2.883 | 0.78 |
| At-event rating, spread level refitted (the ceiling) | +0.0271 [+0.0114, +0.0425] | 23 of 32 | 2.872 | 0.79 |

## FPO: 30 events, 941 player-events with an origin

| candidate | log score gain [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread | — | — | 2.249 | 0.78 |
| Stale + spread by rating (shipped) | +0.0285 [+0.0142, +0.0440] | 21 of 30 | 2.262 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | +0.0392 [+0.0174, +0.0618] | 18 of 30 | 2.257 | 0.81 |
| ... + wander beyond that level | +0.0389 [+0.0139, +0.0634] | 18 of 30 | 2.251 | 0.83 |
| ... + wander + PDGA number | +0.0554 [+0.0155, +0.0957] | 17 of 30 | 2.398 | 0.82 |
| + December drift fit, its pull to the mean | +0.0285 [+0.0139, +0.0438] | 21 of 30 | 2.262 | 0.78 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0371 [+0.0184, +0.0565] | 17 of 30 | 2.256 | 0.80 |
| + reversion, refitted on play | +0.0506 [+0.0225, +0.0795] | 20 of 30 | 2.276 | 0.79 |
| + reversion + catch-up | +0.0600 [+0.0323, +0.0886] | 22 of 30 | 2.400 | 0.78 |
| + age (where known) | +0.0276 [+0.0034, +0.0515] | 20 of 30 | 2.281 | 0.78 |
| + PDGA number | +0.0487 [+0.0096, +0.0864] | 19 of 30 | 2.415 | 0.78 |
| + the rating's move over the six months before | +0.0259 [+0.0036, +0.0490] | 21 of 30 | 2.309 | 0.78 |
| + reversion + catch-up + PDGA number + age | +0.0847 [+0.0408, +0.1277] | 22 of 30 | 2.422 | 0.78 |
| Stale + spread by rating + wander | +0.0378 [+0.0152, +0.0621] | 17 of 30 | 2.249 | 0.83 |
| + reversion + catch-up + PDGA number + age + wander | +0.0868 [+0.0455, +0.1312] | 22 of 30 | 2.422 | 0.80 |
| + PDGA number + wander | +0.0559 [+0.0149, +0.0951] | 17 of 30 | 2.389 | 0.82 |
| At-event rating (not knowable months ahead) | +0.1181 [+0.0848, +0.1504] | 27 of 30 | 2.116 | 0.81 |
| At-event rating, spread level refitted (the ceiling) | +0.1164 [+0.0794, +0.1527] | 26 of 30 | 2.114 | 0.84 |

# Months ahead: rating drift candidates (origin 150-240 days before each event)

## MPO: 24 events, 1,637 player-events with an origin

| candidate | log score gain [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread | — | — | 3.013 | 0.79 |
| Stale + spread by rating (shipped) | +0.0027 [-0.0096, +0.0158] | 15 of 24 | 3.006 | 0.76 |
| Stale + spread by rating, its level refitted for the next event | +0.0134 [+0.0015, +0.0312] | 19 of 24 | 2.984 | 0.79 |
| ... + wander beyond that level | +0.0163 [-0.0018, +0.0423] | 14 of 24 | 2.985 | 0.82 |
| ... + wander + PDGA number | +0.0170 [-0.0018, +0.0431] | 13 of 24 | 2.978 | 0.82 |
| + December drift fit, its pull to the mean | +0.0033 [-0.0087, +0.0157] | 12 of 24 | 2.981 | 0.76 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0162 [+0.0026, +0.0360] | 18 of 24 | 2.983 | 0.79 |
| + reversion, refitted on play | -0.0128 [-0.0321, +0.0036] | 10 of 24 | 3.079 | 0.75 |
| + reversion + catch-up | -0.0133 [-0.0358, +0.0052] | 10 of 24 | 3.078 | 0.75 |
| + age (where known) | -0.0062 [-0.0301, +0.0162] | 10 of 24 | 3.073 | 0.75 |
| + PDGA number | +0.0023 [-0.0109, +0.0151] | 12 of 24 | 3.003 | 0.76 |
| + the rating's move over the six months before | +0.0077 [-0.0047, +0.0215] | 16 of 24 | 3.032 | 0.76 |
| + reversion + catch-up + PDGA number + age | -0.0134 [-0.0370, +0.0080] | 8 of 24 | 3.089 | 0.75 |
| Stale + spread by rating + wander | +0.0158 [-0.0018, +0.0403] | 13 of 24 | 2.972 | 0.82 |
| + reversion + catch-up + PDGA number + age + wander | +0.0042 [-0.0222, +0.0341] | 9 of 24 | 3.039 | 0.80 |
| + PDGA number + wander | +0.0163 [-0.0019, +0.0411] | 11 of 24 | 2.974 | 0.82 |
| At-event rating (not knowable months ahead) | +0.0226 [-0.0007, +0.0446] | 16 of 24 | 2.894 | 0.77 |
| At-event rating, spread level refitted (the ceiling) | +0.0315 [+0.0092, +0.0566] | 19 of 24 | 2.881 | 0.79 |

## FPO: 18 events, 597 player-events with an origin

| candidate | log score gain [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread | — | — | 2.702 | 0.77 |
| Stale + spread by rating (shipped) | +0.0268 [+0.0114, +0.0437] | 13 of 18 | 2.701 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | +0.0359 [+0.0123, +0.0602] | 12 of 18 | 2.696 | 0.80 |
| ... + wander beyond that level | +0.0371 [+0.0123, +0.0610] | 12 of 18 | 2.701 | 0.80 |
| ... + wander + PDGA number | +0.0507 [+0.0042, +0.0927] | 11 of 18 | 2.702 | 0.79 |
| + December drift fit, its pull to the mean | +0.0268 [+0.0115, +0.0449] | 13 of 18 | 2.701 | 0.78 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0382 [+0.0116, +0.0654] | 12 of 18 | 2.702 | 0.81 |
| + reversion, refitted on play | +0.0059 [-0.0371, +0.0543] | 9 of 18 | 2.638 | 0.76 |
| + reversion + catch-up | +0.0092 [-0.0406, +0.0592] | 9 of 18 | 2.560 | 0.76 |
| + age (where known) | +0.0137 [-0.0142, +0.0435] | 9 of 18 | 2.720 | 0.76 |
| + PDGA number | +0.0405 [+0.0010, +0.0791] | 12 of 18 | 2.739 | 0.76 |
| + the rating's move over the six months before | +0.0384 [+0.0208, +0.0561] | 15 of 18 | 2.722 | 0.77 |
| + reversion + catch-up + PDGA number + age | +0.0415 [-0.0121, +0.0962] | 11 of 18 | 2.598 | 0.75 |
| Stale + spread by rating + wander | +0.0363 [+0.0139, +0.0574] | 12 of 18 | 2.717 | 0.80 |
| + reversion + catch-up + PDGA number + age + wander | +0.0436 [-0.0124, +0.0989] | 11 of 18 | 2.604 | 0.76 |
| + PDGA number + wander | +0.0504 [+0.0089, +0.0904] | 11 of 18 | 2.696 | 0.78 |
| At-event rating (not knowable months ahead) | +0.1502 [+0.1077, +0.1886] | 18 of 18 | 2.384 | 0.80 |
| At-event rating, spread level refitted (the ceiling) | +0.1448 [+0.0991, +0.1876] | 17 of 18 | 2.383 | 0.85 |

# Months ahead: rating drift candidates (origin 270-365 days before each event)

## MPO: 23 events, 1,666 player-events with an origin

| candidate | log score gain [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread | — | — | 2.971 | 0.79 |
| Stale + spread by rating (shipped) | +0.0067 [-0.0047, +0.0190] | 14 of 23 | 2.971 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | +0.0155 [+0.0039, +0.0328] | 18 of 23 | 2.945 | 0.80 |
| ... + wander beyond that level | +0.0152 [-0.0011, +0.0381] | 10 of 23 | 2.924 | 0.83 |
| ... + wander + PDGA number | +0.0198 [+0.0044, +0.0408] | 14 of 23 | 2.934 | 0.84 |
| + December drift fit, its pull to the mean | +0.0084 [-0.0035, +0.0201] | 15 of 23 | 2.925 | 0.77 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0225 [+0.0062, +0.0467] | 16 of 23 | 2.930 | 0.82 |
| + reversion, refitted on play | -0.0106 [-0.0311, +0.0083] | 9 of 23 | 2.977 | 0.76 |
| + reversion + catch-up | -0.0096 [-0.0309, +0.0095] | 9 of 23 | 3.040 | 0.77 |
| + age (where known) | -0.0026 [-0.0227, +0.0167] | 10 of 23 | 2.985 | 0.76 |
| + PDGA number | +0.0116 [+0.0011, +0.0219] | 14 of 23 | 2.974 | 0.76 |
| + the rating's move over the six months before | +0.0053 [-0.0073, +0.0176] | 14 of 23 | 2.985 | 0.77 |
| + reversion + catch-up + PDGA number + age | -0.0090 [-0.0300, +0.0119] | 10 of 23 | 3.035 | 0.76 |
| Stale + spread by rating + wander | +0.0151 [-0.0012, +0.0383] | 11 of 23 | 2.925 | 0.84 |
| + reversion + catch-up + PDGA number + age + wander | +0.0052 [-0.0176, +0.0311] | 9 of 23 | 2.922 | 0.82 |
| + PDGA number + wander | +0.0196 [+0.0031, +0.0412] | 14 of 23 | 2.927 | 0.84 |
| At-event rating (not knowable months ahead) | +0.0416 [+0.0192, +0.0593] | 18 of 23 | 2.726 | 0.78 |
| At-event rating, spread level refitted (the ceiling) | +0.0473 [+0.0289, +0.0633] | 19 of 23 | 2.736 | 0.81 |

## FPO: 22 events, 759 player-events with an origin

| candidate | log score gain [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread | — | — | 2.500 | 0.74 |
| Stale + spread by rating (shipped) | +0.0500 [+0.0329, +0.0695] | 19 of 22 | 2.488 | 0.74 |
| Stale + spread by rating, its level refitted for the next event | +0.0713 [+0.0449, +0.0968] | 20 of 22 | 2.506 | 0.76 |
| ... + wander beyond that level | +0.0745 [+0.0471, +0.1035] | 19 of 22 | 2.513 | 0.78 |
| ... + wander + PDGA number | +0.1328 [+0.0908, +0.1769] | 19 of 22 | 2.592 | 0.80 |
| + December drift fit, its pull to the mean | +0.0500 [+0.0333, +0.0682] | 19 of 22 | 2.488 | 0.74 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0843 [+0.0519, +0.1183] | 18 of 22 | 2.483 | 0.81 |
| + reversion, refitted on play | +0.0783 [+0.0410, +0.1109] | 17 of 22 | 2.473 | 0.75 |
| + reversion + catch-up | +0.0929 [+0.0468, +0.1305] | 17 of 22 | 2.579 | 0.76 |
| + age (where known) | +0.0514 [+0.0297, +0.0704] | 17 of 22 | 2.449 | 0.74 |
| + PDGA number | +0.1193 [+0.0814, +0.1548] | 18 of 22 | 2.683 | 0.76 |
| + the rating's move over the six months before | +0.0462 [+0.0297, +0.0638] | 19 of 22 | 2.497 | 0.73 |
| + reversion + catch-up + PDGA number + age | +0.1494 [+0.0991, +0.1958] | 17 of 22 | 2.722 | 0.76 |
| Stale + spread by rating + wander | +0.0693 [+0.0447, +0.0969] | 19 of 22 | 2.508 | 0.78 |
| + reversion + catch-up + PDGA number + age + wander | +0.1501 [+0.0978, +0.2010] | 17 of 22 | 2.722 | 0.77 |
| + PDGA number + wander | +0.1304 [+0.0907, +0.1702] | 19 of 22 | 2.683 | 0.80 |
| At-event rating (not knowable months ahead) | +0.2607 [+0.2134, +0.3119] | 22 of 22 | 2.153 | 0.79 |
| At-event rating, spread level refitted (the ceiling) | +0.2561 [+0.2051, +0.3099] | 22 of 22 | 2.164 | 0.84 |

