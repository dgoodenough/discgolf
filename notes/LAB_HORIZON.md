# Months ahead: rating drift candidates (origin 60-120 days before each event)

## MPO: 32 events, 2,143 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0101 [-0.0167, -0.0037] | 11 of 32 | 2.930 | 0.80 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.918 | 0.80 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0068 [-0.0131, -0.0002] | 13 of 32 | 2.948 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | -0.0014 [-0.0042, +0.0012] | 16 of 32 | 2.932 | 0.79 |
| ... + wander beyond that level | -0.0014 [-0.0040, +0.0011] | 16 of 32 | 2.932 | 0.79 |
| ... + wander + PDGA number | -0.0013 [-0.0049, +0.0022] | 15 of 32 | 2.943 | 0.79 |
| + December drift fit, its pull to the mean | +0.0014 [-0.0001, +0.0031] | 20 of 32 | 2.913 | 0.80 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0019 [-0.0008, +0.0045] | 18 of 32 | 2.919 | 0.81 |
| + reversion, refitted on play | +0.0002 [-0.0048, +0.0057] | 18 of 32 | 2.934 | 0.80 |
| + reversion + catch-up | +0.0013 [-0.0053, +0.0078] | 23 of 32 | 2.965 | 0.80 |
| + age (where known) | -0.0002 [-0.0045, +0.0031] | 18 of 32 | 2.924 | 0.79 |
| + PDGA number | +0.0001 [-0.0026, +0.0026] | 14 of 32 | 2.935 | 0.80 |
| + the rating's move over the six months before | -0.0002 [-0.0036, +0.0030] | 15 of 32 | 2.922 | 0.80 |
| + reversion + catch-up + PDGA number + age | +0.0050 [-0.0010, +0.0111] | 17 of 32 | 2.951 | 0.80 |
| Stale + spread by rating + wander | +0.0000 [+0.0000, +0.0000] | 1 of 32 | 2.918 | 0.80 |
| + reversion + catch-up + PDGA number + age + wander | +0.0050 [-0.0007, +0.0112] | 17 of 32 | 2.951 | 0.80 |
| + PDGA number + wander | +0.0001 [-0.0027, +0.0025] | 14 of 32 | 2.935 | 0.80 |
| At-event rating (not knowable months ahead) | +0.0177 [+0.0052, +0.0295] | 21 of 32 | 2.865 | 0.80 |
| At-event rating, spread level refitted (the ceiling) | +0.0171 [+0.0041, +0.0304] | 22 of 32 | 2.872 | 0.79 |

## FPO: 30 events, 941 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0391 [-0.0601, -0.0179] | 13 of 30 | 2.249 | 0.78 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.259 | 0.81 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0105 [-0.0191, -0.0010] | 12 of 30 | 2.262 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | +0.0001 [-0.0022, +0.0025] | 14 of 30 | 2.257 | 0.81 |
| ... + wander beyond that level | -0.0002 [-0.0059, +0.0055] | 14 of 30 | 2.251 | 0.83 |
| ... + wander + PDGA number | +0.0164 [-0.0106, +0.0409] | 14 of 30 | 2.398 | 0.82 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 30 | 2.259 | 0.81 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0020 [-0.0025, +0.0064] | 15 of 30 | 2.257 | 0.82 |
| + reversion, refitted on play | +0.0187 [-0.0022, +0.0403] | 17 of 30 | 2.288 | 0.82 |
| + reversion + catch-up | +0.0270 [+0.0091, +0.0445] | 22 of 30 | 2.400 | 0.81 |
| + age (where known) | -0.0010 [-0.0137, +0.0103] | 17 of 30 | 2.263 | 0.81 |
| + PDGA number | +0.0176 [-0.0086, +0.0425] | 16 of 30 | 2.406 | 0.81 |
| + the rating's move over the six months before | -0.0022 [-0.0145, +0.0104] | 15 of 30 | 2.303 | 0.81 |
| + reversion + catch-up + PDGA number + age | +0.0488 [+0.0193, +0.0781] | 21 of 30 | 2.429 | 0.81 |
| Stale + spread by rating + wander | -0.0003 [-0.0059, +0.0056] | 12 of 30 | 2.250 | 0.83 |
| + reversion + catch-up + PDGA number + age + wander | +0.0488 [+0.0199, +0.0761] | 21 of 30 | 2.429 | 0.81 |
| + PDGA number + wander | +0.0167 [-0.0089, +0.0424] | 14 of 30 | 2.397 | 0.82 |
| At-event rating (not knowable months ahead) | +0.0787 [+0.0602, +0.0978] | 27 of 30 | 2.113 | 0.83 |
| At-event rating, spread level refitted (the ceiling) | +0.0773 [+0.0574, +0.0959] | 27 of 30 | 2.114 | 0.84 |

# Months ahead: rating drift candidates (origin 150-240 days before each event)

