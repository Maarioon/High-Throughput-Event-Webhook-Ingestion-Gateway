# Hands-on walkthrough: receive webhooks safely at high volume

When another system (a payment provider, GitHub, a partner) sends you webhooks, four things go wrong in practice: **attackers forge requests**, **old requests get replayed**, the sender **delivers the same event twice** (or out of order), and a **traffic spike overwhelms your processing**. This project handles each with a small tested module and provides the queue-based AWS foundation (SQS, a dead-letter queue, an idempotency table, alarms).

Time: about 75 minutes. Python 3.11+ locally; Terraform 1.6+ and a lab AWS account for the cloud part.

---

## The design

```
sender -> [HTTP endpoint] verify signature -> put on SQS queue -> 200 OK immediately
SQS -> workers (bounded concurrency) -> Processor.handle (idempotent, version-aware)
failures -> retried up to 3 times -> dead-letter queue -> alarm -> on-call
```

The endpoint does the cheap, safe things (authenticate, enqueue, acknowledge). The slow work happens behind the queue, so a traffic spike makes the queue longer, not the endpoint slower.

---

## Step 1. Tests

```powershell
git clone https://github.com/Maarioon/High-Throughput-Event-Webhook-Ingestion-Gateway.git
cd High-Throughput-Event-Webhook-Ingestion-Gateway
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q
```

## Step 2. Verify the signature (`gateway/signature.py`)

The sender computes **HMAC-SHA256** over `"{timestamp}.{body}"` with a shared secret and sends the timestamp and the hex signature. `verify(secret, timestamp, body, signature, now, tolerance=300)` recomputes it and compares with `hmac.compare_digest` (constant-time, so an attacker cannot guess the signature byte by byte through timing). It also rejects timestamps more than 300 seconds from now, which stops **replay** of a captured request. Real run (secret `whsec_demo`, timestamp 1000):

```text
signature length                     64 hex characters
correct, now = 1100 (100 s later)    True
correct, now = 1400 (400 s later)    False   (outside the 300 s window: replay)
body changed after signing           False
wrong secret                         False
```

Always verify against the **raw bytes** of the body as received, before any JSON parsing: re-serialising JSON changes bytes and breaks the signature.

## Step 3. Process idempotently and in order (`gateway/processor.py`)

`Processor.handle(raw)` parses the event (`id`, `entity`, `version`, optional `data`) and returns:

- `applied`: new event, newer than what we hold,
- `duplicate`: this event `id` was already seen (delivered twice),
- `stale`: an older or equal `version` of the same entity arrived late (out of order); it must not overwrite newer state.

Real run of four events for entity `o`:

```text
id 1, version 1  -> applied
id 1, version 1  -> duplicate
id 2, version 3  -> applied
id 3, version 2  -> stale          (version 2 arrived after version 3)
```

A malformed event raises `Permanent` (invalid JSON, or a missing field such as `entity`), which means "retrying will never help". The worker should send those straight to the DLQ instead of burning its three retries:

```text
b"not json"        -> Permanent: malformed event: Expecting value: line 1 column 1 (char 0)
{"id":"x"}         -> Permanent: malformed event: 'entity'
```

In production the `seen` set and `state` dictionary live in DynamoDB (the `webhook-idempotency` table with TTL on `expires_at`, using a conditional put on `event_id`), because workers are many processes and memory is not shared.

## Step 4. Limit concurrency and size timeouts (`gateway/backpressure.py`)

`Limiter(max_in_flight)` caps parallel work: with a cap of 2, three `try_acquire()` calls give `[True, True, False]`, and after one `release()` the next succeeds. Reject (or leave on the queue) rather than overload a downstream database.

`visibility_timeout(per_message_s, batch, safety=2.0)` computes the **SQS visibility timeout** you need: it must exceed the worst-case time to process a batch, or SQS hands the same messages to another worker while the first is still working (duplicate processing). Real values: `0.5 s x 10 messages` gives `11`; `6 s x 10` gives `121`; `0.1 s x 1` gives `1`. The Terraform sets `61`, which corresponds to about 3 s per message for a batch of 10 with the 2x safety factor; if your handler is slower, raise it.

## Step 5. The infrastructure (`terraform/main.tf`)

| Resource | Purpose |
|---|---|
| `aws_sqs_queue.events` `webhooks` | Main queue, encrypted, visibility timeout 61 s, `maxReceiveCount = 3` then to the DLQ |
| `aws_sqs_queue.dlq` `webhooks-dlq` | Dead-letter queue keeping failed events for 14 days |
| `aws_dynamodb_table.idempotency` | `event_id` key, on-demand, TTL on `expires_at` so old IDs expire |
| `aws_sns_topic.oncall` + email subscription | Where alarms go (`alert_email`, default is a placeholder: set yours and confirm the subscription) |
| Alarm `webhooks-dlq-not-empty` | Any visible message in the DLQ pages someone |
| Alarm `webhooks-backlog-age` | Oldest message older than 300 s for 3 minutes means workers are not keeping up |

Two alarms because they catch different failures: the DLQ alarm catches *bad events*, the age alarm catches *a slow or stopped consumer*.

Not included: the HTTP endpoint (API Gateway or a Lambda function URL that verifies the signature and calls `SendMessage`) and the worker. Both are small once these modules exist.

```powershell
aws sso login
cd terraform
terraform init
terraform validate
terraform plan -var alert_email=you@yourdomain.com -out tfplan
terraform apply tfplan
```

## Step 6. Try the failure path

```powershell
$q = aws sqs get-queue-url --queue-name webhooks --query QueueUrl --output text
aws sqs send-message --queue-url $q --message-body "not json"
```

Receive it three times without deleting (or let a worker raise errors). After the third receive it appears in `webhooks-dlq`, and the DLQ alarm emails you.

## Exercises

1. Build the signature-verifying Lambda and test it with `sign()` from this repo.
2. Rotate secrets: accept two secrets during a rotation window.
3. Replace the in-memory `Processor` state with DynamoDB conditional writes.
4. Add per-sender rate limits using the `Limiter` idea keyed by sender ID.
5. Make the Processor skip the `seen` update until the state write succeeds (so a crash between them does not lose the event).

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| Valid webhooks fail verification | Body re-serialised, or clock skew over 300 s | Verify on raw bytes; sync clocks (NTP) |
| Events processed twice | Visibility timeout too short | Use `visibility_timeout()`; keep handlers idempotent |
| Old data overwrites new | No version check | Use `Processor`'s version rule |
| No alarm email | SNS subscription unconfirmed | Click the confirmation link |

## Clean up

`terraform destroy`.
