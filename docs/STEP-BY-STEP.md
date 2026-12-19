# High-Throughput Event & Webhook Ingestion Gateway Under Traffic Spikes: step-by-step guide

> Follow this document from top to bottom and you will have the whole project running on your own machine, understand every moving part, and know exactly what to change to build your own version. Commands are given for **Windows PowerShell** and for **macOS / Linux (bash)** wherever they differ.

## Contents

1. [What you are building](#what-you-are-building)
2. [Prerequisites](#prerequisites)
3. [Get the code](#get-the-code)
4. [Project map: what every file is for](#project-map-what-every-file-is-for)
5. [Set up your local environment](#set-up-your-local-environment)
6. [Build and understand it, step by step](#build-and-understand-it-step-by-step)
7. [Deploy the infrastructure](#deploy-the-infrastructure)
8. [Verify it works](#verify-it-works)
9. [How the CI pipeline protects you](#how-the-ci-pipeline-protects-you)
10. [Make it your own](#make-it-your-own)
11. [Troubleshooting](#troubleshooting)
12. [Clean up](#clean-up)
13. [Further reading](#further-reading)

## What you are building

Verified, idempotent, back-pressured webhook ingestion: signature checks at the edge, SQS buffering with DLQ, and workers that tolerate duplicates, reordering and poison pills.

**The problem it solves.** Payment callbacks, POS terminals and partner webhooks arrive in bursts. Partners retry on timeout and send events out of order, a malformed payload can crash workers repeatedly, and fast ingestion can overwhelm downstream systems.

![Architecture](architecture.svg)

*Figure 1: the architecture you will assemble. The same diagram, with a written walkthrough of every box and arrow, is in [architecture.md](architecture.md).*

| | |
|---|---|
| Difficulty | Intermediate |
| Time to reproduce | 3 to 5 hours including cloud deployment |
| What you need | Git, Python 3.11+, Terraform 1.5+, AWS CLI v2 |
| Cloud cost | Deploying the Terraform creates billable AWS resources; see [Clean up](#clean-up). Running the tests costs nothing. |

**How much has been verified.** The unit tests pass (6 tests on the last run). `terraform validate` passes for the Terraform in this repo, but it has **not** been applied to a real AWS account by the author, so read the plan carefully before you apply. Anything not listed here is a design described in the documentation rather than something measured.

## Prerequisites

Install each tool below, then run its check command. Every check should print a version number rather than an error.

| Tool | Windows (PowerShell) | macOS (Homebrew) | Check |
|---|---|---|---|
| Git | `winget install --id Git.Git -e` | `brew install git` | `git --version` |
| Python 3.12+ | `winget install --id Python.Python.3.12 -e` | `brew install python@3.12` | `python --version` |
| Terraform 1.6.0+ | `winget install --id Hashicorp.Terraform -e` | `brew install hashicorp/tap/terraform` | `terraform version` |
| AWS CLI v2 | `winget install --id Amazon.AWSCLI -e` | `brew install awscli` | `aws --version` |

On Linux use your package manager (`apt`, `dnf`, ...) or the vendor's download page for the same tools.

**An AWS account** is also required for the deployment steps. Create one at <https://aws.amazon.com>, then create an IAM user or SSO profile for yourself (do not use the root user for daily work), and configure it:

```bash
aws configure sso        # recommended: short-lived credentials
# or: aws configure         # access key + secret for an IAM user
aws sts get-caller-identity   # prints the account you are about to change
```
Always run that last command before `terraform apply`. It prints the account ID and ARN that Terraform will act on. **Never paste that account ID into a public repository, issue or screenshot.**

## Get the code

```bash
git clone https://github.com/Maarioon/High-Throughput-Event-Webhook-Ingestion-Gateway.git
cd High-Throughput-Event-Webhook-Ingestion-Gateway
```
Look around before you run anything:

```bash
ls            # macOS / Linux
dir           # Windows
```
## Project map: what every file is for

| Path | What it is |
|---|---|
| `.editorconfig` | Editor formatting rules |
| `.github/workflows/ci.yml` | GitHub Actions pipeline (lint, test, validate on every push and pull request) |
| `.gitignore` | Files Git must never track (virtualenvs, state, secrets) |
| `LICENSE` | MIT license |
| `README.md` | Project overview |
| `conftest.py` | pytest configuration so tests can import the project from the repo root |
| `docs/architecture.md` | Documentation |
| `docs/architecture.svg` | Architecture diagram (vector) |
| `gateway/__init__.py` | Package marker |
| `gateway/backpressure.py` | Concurrency limiter and sizing helper. |
| `gateway/processor.py` | Idempotent, version-aware event processing. |
| `gateway/signature.py` | Webhook signature verification: HMAC-SHA256 over '{timestamp}.{body}' with a replay window. |
| `requirements-dev.txt` | Python dependencies |
| `terraform/.terraform.lock.hcl` | Pinned provider checksums (commit this file) |
| `terraform/main.tf` | Terraform configuration (7 resources, 1 variables) |
| `terraform/versions.tf` | Terraform and provider version pins |
| `tests/__init__.py` | Package marker |
| `tests/test_core.py` | Unit tests (4 test functions) |

## Set up your local environment

**Step 1. Create an isolated Python environment** so this project's packages do not mix with anything else on your machine.

Windows PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```
If PowerShell refuses to run the script, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once and retry.

macOS / Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
```
Your prompt now starts with `(.venv)`. Everything you install from here stays inside this folder.

**Step 2. Install the dependencies.**

```bash
pip install -r requirements-dev.txt
```
`requirements-dev.txt` lists exactly what is needed:

```text
pytest>=8
```
**Step 3. Run the tests.** This is the quickest way to prove your environment is correct.

```bash
python -m pytest -v
```
What you should see: every test line ending in `PASSED`, and a final summary like:

```text
6 passed, 1 warning in 0.09s
```
## Build and understand it, step by step

This is the heart of the guide. Each step explains **what** you are building, **why** it is designed that way, and shows the real code from this repository so you can copy the approach for your own project.

### Step 1. API Gateway/ALB with WAF rate limits accepts requests; an HMAC signature with a...

**What and why.** API Gateway/ALB with WAF rate limits accepts requests; an HMAC signature with a timestamp window is verified before anything is queued.

**Implemented in Terraform.** This step is infrastructure, so it is built by these resources (see the full variable and resource tables in [Deploy the infrastructure](#deploy-the-infrastructure)):

| Resource | Name | Purpose |
|---|---|---|
| `aws_sqs_queue` | `dlq` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_sqs_queue` | `events` | SQS queue (message buffer, usually with a dead-letter queue) |

To build this step yourself: copy the resource blocks into your own `.tf` file, change the names, run `terraform validate`, then `terraform plan` and read the plan before applying.

**Checkpoint 1.** Re-read the files above and confirm you can explain what each one does before moving on. If a test fails, the failure message names the exact function and the expected value.

### Step 2. Verified events go to SQS (with a DLQ); a private Fargate consumer fleet processes them.

**What and why.** Verified events go to SQS (with a DLQ); a private Fargate consumer fleet processes them.

**Implemented in Terraform.** This step is infrastructure, so it is built by these resources (see the full variable and resource tables in [Deploy the infrastructure](#deploy-the-infrastructure)):

| Resource | Name | Purpose |
|---|---|---|
| `aws_sqs_queue` | `dlq` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_sqs_queue` | `events` | SQS queue (message buffer, usually with a dead-letter queue) |

To build this step yourself: copy the resource blocks into your own `.tf` file, change the names, run `terraform validate`, then `terraform plan` and read the plan before applying.

**Checkpoint 2.** Re-read the files above and confirm you can explain what each one does before moving on. If a test fails, the failure message names the exact function and the expected value.

### Step 3. Workers use a DynamoDB idempotency table plus per-entity version checks so duplicates...

**What and why.** Workers use a DynamoDB idempotency table plus per-entity version checks so duplicates and stale events are ignored.

**Implemented in Terraform.** This step is infrastructure, so it is built by these resources (see the full variable and resource tables in [Deploy the infrastructure](#deploy-the-infrastructure)):

| Resource | Name | Purpose |
|---|---|---|
| `aws_dynamodb_table` | `idempotency` | DynamoDB table |

To build this step yourself: copy the resource blocks into your own `.tf` file, change the names, run `terraform validate`, then `terraform plan` and read the plan before applying.

**Checkpoint 3.** Re-read the files above and confirm you can explain what each one does before moving on. If a test fails, the failure message names the exact function and the expected value.

### Step 4. A concurrency limiter caps in-flight work to what the downstream can take; malformed...

**What and why.** A concurrency limiter caps in-flight work to what the downstream can take; malformed payloads fail fast to the DLQ after `maxReceiveCount`.

**Implemented in Terraform.** This step is infrastructure, so it is built by these resources (see the full variable and resource tables in [Deploy the infrastructure](#deploy-the-infrastructure)):

| Resource | Name | Purpose |
|---|---|---|
| `aws_sqs_queue` | `dlq` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_sqs_queue` | `events` | SQS queue (message buffer, usually with a dead-letter queue) |

To build this step yourself: copy the resource blocks into your own `.tf` file, change the names, run `terraform validate`, then `terraform plan` and read the plan before applying.

**Checkpoint 4.** Re-read the files above and confirm you can explain what each one does before moving on. If a test fails, the failure message names the exact function and the expected value.

### Step 5. Supporting files that wire the pieces together

**What and why.** Supporting files that wire the pieces together

**Files for this step:** `gateway/backpressure.py`, `gateway/processor.py`, `gateway/signature.py`

`gateway/backpressure.py` explained: Concurrency limiter and sizing helper.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `Limiter` | class | `` | Methods: `try_acquire`, `release` |
| `visibility_timeout` | def | `(per_message_s: float, batch: int, safety: float=2.0) -> int` | SQS visibility timeout must exceed worst-case batch processing time or messages are redelivered mid-flight. |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `Limiter.__init__` (line 6)
  - **Takes** `max_in_flight` (`int`)
- `Limiter.try_acquire` (line 9)
  - **Decides on** `self.in_flight >= self.max`
  - **Updates state** `self.in_flight`
  - **Returns** `True`; `False`
- `Limiter.release` (line 15)
  - **Updates state** `self.in_flight`
- `visibility_timeout` (line 19): SQS visibility timeout must exceed worst-case batch processing time or messages are redelivered mid-flight.
  - **Takes** `per_message_s` (`float`), `batch` (`int`), `safety` (`float`)
  - **Returns** `int(per_message_s * batch * safety) + 1`

<details>
<summary><code>gateway/backpressure.py</code> (21 lines) &mdash; click to read the full file</summary>

```python
"""Concurrency limiter and sizing helper."""
from __future__ import annotations


class Limiter:
    def __init__(self, max_in_flight: int):
        self.max, self.in_flight = max_in_flight, 0

    def try_acquire(self) -> bool:
        if self.in_flight >= self.max:
            return False
        self.in_flight += 1
        return True

    def release(self) -> None:
        self.in_flight = max(0, self.in_flight - 1)


def visibility_timeout(per_message_s: float, batch: int, safety: float = 2.0) -> int:
    """SQS visibility timeout must exceed worst-case batch processing time or messages are redelivered mid-flight."""
    return int(per_message_s * batch * safety) + 1
```

</details>

`gateway/processor.py` explained: Idempotent, version-aware event processing.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `Permanent` | class | `(Exception)` | Payload can never succeed: send to DLQ without retrying. |
| `Processor` | class | `` | Methods: `handle` |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `Processor.__init__` (line 12)
  - **Updates state** `self.seen`, `self.state`
- `Processor.handle` (line 16)
  - **Takes** `raw` (`bytes`)
  - **Decides on** `eid in self.seen`; `cur is not None and cur['version'] >= version`
  - **Calls** `loads`, `Permanent`
  - **Returns** `'applied'`; `'duplicate'`; `'stale'`
  - **Raises** `Permanent(f'malformed event: {e}')`

<details>
<summary><code>gateway/processor.py</code> (29 lines) &mdash; click to read the full file</summary>

```python
"""Idempotent, version-aware event processing."""
from __future__ import annotations

import json


class Permanent(Exception):
    """Payload can never succeed: send to DLQ without retrying."""


class Processor:
    def __init__(self):
        self.seen: set[str] = set()
        self.state: dict[str, dict] = {}

    def handle(self, raw: bytes) -> str:
        try:
            ev = json.loads(raw)
            eid, entity, version = ev["id"], ev["entity"], int(ev["version"])
        except (ValueError, KeyError, TypeError) as e:
            raise Permanent(f"malformed event: {e}") from e
        if eid in self.seen:
            return "duplicate"
        self.seen.add(eid)
        cur = self.state.get(entity)
        if cur is not None and cur["version"] >= version:
            return "stale"
        self.state[entity] = {"version": version, "data": ev.get("data")}
        return "applied"
```

</details>

`gateway/signature.py` explained: Webhook signature verification: HMAC-SHA256 over '{timestamp}.{body}' with a replay window.

| Name | Kind | Signature | Notes |
|---|---|---|---|
| `sign` | def | `(secret: bytes, timestamp: int, body: bytes) -> str` | see source |
| `verify` | def | `(secret: bytes, timestamp: int, body: bytes, signature: str, now: int, tolerance: int=300) -> bool` | see source |

**Reading guide.** Read the code in this order; each entry says what the function takes, what it decides, what it calls and what it gives back, so you can follow the logic before reading the lines.

- `sign` (line 8)
  - **Takes** `secret` (`bytes`), `timestamp` (`int`), `body` (`bytes`)
  - **Calls** `hexdigest`, `new`, `encode`
  - **Returns** `hmac.new(secret, f'{timestamp}.'.encode() + body, hashlib.sha256).hexd`
- `verify` (line 12)
  - **Takes** `secret` (`bytes`), `timestamp` (`int`), `body` (`bytes`), `signature` (`str`), `now` (`int`), `tolerance` (`int`)
  - **Decides on** `abs(now - timestamp) > tolerance`
  - **Calls** `compare_digest`, `abs`, `sign`
  - **Returns** `hmac.compare_digest(sign(secret, timestamp, body), signature)`; `False`

<details>
<summary><code>gateway/signature.py</code> (15 lines) &mdash; click to read the full file</summary>

```python
"""Webhook signature verification: HMAC-SHA256 over '{timestamp}.{body}' with a replay window."""
from __future__ import annotations

import hashlib
import hmac


def sign(secret: bytes, timestamp: int, body: bytes) -> str:
    return hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def verify(secret: bytes, timestamp: int, body: bytes, signature: str, now: int, tolerance: int = 300) -> bool:
    if abs(now - timestamp) > tolerance:
        return False                                      # replay or clock skew
    return hmac.compare_digest(sign(secret, timestamp, body), signature)
```

</details>

**Checkpoint 5.** Run `python -m pytest -v` again; the tests that exercise these files must still pass. If a test fails, the failure message names the exact function and the expected value.

## Deploy the infrastructure

> **Read this first.** The commands below create real AWS resources in your account, and some of them cost money while they exist. `terraform plan` is free and changes nothing, so always run it and read it before `apply`. When you finish experimenting run `terraform destroy` (see [Clean up](#clean-up)).

### Terraform root: `terraform`

Files: `main.tf`, `versions.tf`. Providers: aws.

**Variables you can set**

| Variable | Type | Default | Meaning |
|---|---|---|---|
| `alert_email` | `string` | `"oncall@example.com"` | see the file |

**Resources it creates and why each exists**

| Resource | Name | Purpose |
|---|---|---|
| `aws_sqs_queue` | `dlq` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_sqs_queue` | `events` | SQS queue (message buffer, usually with a dead-letter queue) |
| `aws_dynamodb_table` | `idempotency` | DynamoDB table |
| `aws_sns_topic` | `oncall` | SNS topic for fan-out notifications |
| `aws_sns_topic_subscription` | `email` | Subscription that delivers a topic's messages |
| `aws_cloudwatch_metric_alarm` | `dlq` | CloudWatch alarm on a metric |
| `aws_cloudwatch_metric_alarm` | `age` | CloudWatch alarm on a metric |

**Step 1. Move into the folder and download the providers**

```bash
cd terraform
terraform init
```
`init` downloads the provider plugins and prepares the working directory. It is safe to run repeatedly.

**Step 2. Format and validate** (catches typos and wrong argument names without touching AWS)

```bash
terraform fmt -check
terraform validate
```
You should see `Success! The configuration is valid.`

**Step 3. (Optional) override variables.** Create `terraform.tfvars` next to the `.tf` files. It is git-ignored, so values stay private:

```hcl
alert_email = "oncall@example.com"
```
**Step 4. Preview the changes**

```bash
terraform plan -out tfplan
```
Read the list. `+` means create, `~` update in place, `-` destroy. On a first run you should see only `+` lines. If you see anything you do not understand, stop and ask before continuing.

**Step 5. Apply exactly the plan you reviewed**

```bash
terraform apply tfplan
```
**Step 6. Confirm the result**

```bash
terraform output
terraform state list
```
<details>
<summary><code>terraform/main.tf</code> (74 lines) &mdash; click to read the full file</summary>

```hcl
provider "aws" {
  region = "us-east-1"
}

variable "alert_email" {
  type    = string
  default = "oncall@example.com"
}

resource "aws_sqs_queue" "dlq" {
  name                      = "webhooks-dlq"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_sqs_queue" "events" {
  name                       = "webhooks"
  visibility_timeout_seconds = 61
  sqs_managed_sse_enabled    = true
  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = 3
  })
}

resource "aws_dynamodb_table" "idempotency" {
  name         = "webhook-idempotency"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "event_id"
  attribute {
    name = "event_id"
    type = "S"
  }
  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
}

resource "aws_sns_topic" "oncall" {
  name = "webhook-oncall"
}

resource "aws_sns_topic_subscription" "email" {
  topic_arn = aws_sns_topic.oncall.arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_cloudwatch_metric_alarm" "dlq" {
  alarm_name          = "webhooks-dlq-not-empty"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateNumberOfMessagesVisible"
  dimensions          = { QueueName = aws_sqs_queue.dlq.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 1
  threshold           = 0
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = [aws_sns_topic.oncall.arn]
}

resource "aws_cloudwatch_metric_alarm" "age" {
  alarm_name          = "webhooks-backlog-age"
  namespace           = "AWS/SQS"
  metric_name         = "ApproximateAgeOfOldestMessage"
  dimensions          = { QueueName = aws_sqs_queue.events.name }
  statistic           = "Maximum"
  period              = 60
  evaluation_periods  = 3
  threshold           = 300
  comparison_operator = "GreaterThanThreshold"
  alarm_actions       = [aws_sns_topic.oncall.arn]
}
```

</details>

<details>
<summary><code>terraform/versions.tf</code> (9 lines) &mdash; click to read the full file</summary>

```hcl
terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.60"
    }
  }
}
```

</details>

## Verify it works

The tests are the executable specification of the behaviour. Run them all, then one file or one test while you work:

```bash
python -m pytest -v
python -m pytest tests/ -k <word-in-test-name> -v
```
| Test file | Test | What it proves |
|---|---|---|
| `tests/test_core.py` | `test_signature_accepts_valid_rejects_tamper_and_replay` | Signature accepts valid rejects tamper and replay. |
| `tests/test_core.py` | `test_duplicates_and_stale_events` | Duplicates and stale events. |
| `tests/test_core.py` | `test_poison_pills_are_permanent` | Poison pills are permanent. |
| `tests/test_core.py` | `test_limiter_and_visibility` | Limiter and visibility. |

To see that a test genuinely protects behaviour, break the code on purpose (for example change a threshold constant), run the tests, watch the matching test fail with a clear message, then undo the change.

**Further checks suggested by the project:**

- `pytest` covers signature tampering/replay, duplicates, stale events, poison pills and the limiter.
- `terraform validate`.

## How the CI pipeline protects you

`.github/workflows/ci.yml` runs automatically on every push and pull request on GitHub, so nobody can merge code that breaks the checks. Its steps, in order:


Open the **Actions** tab of your fork to watch it run. A red cross means a step failed; click it to read the log, fix the cause locally with the same command, and push again.

<details>
<summary><code>.github/workflows/ci.yml</code> (28 lines) &mdash; click to read the full file</summary>

```yaml
name: ci
on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.12", cache: pip }
      - run: pip install -r requirements-dev.txt
      - run: python -m pytest -q

  terraform:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: hashicorp/setup-terraform@v3
        with: { terraform_version: 1.9.8 }
      - run: terraform -chdir=terraform fmt -check -recursive
      - run: terraform -chdir=terraform init -backend=false -input=false
      - run: terraform -chdir=terraform validate
```

</details>

## Make it your own

Follow this checklist to turn the project into your own, not a copy of mine:

1. **Fork or copy.** Click *Fork* on GitHub (or `git clone` then delete `.git` and run `git init`) so history starts clean.
2. **Rename identifiers.** Search for the project's resource and package names and replace them with yours: `git grep -n "<old-name>"`.
3. **Set your own values.** Put your region, domain names and sizing in `terraform.tfvars`; nothing account-specific is committed. Never commit state files or credentials.
4. **Change one resource at a time.** Edit a `.tf` file, run `terraform plan`, read the diff, apply, and commit. Small steps are easy to roll back.
5. **Keep the tests green.** They are your safety net when you change thresholds, schemas or rules.
6. **Update the diagram** in `docs/architecture.svg` and the notes in `docs/architecture.md` whenever the design changes, so the documentation stays true.
7. **Never commit secrets or account IDs.** Use environment variables or a secret manager; `.gitignore` already excludes common secret files.

### Design decisions you should understand before changing anything

| Challenge | Approach |
|---|---|
| Duplicates / out-of-order | Event id dedupe plus `version` compare so stale updates never overwrite newer state |
| Poison pills | Unparseable payloads are classified `permanent` and routed to DLQ without retry storms |
| Downstream backpressure | Limiter + visibility timeout > processing time x batch size |

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `python` is not recognized | Python not on PATH | Reinstall and tick *Add python.exe to PATH*; or use `py` on Windows |
| `ModuleNotFoundError` when running tests | Virtual environment not active or dependencies not installed | Activate `.venv`, then re-run the install command |
| PowerShell: *running scripts is disabled* | Execution policy | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| `pytest` collects 0 tests | Wrong directory | Run it from the repository root, where `conftest.py` lives |
| `Error: No valid credential sources found` | AWS credentials missing or expired | `aws sso login` or `aws configure`, then `aws sts get-caller-identity` |
| `AccessDenied` during apply | The IAM identity lacks permission | Attach the permissions the failing service needs; the message names the action |
| `BucketAlreadyExists` / name taken | S3 and some other names are global | Add a unique suffix variable to the name |
| `Error acquiring the state lock` | A previous run was interrupted | Confirm nobody else is running, then `terraform force-unlock <ID>` |
| Plan wants to destroy something unexpectedly | Resource renamed or moved | Use `terraform state mv` or a `moved` block instead of recreating |
| Provider download fails (`PROTOCOL_ERROR`, timeout) | Flaky network | Re-run `terraform init`; set `TF_PLUGIN_CACHE_DIR` to cache providers |

## Clean up

Destroy cloud resources as soon as you finish so they stop costing money:

```bash
terraform destroy
```
Review the list, type `yes`, and wait. Afterwards check the AWS console (or `terraform state list`, which should be empty). Some resources such as KMS keys are scheduled for deletion after a waiting period; that is normal.

Leave the Python environment with `deactivate` and delete the `.venv` folder when you no longer need it.

## Further reading

- [Terraform AWS provider docs](https://registry.terraform.io/providers/hashicorp/aws/latest/docs)
- [pytest documentation](https://docs.pytest.org/)
- [AWS documentation](https://docs.aws.amazon.com/)
- [GitHub Actions documentation](https://docs.github.com/actions)

- Architecture write-up for this repo: [architecture.md](architecture.md)

