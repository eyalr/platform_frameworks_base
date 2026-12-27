# Extended interpreter check

| Host workload | Stock CPU ns | Stock repeat CPU ns | Old CPU ns | New CPU ns | Stock / old / new bytes |
| --- | ---: | ---: | ---: | ---: | ---: |
| normal | 17616.1 | 17527.8 | 17230.5 | 17246.6 | 320.02 / 320.02 / 320.02 |

| Paired variant minus stock | Median ns per operation | Median ns per move | Binomial median interval (ns per operation) |
| --- | ---: | ---: | ---: |
| normal, repeat | -175.4 | -8.77 | -609.2 to +1521.7 |
| normal, old | -455.5 | -22.78 | -1459.6 to +30.9 |
| normal, new | -254.7 | -12.74 | -968.6 to +146.6 |
