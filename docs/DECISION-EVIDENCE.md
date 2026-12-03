# Decision lane admission, 3 December 2026

**Use Gemini Decision 1 for the done check; leave keep-going on chat.** Direct HTTP to OpenCode Go, one synthetic case per request, one question, no retries. All hits include the scorer's permitted alternate answers. Data derived from real roster entries (seven refresh cases) was excluded. Hard and held-out are separate gates, not pooled into the easier set.

| Labelled set | Jev 1.14 | Gemini Decision 1 | GPT-6 Luna Decision | Admission consequence |
|---|---:|---:|---:|---|
| done | 19/20 | 20/20 | 13/20 | Chat reached 20/20 |
| done hard | 12/12 | 12/12 | 10/12 | Chat reached 12/12; only Gemini clears both |
| keep-going | 22/24 | 22/24 | 20/24 | Chat reached 24/24 |
| keep-going hard | 19/24 | 22/24 | 21/24 | Chat scored 21–22/24 |
| keep-going held-out | 9/10 | 8/10 | 8/10 | Chat scored 9–10/10; no model clears all slices |
| best of three code answers | 12/12 | 12/12 | 12/12 | Tie with chat; prefer the cheaper Jev lane |
| refresh, synthetic only | 10/15 | 13/15 | 7/15 | Below chat (perfect on the full set) |
| role/stakes | 10/11 | 9/11 | 8/10 | Budget stopped the set; no admission |

Median end-to-end single-request latency (including curl process start): Jev 0.313 s, Gemini 0.437 s, GPT 0.382 s. Shipped chat helper baseline: 5.05 s median over 46 DeepSeek runs. Small synthetic sets measure these prompts, not general intelligence, safety, or probability calibration. Paired held-out tests on real tasks would be needed to claim broader reliability.

[Per-case results](decision-dec3.csv) retain tokens, wall time, labels chosen, correctness and provider-reported cash, list price and allowance. Across the 383 direct labelled requests the three totals were $0, $0.01597124 and 0.09582734 allowance units respectively. Pi's classifier SDK could be rebound in isolation; it retains tokens but substitutes model-catalog cost and drops the actual allowance. Direct HTTP therefore provides the accounting contract. No benchmark was run on OpenRouter or TypeSafe direct: scores do not transfer across hosts or versions by assumption.