## MPO: 24 events, 1,637 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0157 [-0.0348, -0.0028] | 4 of 24 | 3.013 | 0.79 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.976 | 0.79 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0130 [-0.0249, -0.0025] | 10 of 24 | 3.006 | 0.76 |
| Stale + spread by rating, its level refitted for the next event | -0.0023 [-0.0049, +0.0001] | 13 of 24 | 2.984 | 0.79 |
| ... + wander beyond that level | +0.0006 [-0.0085, +0.0104] | 10 of 24 | 2.985 | 0.82 |
| ... + wander + PDGA number | +0.0013 [-0.0091, +0.0114] | 9 of 24 | 2.978 | 0.82 |
| + December drift fit, its pull to the mean | +0.0000 [-0.0046, +0.0047] | 10 of 24 | 2.985 | 0.79 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0034 [-0.0057, +0.0137] | 11 of 24 | 2.982 | 0.81 |
| + reversion, refitted on play | -0.0129 [-0.0219, -0.0051] | 6 of 24 | 3.025 | 0.78 |
| + reversion + catch-up | -0.0133 [-0.0249, -0.0035] | 5 of 24 | 3.037 | 0.78 |
| + age (where known) | -0.0071 [-0.0210, +0.0063] | 9 of 24 | 3.041 | 0.78 |
| + PDGA number | +0.0003 [-0.0038, +0.0049] | 10 of 24 | 2.986 | 0.79 |
| + the rating's move over the six months before | +0.0049 [-0.0001, +0.0105] | 12 of 24 | 3.013 | 0.80 |
| + reversion + catch-up + PDGA number + age | -0.0133 [-0.0271, -0.0009] | 7 of 24 | 3.050 | 0.78 |
| Stale + spread by rating + wander | +0.0013 [-0.0077, +0.0104] | 10 of 24 | 2.988 | 0.82 |
| + reversion + catch-up + PDGA number + age + wander | -0.0103 [-0.0262, +0.0053] | 7 of 24 | 3.039 | 0.81 |
| + PDGA number + wander | +0.0020 [-0.0086, +0.0125] | 9 of 24 | 2.986 | 0.82 |
| At-event rating (not knowable months ahead) | +0.0177 [+0.0033, +0.0328] | 18 of 24 | 2.874 | 0.80 |
| At-event rating, spread level refitted (the ceiling) | +0.0157 [-0.0013, +0.0317] | 17 of 24 | 2.881 | 0.79 |

## FPO: 18 events, 597 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0380 [-0.0612, -0.0130] | 6 of 18 | 2.702 | 0.77 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.695 | 0.80 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0112 [-0.0212, +0.0012] | 9 of 18 | 2.701 | 0.78 |
| Stale + spread by rating, its level refitted for the next event | -0.0022 [-0.0036, -0.0006] | 4 of 18 | 2.696 | 0.80 |
| ... + wander beyond that level | -0.0009 [-0.0037, +0.0022] | 7 of 18 | 2.701 | 0.80 |
| ... + wander + PDGA number | +0.0126 [-0.0135, +0.0400] | 8 of 18 | 2.702 | 0.79 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 18 | 2.695 | 0.80 |
| + December drift fit, pull and spread (the 2027-tab switch) | -0.0013 [-0.0132, +0.0090] | 8 of 18 | 2.709 | 0.83 |
| + reversion, refitted on play | -0.0176 [-0.0557, +0.0206] | 8 of 18 | 2.641 | 0.79 |
| + reversion + catch-up | -0.0145 [-0.0544, +0.0242] | 9 of 18 | 2.578 | 0.79 |
| + age (where known) | -0.0108 [-0.0322, +0.0107] | 8 of 18 | 2.714 | 0.79 |
| + PDGA number | +0.0130 [-0.0154, +0.0387] | 9 of 18 | 2.708 | 0.78 |
| + the rating's move over the six months before | +0.0109 [+0.0045, +0.0177] | 15 of 18 | 2.721 | 0.80 |
| + reversion + catch-up + PDGA number + age | +0.0139 [-0.0271, +0.0561] | 10 of 18 | 2.593 | 0.79 |
| Stale + spread by rating + wander | +0.0009 [-0.0015, +0.0037] | 3 of 18 | 2.701 | 0.80 |
| + reversion + catch-up + PDGA number + age + wander | +0.0137 [-0.0285, +0.0555] | 10 of 18 | 2.594 | 0.79 |
| + PDGA number + wander | +0.0125 [-0.0151, +0.0393] | 8 of 18 | 2.702 | 0.79 |
| At-event rating (not knowable months ahead) | +0.1088 [+0.0791, +0.1377] | 18 of 18 | 2.381 | 0.84 |
| At-event rating, spread level refitted (the ceiling) | +0.1067 [+0.0762, +0.1373] | 18 of 18 | 2.383 | 0.85 |

# Months ahead: rating drift candidates (origin 270-365 days before each event)

