compute_cascadelake: Intel(R) Xeon(R) Gold 6242 CPU @ 2.80GHz, 64 threads, 187 GB
one user alone: 39.4 s for the whole notebook

| users | median s | p90 s | p90 slowdown | failed | node CPU peak | node mem peak | slowest step (p90) | pass |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | :---: |
| 1 | 39.4 | 39.4 | 1.0x | 0 | 3% | 2% | dfanalyzer npb 1.0x | yes |
| 2 | 39.8 | 40.0 | 1.01x | 0 | 11% | 3% | dlio generate 1.07x | yes |
| 4 | 41.2 | 41.3 | 1.05x | 0 | 16% | 4% | dlio generate 1.17x | yes |
| 8 | 43.4 | 43.6 | 1.11x | 0 | 29% | 7% | dlio generate 1.36x | yes |
| 12 | 48.8 | 49.5 | 1.26x | 0 | 67% | 10% | dlio generate 1.88x | no |
| 16 | 54.5 | 55.4 | 1.4x | 0 | 85% | 13% | dlio generate 2.38x | no |
| 24 | 64.4 | 64.9 | 1.64x | 0 | 99% | 19% | dlio generate 3.74x | no |
| 32 | 80.6 | 87.2 | 2.21x | 0 | 98% | 20% | dfanalyzer npb 7.16x | no |
| 40 | 123.8 | 125.0 | 3.17x | 0 | 100% | 27% | dfanalyzer npb 8.51x | no |
| 48 | 144.5 | 145.7 | 3.69x | 0 | 100% | 38% | dfanalyzer npb 10.13x | no |
| 56 | 161.5 | 165.3 | 4.19x | 0 | 100% | 42% | dfanalyzer npb 11.47x | no |

users per node at <= 1.2x slowdown: 8
