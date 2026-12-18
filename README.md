# High-Throughput Event & Webhook Ingestion Gateway Under Traffic Spikes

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

```bash
pip install -r requirements-dev.txt && python -m pytest
cd terraform && terraform init -backend=false && terraform validate
```

## How to prove it works

- `pytest` covers signature tampering/replay, duplicates, stale events, poison pills and the limiter.
- `terraform validate`.

## Layout

```
src dirs   gateway
terraform/  infrastructure
tests/      unit tests
```

## License

MIT
