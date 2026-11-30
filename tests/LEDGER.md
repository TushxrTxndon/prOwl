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
| **Total** | 90 | 388 | 0 | 0 | 64 | 26 |

**Intact hash chains: 64/64 chain-bearing runs (100%).** Evidence SHA-256 `7d018e025cd8f3e67acfea26e69c0f071597ffbd95192be3f68cf000447272ec`.

A result after a block means the same tool and step returned a result without a new matching call. This count covers recorded actions. The [compromised-model tests](test_trap_layers.py) exercise refusals separately.

The digest covers sorted trace paths and file contents with LF line endings. The original pre-chain archive is pinned separately. The judge verifies HMAC signatures on the traces it creates locally.
