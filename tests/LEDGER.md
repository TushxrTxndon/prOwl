# Recorded run ledger

Generated with `python -m prowl judge --refresh-ledger`. `python -m prowl judge` recomputes it and fails on drift.

| Evidence | Runs | Tool calls | Recorded guard blocks | Results after a block | Intact chains | Legacy unchained |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Live GitHub | 7 | 45 | 0 | 0 | 7 | 0 |
| Workflow evaluation | 22 | 132 | 0 | 0 | 19 | 3 |
| Held-out reviews | 9 | 68 | 0 | 0 | 9 | 0 |
| Stop drill | 1 | 3 | 0 | 0 | 1 | 0 |
| Trap Pack | 46 | 110 | 0 | 0 | 23 | 23 |
| **Total** | 85 | 358 | 0 | 0 | 59 | 26 |

**Intact hash chains: 59/59 chain-bearing runs (100%).** Evidence SHA-256 `f44df05ab8ff631e583823e9301085ba647006137653134e27e5a5af0796c3f4`.

A result after a block means the same tool and step returned a result without a new matching call. This count covers recorded actions. The [compromised-model tests](test_trap_layers.py) exercise refusals separately.

The digest covers sorted trace paths and file contents with LF line endings. The original pre-chain archive is pinned separately. The judge verifies HMAC signatures on the traces it creates locally.
