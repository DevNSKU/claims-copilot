# API

The app has a REST API under `/api/v1`. The running app also shows every field at http://localhost:8011/docs. This page explains how the calls fit together.

## Basics

- **Sign in:** send `Authorization: Bearer <key>` with every call. Only `/health` works without a key.
- **Money** is text, such as `"2100.00"`, so that no cent is lost to rounding.
- **Dates** look like `2026-07-10`. Times are in UTC.
- **Lists** use `limit` and `offset`, and return `items` and `total`.
- **Errors** all have the same shape. See [errors.md](errors.md).

Two headers prevent accidents:

| Header | Used for | Why |
|---|---|---|
| `Idempotency-Key` | New claims (optional) and decisions (required) | Use a new random value for each new request, and the same value to retry. A retry returns the first result and pays nothing again |
| `If-Match` | Corrections (required) | Send the version you looked at, such as `"3"`. If someone changed the claim since then, nothing is saved |

## Endpoints

"Everyone" means every role with a valid key.

| Call | Does | Who |
|---|---|---|
| `POST /api/v1/claims/upload` | Start a claim from a PDF or text file | Adjuster |
| `POST /api/v1/claims` | Start a claim with typed details | Adjuster |
| `GET /api/v1/claims` | List claims. Filter with `status`, search with `q` | Everyone |
| `GET /api/v1/claims/summary` | Count claims by status | Everyone |
| `GET /api/v1/claims/{claim_id}` | Get one claim. Its version is in the `ETag` header | Everyone |
| `GET /api/v1/claims/{claim_id}/document` | Download the original file | Everyone |
| `PATCH /api/v1/claims/{claim_id}/fields` | Correct details, with a reason | Adjuster |
| `POST /api/v1/claims/{claim_id}/extraction` | Only read the letter, and wait for the answer | Adjuster |
| `POST /api/v1/claims/{claim_id}/assessments` | Read, check and suggest, in the background | Adjuster |
| `GET /api/v1/claims/{claim_id}/assessments/{assessment_id}` | See how far the assistant is | Everyone |
| `GET /api/v1/claims/{claim_id}/proposal` | Get the latest suggestion | Everyone |
| `POST /api/v1/claims/{claim_id}/decision` | Approve, reject or ask for information | Adjuster |
| `GET /api/v1/claims/{claim_id}/payments` | List the payment records | Everyone |
| `GET /api/v1/claims/{claim_id}/audit` | Get the history and the AI cost | Everyone |
| `GET /api/v1/policies/{policy_number}` | Get a policy | Everyone |
| `GET /api/v1/policy-forms/{form_code}/clauses` | Search the policy wording with `q` | Everyone |
| `GET /health` | Check the app and its database | No key needed |

Users are managed on the Users page. There is no API for it.

## From letter to payment

Start the app as the [README](../README.md#run-it) says, then run these in the project folder. They need `jq`.

```bash
API=http://localhost:8011/api/v1
AUTH="Authorization: Bearer demo-adjuster-key"
```

**1. Upload the letter.** The answer is `201` with a new claim in the status `RECEIVED`.

```bash
CLAIM=$(curl -s -H "$AUTH" -F file=@data/claims/claim-003.pdf $API/claims/upload | jq -r .id)
```

**2. Start the assistant.** The answer is `202`: the work goes on in the background.

```bash
RUN=$(curl -s -X POST -H "$AUTH" $API/claims/$CLAIM/assessments | jq -r .id)
```

**3. Ask how far it is.** Repeat this until `status` is `succeeded` or `failed`.

```bash
curl -s -H "$AUTH" $API/claims/$CLAIM/assessments/$RUN | jq '{status, step, error}'
```

**4. Look at the suggestion.** A claim that needs information may have no suggestion, and then the answer is `404`.

```bash
curl -s -H "$AUTH" $API/claims/$CLAIM/proposal | jq '{version, outcome, reason, amounts, split, citations, warnings}'
```

**5. Decide.** This letter names two payees but not their shares, so the adjuster sets them. A `split` that differs from the suggestion needs a `reason`.

```bash
curl -s -X POST -H "$AUTH" -H "Content-Type: application/json" -H "Idempotency-Key: $(uuidgen)" \
  -d '{
    "action": "approve",
    "proposal_version": 1,
    "reason": "The repair bill names both.",
    "split": [
      {"name": "Amara Fofana", "role": "insured", "share_percent": "40"},
      {"name": "Example Builders", "role": "contractor", "share_percent": "60"}
    ]
  }' $API/claims/$CLAIM/decision | jq '{status: .claim.status, payments: [.payments[] | {payee_name, amount}]}'
```

The amount is not in the request. It always comes from the suggestion that the adjuster looked at.

**6. Read the history.**

```bash
curl -s -H "$AUTH" $API/claims/$CLAIM/audit | jq '.items[] | {at, actor_kind, actor_name, action}'
```

## Status codes

| Code | Meaning |
|---|---|
| 200 | Done, or a retry of something already done |
| 201 | Created |
| 202 | Started, and still working |
| 401, 403 | No valid key, or a role that may not do this |
| 404 | Not found |
| 409 | The claim is not in the right state |
| 412 | Someone changed the claim first |
| 413, 415, 422 | The file or the values cannot be used |
| 503 | The database or the AI cannot be used |
