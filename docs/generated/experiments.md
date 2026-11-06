# 检索实验报告：downstream-20261106

- query: ep_c9930a5f1fae674cde0072c13e2f4
- top_k: 10
- created_at: 2026-11-06T22:33:16
- queries per mode: 14
- labels SHA256: a7e1c3d9e6d97a68c3468e57562bb610c8c0a73b8c2d0a1cf830fe357478a006
- latency: HTTP request elapsed time, including query encoding; ES took is kept separately in JSON results.

| mode | recall@10 | MRR | nDCG | latency_ms |
| --- | --- | --- | --- | --- |
| keyword | 0.083 | 0.017 | 0.032 | 411 |
| semantic | 0.0 | 0.0 | 0.0 | 554 |
| hybrid | 0.083 | 0.083 | 0.083 | 613 |

> 三种模式使用相同查询和标注。标注仅覆盖一个单集；未标注的其他单集命中可能相关，因此指标仅作回归对照。
