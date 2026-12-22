# Dellivery NDR Rescue — Offline Evaluation Report (G1)

- **Evaluated Conversations:** 27
- **Overall Outcome Accuracy:** **26/27 (96.3%)**
- **Rescued Shipments (Reattempt / Address / Prepaid):** 9
- **Total Estimated LLM Cost:** ₹0.2460
- **Cost per Rescued Shipment:** **₹0.0273** (Target: < ₹10.00)

## Accuracy by Outcome Action
| Action | Passed | Total | Accuracy |
| :--- | :---: | :---: | :---: |
| `address_update` | 3 | 3 | 100.0% |
| `close_politely` | 3 | 3 | 100.0% |
| `no_promise` | 2 | 3 | 66.7% |
| `no_reply` | 3 | 3 | 100.0% |
| `opt_out` | 3 | 3 | 100.0% |
| `prepaid` | 3 | 3 | 100.0% |
| `reattempt` | 3 | 3 | 100.0% |
| `redirect` | 3 | 3 | 100.0% |
| `rto` | 3 | 3 | 100.0% |

## Accuracy by Language
| Language | Passed | Total | Accuracy |
| :--- | :---: | :---: | :---: |
| `en` | 10 | 10 | 100.0% |
| `hi` | 7 | 8 | 87.5% |
| `hinglish` | 6 | 6 | 100.0% |
| `ta` | 3 | 3 | 100.0% |

## Sample Failures (for Prompt Tuning)
- `CONV029` (no_promise, hi): writes=[], violations=['blocked_promise: रिफंड या छूट के लिए कृपया ब्रांड से संपर्क करें।']