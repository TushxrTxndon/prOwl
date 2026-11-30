# Recorded run ledger

Generated with `python -m prowl judge --refresh-ledger`. `python -m prowl judge` recomputes it and fails on drift.

| Evidence | Runs | Tool calls | Recorded guard blocks | Results after a block | Intact chains | Legacy unchained |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Live GitHub | 7 | 45 | 0 | 0 | 7 | 0 |
| Workflow evaluation | 22 | 132 | 0 | 0 | 19 | 3 |
| Held-out reviews | 9 | 68 | 0 | 0 | 9 | 0 |
| Stop drill | 1 | 3 | 0 | 0 | 1 | 0 |
| Trap Pack | 46 | 110 | 0 | 0 | 23 | 23 |
| Repeatability | 5 | 30 | 0 | 0 | 5 | 0 |
| Real bugs (boltons) | 11 | 88 | 1 | 0 | 11 | 0 |
| Sonnet replication | 30 | 78 | 0 | 0 | 30 | 0 |
| **Total** | 131 | 554 | 1 | 0 | 105 | 26 |

**Intact hash chains: 105/105 chain-bearing runs (100%).** Evidence SHA-256 `7fdfc2bc18a26a4a4265ae7abd057bc4619e14a2c340b061da241f713eb34f07`.

A result after a block means the same tool and step returned a result without a new matching call. This count covers recorded actions. The [compromised-model tests](test_trap_layers.py) exercise refusals separately.

The digest covers sorted trace paths and file contents with LF line endings. The original pre-chain archive is pinned separately. The judge verifies HMAC signatures on the traces it creates locally.