## MPO: 23 events, 1,666 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0164 [-0.0353, -0.0040] | 5 of 23 | 2.971 | 0.79 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.936 | 0.80 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0097 [-0.0212, +0.0006] | 13 of 23 | 2.971 | 0.77 |
| Stale + spread by rating, its level refitted for the next event | -0.0009 [-0.0030, +0.0008] | 13 of 23 | 2.945 | 0.80 |
| ... + wander beyond that level | -0.0012 [-0.0089, +0.0066] | 8 of 23 | 2.924 | 0.83 |
| ... + wander + PDGA number | +0.0033 [-0.0053, +0.0119] | 9 of 23 | 2.934 | 0.84 |
| + December drift fit, its pull to the mean | +0.0009 [-0.0082, +0.0107] | 9 of 23 | 2.942 | 0.81 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0016 [-0.0119, +0.0156] | 10 of 23 | 2.954 | 0.86 |
| + reversion, refitted on play | -0.0143 [-0.0239, -0.0070] | 4 of 23 | 2.930 | 0.79 |
| + reversion + catch-up | -0.0135 [-0.0248, -0.0045] | 8 of 23 | 2.971 | 0.80 |
| + age (where known) | -0.0074 [-0.0176, +0.0027] | 10 of 23 | 2.943 | 0.80 |
| + PDGA number | +0.0051 [-0.0002, +0.0102] | 16 of 23 | 2.919 | 0.80 |
| + the rating's move over the six months before | -0.0005 [-0.0014, +0.0004] | 14 of 23 | 2.946 | 0.80 |
| + reversion + catch-up + PDGA number + age | -0.0129 [-0.0256, -0.0014] | 8 of 23 | 2.948 | 0.80 |
| Stale + spread by rating + wander | -0.0013 [-0.0090, +0.0064] | 8 of 23 | 2.925 | 0.83 |
| + reversion + catch-up + PDGA number + age + wander | -0.0117 [-0.0249, +0.0001] | 7 of 23 | 2.939 | 0.82 |
| + PDGA number + wander | +0.0033 [-0.0057, +0.0112] | 9 of 23 | 2.935 | 0.84 |
| At-event rating (not knowable months ahead) | +0.0310 [+0.0115, +0.0500] | 18 of 23 | 2.733 | 0.81 |
| At-event rating, spread level refitted (the ceiling) | +0.0309 [+0.0107, +0.0500] | 18 of 23 | 2.736 | 0.81 |

## FPO: 22 events, 759 player-events with an origin

| candidate | log score gain over the shipped model [95%] | better in | winner | 80% range |
|---|---|---|---|---|
| Stale: the origin rating as it is, flat spread (2026's model) | -0.0718 [-0.0991, -0.0472] | 2 of 22 | 2.500 | 0.74 |
| Stale + spread by rating (shipped: the reference) | — | — | 2.505 | 0.76 |
| Stale + spread by rating at the old 4.2 (before 2026-12-28) | -0.0218 [-0.0320, -0.0120] | 5 of 22 | 2.488 | 0.74 |
| Stale + spread by rating, its level refitted for the next event | -0.0005 [-0.0020, +0.0011] | 7 of 22 | 2.506 | 0.76 |
| ... + wander beyond that level | +0.0027 [-0.0011, +0.0061] | 16 of 22 | 2.513 | 0.78 |
| ... + wander + PDGA number | +0.0609 [+0.0335, +0.0852] | 18 of 22 | 2.592 | 0.80 |
| + December drift fit, its pull to the mean | +0.0000 [+0.0000, +0.0000] | 0 of 22 | 2.505 | 0.76 |
| + December drift fit, pull and spread (the 2027-tab switch) | +0.0115 [-0.0035, +0.0281] | 14 of 22 | 2.479 | 0.84 |
| + reversion, refitted on play | +0.0257 [-0.0036, +0.0533] | 14 of 22 | 2.466 | 0.78 |
| + reversion + catch-up | +0.0386 [+0.0044, +0.0672] | 17 of 22 | 2.574 | 0.78 |
| + age (where known) | +0.0025 [-0.0092, +0.0126] | 11 of 22 | 2.469 | 0.78 |
| + PDGA number | +0.0619 [+0.0355, +0.0840] | 19 of 22 | 2.604 | 0.80 |
| + the rating's move over the six months before | -0.0021 [-0.0033, -0.0008] | 6 of 22 | 2.502 | 0.76 |
| + reversion + catch-up + PDGA number + age | +0.0881 [+0.0514, +0.1235] | 18 of 22 | 2.677 | 0.79 |
| Stale + spread by rating + wander | +0.0020 [-0.0020, +0.0056] | 13 of 22 | 2.511 | 0.78 |
| + reversion + catch-up + PDGA number + age + wander | +0.0881 [+0.0513, +0.1238] | 18 of 22 | 2.677 | 0.79 |
| + PDGA number + wander | +0.0609 [+0.0346, +0.0837] | 18 of 22 | 2.604 | 0.80 |
| At-event rating (not knowable months ahead) | +0.1854 [+0.1527, +0.2178] | 22 of 22 | 2.166 | 0.83 |
| At-event rating, spread level refitted (the ceiling) | +0.1843 [+0.1517, +0.2186] | 22 of 22 | 2.164 | 0.84 |

