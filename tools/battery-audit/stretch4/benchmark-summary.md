# Isolated JVM host CPU and allocation

Eight rotated rounds per axis. Old is the published performance branch before consolidation.

## Horizontal

| Host workload | Stock CPU ns | Stock repeat CPU ns | Old CPU ns | New CPU ns | Stock / old / new bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| normal | 180.5 | 142.8 | 218.9 | 210.2 | 0.00 / 0.00 / 0.00 |
| moving | 2401.5 | 2126.1 | 2821.1 | 2478.8 | 0.01 / 0.01 / 0.01 |
| short-hold | 1469.3 | 1354.4 | 1237.1 | 1367.7 | 0.00 / 0.00 / 0.00 |
| held | 4545.4 | 3881.2 | 5372.0 | 1887.2 | 0.01 / 0.01 / 32.01 |
| jitter | 5772.5 | 4293.4 | 5424.0 | 4017.7 | 0.01 / 0.01 / 32.01 |

| Paired CPU comparison | Median ns per operation | Median ns per move | Binomial median interval (ns per operation) |
| --- | ---: | ---: | ---: |
| normal, repeat − stock | -0.3 | -0.02 | -83.2 to +95.4 |
| normal, old − stock | +33.2 | +1.66 | -36.2 to +104.9 |
| normal, new − stock | +19.4 | +0.97 | -42.8 to +90.9 |
| normal, new − old | +1.3 | +0.06 | -101.3 to +43.5 |
| moving, repeat − stock | -181.5 | — | -1437.5 to +1364.8 |
| moving, old − stock | -108.8 | — | -1535.3 to +1239.7 |
| moving, new − stock | -64.6 | — | -1393.8 to +1123.2 |
| moving, new − old | +50.5 | — | -1193.2 to +931.1 |
| short-hold, repeat − stock | -86.0 | — | -611.1 to +569.5 |
| short-hold, old − stock | -259.4 | — | -715.5 to +452.6 |
| short-hold, new − stock | -167.3 | — | -430.7 to +356.0 |
| short-hold, new − old | +59.5 | — | -379.9 to +435.3 |
| held, repeat − stock | +74.0 | — | -2937.2 to +2614.0 |
| held, old − stock | +72.6 | — | -1261.9 to +2373.5 |
| held, new − stock | -2751.5 | — | -4799.8 to -1339.7 |
| held, new − old | -3540.7 | — | -4679.0 to -1429.3 |
| jitter, repeat − stock | -766.1 | — | -3324.2 to +391.9 |
| jitter, old − stock | -7.5 | — | -3137.1 to +1016.4 |
| jitter, new − stock | -1754.8 | — | -4433.4 to +874.3 |
| jitter, new − old | -1316.9 | — | -2843.4 to +980.9 |

## Vertical

| Host workload | Stock CPU ns | Stock repeat CPU ns | Old CPU ns | New CPU ns | Stock / old / new bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| normal | 197.8 | 194.3 | 212.6 | 216.3 | 0.00 / 0.00 / 0.00 |
| moving | 2607.8 | 2575.1 | 2412.0 | 2622.7 | 0.01 / 0.01 / 0.01 |
| short-hold | 1347.7 | 1208.5 | 1331.8 | 1386.7 | 0.00 / 0.00 / 0.00 |
| held | 4815.3 | 4640.8 | 1754.7 | 1786.1 | 0.01 / 32.01 / 32.01 |
| jitter | 5375.0 | 5395.4 | 3855.9 | 3918.5 | 0.01 / 32.01 / 32.01 |

| Paired CPU comparison | Median ns per operation | Median ns per move | Binomial median interval (ns per operation) |
| --- | ---: | ---: | ---: |
| normal, repeat − stock | -0.5 | -0.03 | -38.5 to +63.1 |
| normal, old − stock | +1.0 | +0.05 | -53.7 to +99.6 |
| normal, new − stock | +17.8 | +0.89 | -70.4 to +92.2 |
| normal, new − old | +1.7 | +0.09 | -82.3 to +86.6 |
| moving, repeat − stock | -69.5 | — | -999.9 to +930.5 |
| moving, old − stock | -122.2 | — | -713.9 to +971.7 |
| moving, new − stock | +25.3 | — | -692.8 to +892.4 |
| moving, new − old | +130.5 | — | -836.5 to +699.5 |
| short-hold, repeat − stock | -50.8 | — | -345.5 to +43.6 |
| short-hold, old − stock | +3.8 | — | -286.6 to +223.4 |
| short-hold, new − stock | +34.3 | — | -59.2 to +492.1 |
| short-hold, new − old | +56.9 | — | -90.6 to +534.8 |
| held, repeat − stock | -139.5 | — | -1337.8 to +1055.5 |
| held, old − stock | -3045.0 | — | -3361.3 to -2838.9 |
| held, new − stock | -3017.3 | — | -3149.4 to -2624.2 |
| held, new − old | +60.1 | — | -98.3 to +510.3 |
| jitter, repeat − stock | -64.4 | — | -1681.6 to +935.8 |
| jitter, old − stock | -1592.2 | — | -2344.1 to -1295.9 |
| jitter, new − stock | -1531.1 | — | -2030.9 to -632.2 |
| jitter, new − old | +128.8 | — | -92.5 to +902.4 |
