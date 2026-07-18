Ollama Pricing API — Concurrency Operating Point Metrics
========================================================

Workload (fixed)
----------------
  ISL          2000
  OSL          200
  prefix_len   1500
  suffix_len   500


Formulas
--------
  rin      = R * suffix_len / N
  rcached  = R * prefix_len / N
  rout     = o/p tokens (cluster) / N

  $/GPU/hour = (3600 / 1e6) * (rin * p_in + rcached * p_cached + rout * p_out)


Operating point metrics
-----------------------
  model     | concurrency | R (req/s) | o/p tokens (cluster) | N (GPUs) | prefix_len | suffix_len | Nominal osl
  ----------+-------------+-----------+----------------------+----------+------------+------------+-------------
  llama3.2  |          32 |      22.1 |                 4420 |        2 |       1500 |        500 |          200
  mistral   |          32 |      22.1 |                 4420 |        2 |       1500 |        500 |          200
  qwen2.5   |          16 |      11.1 |                 2210 |        1 |       1500 |        500 |          200


Per-GPU token rates (tokens/s/GPU)
----------------------------------
  model     |        rin |    rcached |       rout
  ----------+------------+------------+------------
  llama3.2  |    5525.00 |   16575.00 |    2210.00
  mistral   |    5525.00 |   16575.00 |    2210.00
  qwen2.5   |    5550.00 |   16650.00 |    2210.00


Pricing (USD per 1M tokens)
---------------------------
  model     |   p_in | p_cached |  p_out | currency
  ----------+--------+----------+--------+----------
  llama3.2  |   0.15 |    0.015 |   0.60 | USD
  mistral   |   0.20 |    0.020 |   0.80 | USD
  qwen2.5   |   0.10 |    0.010 |   0.40 | USD


Cost
----
  model     | $/GPU/hour
  ----------+-------------
  llama3.2  |    8.652150
  mistral   |   11.536200
  qwen2.5   |    5.779800


How to regenerate
-----------------
  Start API:
    .venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000

  One model (chat-style request):
    .venv/bin/python concurrency_sweep.py -d '{"model":"llama3.2","messages":[{"role":"user","content":"what is the capital of france"}],"max_tokens":150}'

  All models:
    .venv/bin/python concurrency_sweep.py --all-models

  JSON:
    .venv/bin/python concurrency_sweep.py --all-models --json

  Pricing endpoint:
    GET /v1/pricing/models/{model_id}
    GET /v1/pricing/models

------ Test URL ------
.venv/bin/python concurrency_sweep.py -d '{
  "model": "llama3.2",
  "messages": [{"role": "user", "content": "what is the capital of france"}],
  "max_tokens": 150
}'
