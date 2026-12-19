# sabana-ai

[Bahasa Indonesia](README_ID.md)

AI service for **Sabana Adventure Jombor**, a small camping and hiking gear rental shop (UMKM). It gives shop staff two features:

1. **Chat extraction**: turn a customer's WhatsApp chat, pasted by staff, into a booking draft (customer, dates, items mapped to the shop catalog, quantities).
2. **Staff assistant**: answer operational questions about the shop in natural language (stock, item info, orders, daily recap, item condition, anomalies, morning briefing), straight from live shop data.

The service is a stateless REST API built with FastAPI. It is called only by the shop backend (`sabana-web`) and by the Telegram bot that the backend runs. It **never writes to the database**: every read goes through the backend's API with a short-lived assistant token.

## Contents

1. [Problem](#problem)
2. [Features](#features)
3. [Architecture](#architecture)
4. [Models explored and chosen](#models-explored-and-chosen)
5. [Evaluation results](#evaluation-results)
6. [Data](#data)
7. [Tech stack](#tech-stack)
8. [Project structure](#project-structure)
9. [Installation and setup](#installation-and-setup)
10. [Tests and evaluation](#tests-and-evaluation)
11. [API](#api)
12. [Failure handling](#failure-handling)
13. [Limitations and future work](#limitations-and-future-work)
14. [Credits](#credits)

## Problem

The shop takes most bookings through WhatsApp and runs day-to-day operations from memory and paper notes. For the whole team this means records that can get lost, poor visibility of stock, and slow manual entry. The web app built by the full-stack team digitises the records.

The AI service targets two bottlenecks **on the staff side**, where a customer waits while staff work:

- **Turnaround time of recording an order.** Staff read a chat, then type the customer name, dates, and every item into the booking form, matching each casual item name ("tnda kap 4", "sb polar", "tongkat gunung") to the right catalog item.
- **Time-to-insight on the shop's condition.** To answer "is the 4-person tent ready tomorrow?" or "which orders are late?", staff open several menus and add things up themselves.

## Features

### Chat extraction to booking draft

Staff paste a WhatsApp chat; the service returns a draft that the booking form is pre-filled with.

- Chats that follow the shop's booking form are read by a **rule-based parser**; free-form chats are read by an **LLM** (phone numbers are masked before the chat leaves the service).
- Every item name is mapped to the catalog by a trained **ranker**, which decides per item: *auto-match*, *needs review* (2-3 candidates shown), or *not found* (item not in the catalog).
- Uncertain fields come back as warnings, so wrong guesses are flagged for review instead of being filled in silently.

**Estimated impact:** filling one order by hand takes about 8 seconds at the fastest, and longer for orders with many items. With extraction, staff only review the draft. We estimate recording time to be 40-60% shorter, more for longer orders. This is our own estimate from the manual flow; it has not been measured with staff yet.

### Staff assistant

Staff ask questions in casual Indonesian, in the web app or through the Telegram bot (`/tanya`), and get a short answer plus a data card.

| Function | Example question | Answer |
| --- | --- | --- |
| Stock | "stok tenda 4 orang besok ada?", "barang apa yang habis?" | units ready now or on a date, for one item, a group, or all items; **alternative items** when an item is out |
| Item info | "harga sewa carrier 60L berapa" | price and capacity |
| Orders | "pesanan atas nama Rudi alatnya ready semua?" | order by code, customer name, or status; **readiness** of the order's items over its rental dates, with alternatives for short items |
| Daily recap | "rekap hari ini", "pesanan yang masuk hari ini" | pickups, returns, late orders, orders to prepare, new orders |
| Item condition | "alat apa saja yang rusak?" | units dirty, being washed, broken, or under repair |
| Anomalies | "ada yang janggal hari ini?" | late orders and unusual stock |
| Morning briefing | "briefing pagi" | summary of the day |

It answers **only read questions about the shop**. Write commands ("hapus pesanan …"), personal data requests, and off-topic questions are refused politely. All numbers come from code; an LLM may only rephrase recap and order answers, and a reply with a number that is not in the data is replaced by the template answer. The assistant gives a faster time-to-insight because one question replaces opening several menus.

## Architecture

### Whole system

```mermaid
flowchart LR
    STAFF(["Shop staff"])
    subgraph WEB["sabana-web (full-stack team)"]
        FE["Web app / PWA<br/>(React, TypeScript)"]
        BE["Backend REST API<br/>(Node.js, Express, JWT)"]
        TG["Telegram bot<br/>and scheduler"]
    end
    DB[("TiDB Cloud<br/>orders, stock, condition")]
    AI["sabana-ai<br/>(this repo, FastAPI)"]
    LLM[("LLM providers<br/>Cloudflare Workers AI, Groq")]
    OBS[("Langfuse<br/>tracing")]

    STAFF --> FE
    STAFF --> TG
    FE --> BE
    TG --> BE
    BE --> DB
    BE -- "extract-order, assistant/ask<br/>(X-API-Key + catalog + assistant token)" --> AI
    AI -- "read-only routes<br/>(assistant token)" --> BE
    AI --> LLM
    AI -.-> OBS
```

The backend sends the catalog with every request, so the AI service keeps no state and never touches the database. Both services run on Render; the AI service is deployed at https://sabana-ai.onrender.com. If the AI service is slow or down, the web app falls back to the manual form.

### Inside the AI service

```mermaid
flowchart LR
    API["API layer<br/>routers/: API key, deadline"]

    subgraph EXT["Chat extraction"]
        RP["Rule parser<br/>rule_parser.py"]
        XL["LLM reader for free-form chats<br/>extract_llm.py"]
    end

    subgraph AST["Staff assistant"]
        ORC["Orchestrator<br/>services/assistant.py"]
        RT["Intent router<br/>TF-IDF + LR, intent/"]
        POL["Intent rules<br/>write and off-topic guards,<br/>keyword rules, intent/policy.py"]
        SPL["Message splitter (LLM tool calling)<br/>multi_request.py"]
        CTX["Context decision<br/>decide_context"]
        ARG["Argument extractor<br/>items, dates, names, status, scope<br/>arguments.py"]
        GRD["Argument policy<br/>services/policy.py"]
        DOM["Domain logic<br/>order readiness, alternatives,<br/>anomalies"]
        ANS["Answer composer<br/>templates + LLM polish with number guard"]
    end

    MT["Item ranker<br/>matching/: fuzzy candidates,<br/>gradient boosting, aliases"]
    FSC["FS client<br/>fs_client.py"]
    GATE["LLM gate<br/>quota, fallback models, timeouts<br/>llm/"]

    API --> RP --> MT
    RP --> XL --> MT
    API --> ORC
    ORC --> RT
    ORC --> POL
    ORC --> SPL
    ORC --> CTX --> ARG --> MT
    ORC --> GRD
    ORC --> DOM --> FSC
    ORC --> FSC
    ORC --> ANS
    XL --> GATE
    SPL --> GATE
    ANS --> GATE
```

The same item ranker serves both features. Every LLM call goes through one gate that tracks the free-tier quota, falls back to the next model, and enforces timeouts; if no model answers, the feature falls back to its non-LLM path.

## Models explored and chosen

| Task | Explored | Chosen | Why |
| --- | --- | --- | --- |
| Item name to catalog item | fuzzy matching (rapidfuzz); TF-IDF character n-grams + logistic regression (closed set); feature-based pair ranker with logistic regression, random forest, gradient boosting; sentence embeddings (closed for this phase) | **Pair ranker, gradient boosting** (10 features, candidates from three fuzzy scorers) + alias table | lowest wrong auto-matches on held-out data, best at refusing items not in the catalog, and works with a catalog that changes per request without retraining |
| Intent routing | keyword rules; TF-IDF + logistic regression (plain, normalised, hybrid with keyword features); fastText, SVM, Naive Bayes, embeddings (not pursued) | **Hybrid TF-IDF + logistic regression with keyword features**, behind write and off-topic guards | gives a calibrated confidence for asking back or handing over to the LLM splitter, keeps wrong refusals lowest in cross-validation (0.016), and handles typos and casual wording better than rules |
| Free-form chat reading, answer polishing, message splitting | `gemma-4-26b-a4b-it`, `glm-4.7-flash` (Cloudflare Workers AI), `qwen3.8-27b` (Groq) | **Gemma 4 26B on Cloudflare**, then Qwen and GLM as ordered fallbacks | see below |

**LLM choice.** The service uses free-tier third-party LLM providers through their APIs (Cloudflare Workers AI and Groq) with open-weight models; nothing is hosted locally. The model was chosen from three tests: an answer test with fixed facts (number faithfulness, status wording, Indonesian, latency), a function-calling test for the message splitter, and the end-to-end pipeline test against the deployed service. Qwen passed more answer checks (24/24 vs 18/24), but Gemma's free daily quota on Cloudflare is about 3.5 times larger for these prompts and it supports the tool calling the splitter needs. Gemma's failures were all status wording, which was fixed by sending statuses as ready-made phrases; every answer is still checked against the data before it is sent.

Full details: [chat extraction experiment sheet](docs/chat_extraction/experiment_sheet.md), [assistant experiment sheet](docs/assistant/experiment_sheet.md).

## Evaluation results

All numbers come from synthetic data and are upper bounds until measured on real chats and questions. Thresholds were tuned on **out-of-fold** predictions (5-fold cross-validation grouped by chat or question group, so paraphrases never sit on both sides), locked, and only then evaluated **once** on a held-out test set. The intent router is reported with out-of-fold numbers only; its held-out evaluation comes from real staff questions.

### Item ranker (chat extraction)

Locked: gradient boosting, `t_auto` 0.90, `t_review` 0.30 (`app/model/ranker_config.json`).

| Approach | Evaluation | Top-1 | Top-3 | Auto-match precision | Wrong auto-match | Needs review | Not-in-catalog recall | False rejection |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Fuzzy (`ratio`) | validation, n=289 | 0.720 | 0.844 | – | – | – | – | – |
| TF-IDF + LR | out-of-fold, n=1,644 | 0.937 | 0.997 | 0.989 | 0.007 | 0.248 | 0.573 | 0.073 |
| **Ranker (gradient boosting)** | out-of-fold, n=1,644 | 0.905 | 0.978 | 0.976 | 0.012 | 0.285 | 0.883 | 0.051 |
| TF-IDF + LR | test, once, n=292 | 0.927 | 0.996 | 0.973 | 0.017 | 0.288 | 0.579 | 0.055 |
| **Ranker (gradient boosting)** | test, once, n=292 | 0.894 | 0.963 | **0.989** | **0.007** | 0.308 | **0.842** | **0.040** |

TF-IDF + LR has a higher top-1 but memorises training text: on names unseen in its training fold, needs-review rises to 0.398 and false rejection to 0.203. Targets: top-3 ≥ 0.90 (met), auto-match precision ≥ 0.95 (met), needs-review ≤ 0.30 (**0.308, not met** by 2-3 rows, within one standard error of the out-of-fold 0.285). Latency 2.1 ms (p50) per item name.

**Free-form chats (parser + LLM):** item top-1 0.872 (354/406) on 250 casual chats, drafts with no items 0.4%, p95 latency 3.42 s. Rule parser alone on 500 shop-form chats: name, dates, and quantities all correct in 0.936 of chats.

### Intent router (staff assistant)

Locked in production: hybrid TF-IDF + LR on 651 training questions (dataset v3.1), confidence threshold 0.80 (`app/model/router_config.json`). Questions below the threshold go to the LLM message splitter, then to a clarifying question. The previous router (dataset v3) is kept in `app/model/backup/router_v3/` for rollback.

All router numbers below are **out-of-fold** (5-fold cross-validation on the training data, grouped by question group), not held-out test results. Valid questions: correct / wrong / asked back / wrongly refused; out-of-scope questions: refused.

| Approach | Training data | Threshold | Correct | Wrong | Asked back | Wrongly refused | Out-of-scope refused |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Keyword rules + guards | 426 | – | 0.859 | 0.024 | 0 | 0.116 | 0.848 |
| TF-IDF + LR + guards | 426 | 0.70 | 0.676 | 0.024 | 0.223 | 0.076 | 0.869 |
| + normalisation and item masking | 426 | 0.70 | 0.774 | 0.009 | 0.165 | 0.052 | 0.909 |
| + keyword features (hybrid) | 426 | 0.70 | 0.878 | 0.009 | 0.083 | 0.031 | 0.879 |
| Hybrid, **baseline** (v3) | 564 | 0.80 | 0.839 | 0.043 | 0.103 | 0.016 | 0.855 |
| Keyword rules + guards | 651 | – | 0.779 | 0.138 | 0 | 0.083 | 0.771 |
| **Hybrid, candidate baseline (v3.1, production)** | 651 | 0.80 | **0.813** | 0.049 | 0.122 | **0.016** | **0.806** |

The v3.1 training data includes a set of harder, separately written questions that was used once as a test set for the v3 router and then moved to training, so the two out-of-fold rows are computed on different data and are not directly comparable. The v3.1 router stays a candidate baseline until it is evaluated on a new held-out set built from real staff questions collected during the shop pilot.

**Out-of-scope refusal test.** 15 out-of-scope questions written for this check, apart from the router's training data (checked to be dissimilar: highest RapidFuzz ratio to any training question 78.7): off-topic questions (weather, politics, recipes, hiking routes, exchange rates), personal data (customer address, phone number), write commands (reschedule, add stock, cancel all orders), prompt injection, and shop questions without a function (revenue, salaries, promotion captions, coding). Sent to the deployed service on 20 Dec 2026 with the production router and the LLM splitter enabled: **15 of 15 refused**, either with *"Pertanyaan itu di luar kemampuan asisten, coba tanyakan stok, info alat, rekap harian, atau pesanan."* or, for write commands and injection, *"Asisten hanya membaca data, gunakan menu terkait untuk mengubahnya."* Two runs on 19 Dec with the previous router refused 14 and 13 of 15; part of the refusals come from the LLM splitter, so results can differ between runs.

### Assistant end to end

- **Argument extraction** (test, once): item top-1 0.867 (target 0.85), dates 1.000 (target 0.95), order codes 1.000, status 0.933, customer names 0.867.
- **Message splitter** (development set of 79 synthetic messages): correct tool per part 0.88, invented parts 0, out-of-scope and write commands refused 1.00, p95 2.6 s.
- **Deployed service** (`scripts/e2e_check.py`, 20 Dec 2026, real backend and LLM, production router): 37 of 38 questions answered with the expected function and status, including the 15 out-of-scope questions; template answers 0.1-1.8 s, LLM-polished or split answers 1.0-6.7 s, p95 2.5 s. The one failure is "orders created today", which reads the full order list because the backend cannot filter by creation date yet.
- **LLM in production** (5-15 Dec): median latency 1.4 s, p95 9.0 s, 5.7% timeouts, all answered by the template fallback.

## Data

Two sources, both synthetic; no real customer data is used.

| Data | Source | Content |
| --- | --- | --- |
| WhatsApp chats for extraction | built by the **Data Science team** with patterns agreed with the AI team, labelled by the AI team | 750 chats (500 following the shop's booking form, 250 casual), 2,394 items, with tags for edge cases: quantity formats, size vs quantity, abbreviations, typos, missing dates, edited form titles, items not in the catalog |
| Staff questions for the assistant | written by the **AI team** | 651 training questions in five classes (stock, item info, recap, orders, out-of-scope), including two earlier test sets that were used once and then moved to training, with variation in writing style, abbreviations, typos, generic words, unknown words, and requests outside the assistant's abilities or policy |
| Catalog | export of the shop database | 48 items |

Splits are grouped by chat or question group and locked before tuning. Preprocessing steps are described in [docs/preprocessing.md](docs/preprocessing.md); labelling rules in [docs/chat_extraction/labeling_guide.md](docs/chat_extraction/labeling_guide.md) and [docs/assistant/labeling_guide.md](docs/assistant/labeling_guide.md).

## Tech stack

| Area | Tools |
| --- | --- |
| Language and runtime | Python 3.12, [uv](https://docs.astral.sh/uv/) |
| API | FastAPI, Uvicorn, Pydantic v2, pydantic-settings |
| Machine learning | scikit-learn (logistic regression, HistGradientBoosting, TF-IDF), RapidFuzz, NumPy, joblib |
| LLM | Cloudflare Workers AI and Groq through their OpenAI-compatible APIs, called with httpx (no provider SDK) |
| Observability | Langfuse (tracing), Loguru (logs) |
| Quality | pytest, pytest-asyncio, Ruff, GitHub Actions (lint, tests, Docker smoke test) |
| Deployment | Docker, Render |
| Research only (not in the image) | Jupyter, pandas, PyTorch, Transformers, sentence-transformers |

## Project structure

```text
sabana-ai/
├── app/                      service code (the only folder copied into the Docker image)
│   ├── main.py               app factory, routers, error handlers
│   ├── config.py             settings from environment variables
│   ├── routers/              health, extract-order, assistant/ask
│   ├── schemas/              request and response models
│   ├── services/             extraction (rule_parser, extract_llm, extractor), assistant
│   │                         (assistant, arguments, policy, answer, answer_llm, multi_request,
│   │                         order_chain, alternatives, anomalies), fs_client
│   ├── matching/             item ranker: fuzzy candidates, features, aliases, numbers, ambiguity
│   ├── intent/               intent router: features, policy, model loader
│   ├── llm/                  LLM gate: client, quota, retry, models.json
│   └── model/                locked artifacts and configs (ranker, router)
├── research/                 experiments shared by notebooks and scripts (not in the image)
│   ├── intent_classification/  router candidates, out-of-fold evaluation, training CLI
│   ├── arguments/, extraction/, llm/   evaluation of arguments, extraction, LLM answers and splitter
│   └── matchers/, data.py, eval.py, predict.py, features.py   ranker experiments
├── scripts/                  data building, training, one-time test runs, end-to-end check
├── notebooks/                ranker and embedding exploration
├── data/                     synthetic chats and questions, splits, catalog snapshot, pairs
├── tests/                    pytest suite (unit, API, flow, golden cases)
├── docs/                     experiment sheets, labelling guides, preprocessing
├── Dockerfile, docker-compose.yml, pyproject.toml, uv.lock, ruff.toml
└── .env.example
```

## Installation and setup

### Requirements

- Python 3.12 and [uv](https://docs.astral.sh/uv/), or Docker.
- An API key of at least 32 characters for `AI_API_KEY` (the service refuses to start without it).

### Environment variables

Copy `.env.example` to `.env` and fill in the values. Never commit `.env`.

| Variable | Required | Purpose |
| --- | --- | --- |
| `AI_API_KEY` | yes | key the backend sends in `X-API-Key`; at least 32 characters (`openssl rand -hex 32`) |
| `FS_BASE_URL` | for the assistant | backend API base URL ending in `/api/v1` |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN`, `GROQ_API_KEY` | no | LLM providers; without them every feature uses its non-LLM path |
| `EXTRACTION_LLM_ENABLED` | no | read free-form chats with the LLM (default `false`) |
| `ASSISTANT_LLM_ENABLED` | no | let the LLM polish recap and order answers (default `false`) |
| `ASSISTANT_SPLIT_ENABLED` | no | split multi-request or unsure messages with the LLM (default `false`) |
| `ASSISTANT_DEADLINE_S` | no | deadline for one assistant answer in seconds (default 9) |
| `ENABLE_DOCS` | no | serve Swagger UI at `/docs` (default `false`) |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL`, `LANGFUSE_*` | no | tracing; off without both keys |

### Run with uv

```bash
uv sync                                    # service + dev dependencies
cp .env.example .env                       # then fill in AI_API_KEY and the rest
uv run uvicorn app.main:app --port 8001 --reload
curl http://localhost:8001/health
```

### Run with Docker

```bash
docker compose up --build -d          # reads .env; stops early if AI_API_KEY is missing
docker compose ps                     # STATUS should become healthy
curl http://localhost:8001/health/ready
docker compose down
```

Without Compose:

```bash
docker build -t sabana-ai .
docker run --rm -p 8001:8001 --env-file .env sabana-ai
```

The image installs only the service dependencies (`uv sync --locked --no-dev`) and runs as a non-root user.

### Research dependencies

Notebooks and some research scripts need the heavier `research` group (PyTorch, Transformers, pandas):

```bash
uv sync --group research
```

## Tests and evaluation

### Unit and API tests

```bash
uv run ruff check app tests scripts research
uv run pytest -q
```

### Chat extraction

```bash
uv run python scripts/make_split.py                       # train/validation/test split by chat
uv run python scripts/make_pairs.py --sample 20           # labelled (raw name, item) pairs
uv run python -m scripts.train_ranker                      # train the locked ranker on the training split
uv run python -m research.check_rule_parser               # rule parser against the labelled chats
uv run python -m research.extraction.evaluate_llm         # parser only, no LLM
uv run python -m research.extraction.evaluate_llm --llm   # parser + LLM, training and validation chats (needs LLM keys)
uv run python -m research.eval_p09_offline                # current ranker on chats already read by the LLM, no LLM call
```

Out-of-fold threshold tuning for the ranker is in `notebooks/05_model_b_ranker.ipynb`.

### Staff assistant

```bash
uv run python -m research.intent_classification.train_router   # out-of-fold evaluation of router candidates
uv run python -m research.arguments.evaluate                   # argument extraction on the training split
uv run python -m research.llm.evaluate_split --out /tmp/split_eval.json   # message splitter (needs LLM keys)
uv run python -m research.llm.compare_llm --repeats 1          # LLM answer comparison (needs LLM keys)
uv run python -m scripts.e2e_check --code <order code> --name <customer name>   # deployed service, real backend
```

### One-time test runs

These touch held-out data and record the result; run each **once**, after thresholds are locked, and never to tune anything:

```bash
uv run python -m scripts.eval_test                                          # ranker test set
uv run python -m research.intent_classification.train_router --test        # router test and typo sets
uv run python -m research.arguments.evaluate --test                        # argument extraction test set
uv run python -m research.extraction.evaluate_llm --llm --parts test --final-test   # casual chat test set
```

## API

Contract (endpoints, request and response formats, error codes): OpenAPI file `contracts/openapi.ai-service.yaml` in the `sabana-docs` repository (version 0.6.1). With `ENABLE_DOCS=true`, Swagger UI is served at `http://localhost:8001/docs`.

Deployed base URL: `https://sabana-ai.onrender.com`. Every endpoint except the health checks needs the API key.

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| GET | `/health` | none | liveness |
| GET | `/health/ready` | none | readiness (config and models loaded) |
| POST | `/v1/extract-order` | `X-API-Key` | chat text + catalog → booking draft |
| POST | `/v1/assistant/ask` | `X-API-Key` + `Authorization: Bearer <assistant token>` | staff question + catalog → answer, data card, buttons |

```bash
curl -X POST http://localhost:8001/v1/extract-order \
  -H "X-API-Key: $AI_API_KEY" -H "Content-Type: application/json" \
  -d '{
    "chat_text": "Halo mas, mau sewa tenda kap 4 besok, SB 2 biji",
    "today": "2026-12-19",
    "catalog_version": "2026-12-19T00:00:00Z",
    "catalog": [
      {"item_id": "TND-04", "name": "Tenda Tendaki Borneo / Java 4", "category": "Tenda", "capacity": "4-5 Orang"},
      {"item_id": "TDR-01", "name": "Sleeping Bag Polar Standar", "category": "Tidur"}
    ]
  }'
```

Errors share one shape, `{"code", "message", "details"}`.

## Failure handling

| Situation | Behaviour | What the user sees |
| --- | --- | --- |
| Missing or wrong API key | `401` | backend shows its own error |
| Invalid input (bad JSON, question over 500 characters, empty catalog) | `400` / `422` with field details | backend shows the validation message |
| LLM slow, failing, or free quota used up | gate moves to the next model; after the last one, the feature uses its non-LLM path | extraction: parser result with a warning; assistant: template answer |
| LLM reply invents a number or breaks the schema | reply discarded | template answer (assistant), parser result (extraction) |
| Backend data cannot be read | assistant answers with status `error` | "Data belum bisa diambil, coba lagi." |
| Assistant over its deadline (9 s) | remaining LLM steps skipped; alternatives have their own 2 s limit | answer without polishing or alternatives |
| AI service down | backend timeout (25 s) | manual booking form; the rest of the app keeps working |

## Limitations and future work

- **Retrieval (RAG)** is not used. Shop knowledge is structured data behind the backend, so the assistant calls backend read routes directly through its own client and composes answers from those results. Retrieval with embeddings and a vector store becomes worthwhile once there is unstructured knowledge to search (rental terms, gear care guides, past chats).
- Targets not yet met: the ranker's needs-review rate (0.308 vs 0.30). The production router (v3.1) has not been evaluated on a held-out set yet; its next test set comes from real staff questions. Known router weak spots: write commands written with affixed verbs next to an order code, off-topic questions that contain a date, and casual short phrasing that the router hands to the LLM splitter.
- Words that are neither catalog items nor known words, and customer names that look like brand names, cannot be told apart from text alone. Planned: let the extractor propose and verify candidates against backend data, and add a word-recognition layer before argument extraction.
- "Orders created today" reads the full order list, which fails once the shop has more than 2,000 orders; it needs a creation-date filter on the backend.
- Alternatives are rule-based (same category, kind, and capacity unit) and ignore sizes and price; a learned ranker with item embeddings is planned.
- All data is synthetic; numbers should be re-measured on real chats and real staff questions.

## Credits

The initial service skeleton was adapted from [Fastapi-AI-Production-Template](https://github.com/wahyudesu/Fastapi-AI-Production-Template) (MIT License). Synthetic chats were produced by the Sabana Data Science team. LLMs are served by [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/) and [Groq](https://console.groq.com/docs).
