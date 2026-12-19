# High-Throughput Event & Webhook Ingestion Gateway Under Traffic Spikes

> **New here? Start with the [step-by-step guide](docs/STEP-BY-STEP.md)** and the **[hands-on walkthrough](docs/WALKTHROUGH.md).** The guide walks through prerequisites, setup, building each component, deploying, verifying, troubleshooting and adapting the project to your own.

Verified, idempotent, back-pressured webhook ingestion: signature checks at the edge, SQS buffering with DLQ, and workers that tolerate duplicates, reordering and poison pills.

![Architecture](docs/architecture.svg)

## Problem

Payment callbacks, POS terminals and partner webhooks arrive in bursts. Partners retry on timeout and send events out of order, a malformed payload can crash workers repeatedly, and fast ingestion can overwhelm downstream systems.

## Architecture

- API Gateway/ALB with WAF rate limits accepts requests; an HMAC signature with a timestamp window is verified before anything is queued.
- Verified events go to SQS (with a DLQ); a private Fargate consumer fleet processes them.
- Workers use a DynamoDB idempotency table plus per-entity version checks so duplicates and stale events are ignored.
- A concurrency limiter caps in-flight work to what the downstream can take; malformed payloads fail fast to the DLQ after `maxReceiveCount`.

| Component | Role |
|---|---|
| `gateway/signature.py` | HMAC-SHA256 verification with replay window and constant-time compare |
| `gateway/processor.py` | Idempotent, version-aware event handling and poison-pill classification |
| `gateway/backpressure.py` | Concurrency limiter and batch-size calculator |
| `terraform/` | Queue + DLQ, idempotency table, DLQ alarm and SNS topic |

## Operational challenges and how this design handles them

| Challenge | Approach |
|---|---|
| Duplicates / out-of-order | Event id dedupe plus `version` compare so stale updates never overwrite newer state |
| Poison pills | Unparseable payloads are classified `permanent` and routed to DLQ without retry storms |
| Downstream backpressure | Limiter + visibility timeout > processing time x batch size |

## Getting started

Full detail, with Windows and macOS/Linux commands, expected output and troubleshooting, is in the [step-by-step guide](docs/STEP-BY-STEP.md). The short version:

1. Install Git and Python 3.11+ (add Docker Desktop and Terraform if the guide's prerequisites list them).
2. Clone and enter the repo: `git clone https://github.com/Maarioon/High-Throughput-Event-Webhook-Ingestion-Gateway.git` then `cd` into it.
3. Create and activate a virtual environment: `python -m venv .venv` then `.\.venv\Scripts\Activate.ps1` (Windows) or `source .venv/bin/activate` (macOS/Linux).
4. Install and test:

```bash
pip install -r requirements-dev.txt && python -m pytest
cd terraform && terraform init -backend=false && terraform validate
```

5. Continue with *Build and understand it, step by step* in the guide to run the stack, deploy and adapt it.

## How to prove it works

- `pytest` covers signature tampering/replay, duplicates, stale events, poison pills and the limiter.
- `terraform validate`.

## Layout

Every tracked file and what it is for (the step-by-step guide explains each one in depth):

| Path | What it is |
|---|---|
| `.github/workflows/ci.yml` | GitHub Actions pipeline (lint, test, validate on every push and pull request) |
| `README.md` | Project overview |
| `conftest.py` | pytest configuration so tests can import the project from the repo root |
| `docs/architecture.md` | Documentation |
| `gateway/backpressure.py` | Concurrency limiter and sizing helper. |
| `gateway/processor.py` | Idempotent, version-aware event processing. |
| `gateway/signature.py` | Webhook signature verification: HMAC-SHA256 over '{timestamp}.{body}' with a replay window. |
| `requirements-dev.txt` | Python dependencies |
| `terraform/main.tf` | Terraform configuration (7 resources, 1 variables) |
| `terraform/versions.tf` | Terraform and provider version pins |
| `tests/test_core.py` | Unit tests (4 test functions) |

## License

MIT
