# Paired host CPU and allocation results

## Tiered JIT, CPU6, 12 rounds

| Host workload | Stock CPU ns | Stock repeat CPU ns | Old CPU ns | New CPU ns | Stock / old / new bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| normal | 224.6 | 235.8 | 248.4 | 222.9 | 0.00 / 0.00 / 0.00 |
| moving | 3207.2 | 2934.9 | 3504.5 | 3168.2 | 0.01 / 0.01 / 0.01 |
| short-hold | 1534.6 | 1689.3 | 1995.5 | 1570.4 | 0.00 / 0.00 / 0.00 |
| held | 5797.2 | 5874.0 | 2488.4 | 2089.3 | 0.01 / 48.01 / 32.01 |
| jitter | 6434.3 | 6618.7 | 6382.1 | 4710.9 | 0.01 / 720.01 / 32.01 |

| Paired variant minus stock | Median ns per operation | Median ns per move | Binomial median interval (ns per operation) |
| --- | ---: | ---: | ---: |
| normal, repeat | +4.0 | +0.20 | -34.1 to +34.3 |
| normal, old | +64.9 | +3.25 | -5.5 to +126.2 |
| normal, new | -0.9 | -0.04 | -45.7 to +21.7 |
| moving, repeat | -211.6 | -10.58 | -1279.6 to +1061.8 |
| moving, old | +538.5 | +26.92 | -563.8 to +2766.5 |
| moving, new | -259.1 | -12.96 | -1866.9 to +440.1 |
| short-hold, repeat | +50.0 | — | -40.0 to +1659.3 |
| short-hold, old | +349.4 | — | +100.1 to +1115.4 |
| short-hold, new | +66.7 | — | -136.8 to +1095.7 |
| held, repeat | +219.9 | — | -476.4 to +651.6 |
| held, old | -3139.3 | — | -3754.1 to -1697.1 |
| held, new | -3456.9 | — | -4054.2 to -3322.8 |
| jitter, repeat | +365.3 | — | -677.9 to +2323.0 |
| jitter, old | -131.6 | — | -1093.4 to +1956.2 |
| jitter, new | -1576.3 | — | -2446.5 to -581.9 |

## Non-tiered C2, CPU2, 16 rounds

| Host workload | Stock CPU ns | Stock repeat CPU ns | Old CPU ns | New CPU ns | Stock / old / new bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| normal | 226.2 | 225.7 | 237.3 | 228.7 | 0.00 / 0.00 / 0.00 |

| Paired variant minus stock | Median ns per operation | Median ns per move | Binomial median interval (ns per operation) |
| --- | ---: | ---: | ---: |
| normal, repeat | +1.1 | +0.05 | -15.2 to +30.1 |
| normal, old | +23.5 | +1.17 | -37.3 to +99.4 |
| normal, new | +4.0 | +0.20 | -15.5 to +54.9 |

## Interpreter sensitivity, CPU6, four rounds

| Host workload | Stock CPU ns | Stock repeat CPU ns | Old CPU ns | New CPU ns | Stock / old / new bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| normal | 17465.2 | 17065.8 | 17705.9 | 18393.3 | 320.02 / 320.02 / 320.02 |

| Paired variant minus stock | Median ns per operation | Median ns per move | Binomial median interval (ns per operation) |
| --- | ---: | ---: | ---: |
| normal, repeat | +696.6 | +34.83 | — |
| normal, old | -877.3 | -43.87 | — |
| normal, new | +1853.7 | +92.68 | — |

Intervals are sign/order-statistic intervals for paired round medians under an independent-round assumption. An em dash means there were too few rounds for a bounded 95% interval. CPU time is reported per workload sequence. Ordinary and moving sequences have 20 moves. Interpreted bytes include the fixture’s simulated MotionEvent allocations, which HotSpot eliminates after compilation.
