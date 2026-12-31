# API errors

Every error has the same shape, based on [RFC 9457](https://www.rfc-editor.org/rfc/rfc9457), with the content type `application/problem+json`:

```json
{
  "type": "https://github.com/DevNSKU/claims-copilot/blob/main/docs/errors.md#not_found",
  "title": "Not Found",
  "status": 404,
  "detail": "Claim 7f1c0c52-3b0e-4c57-9d1e-2f6f0a1b2c3d was not found.",
  "instance": "/api/v1/claims/7f1c0c52-3b0e-4c57-9d1e-2f6f0a1b2c3d",
  "code": "not_found"
}
```

Use `code` in programs. `detail` is written for people and can change.

## bad_request

**Status 400.** The request body could not be read, for example because it is not valid UTF-8. Send JSON encoded as UTF-8.

## unauthorized

**Status 401.** The request has no valid API key. Send `Authorization: Bearer <key>`.

## forbidden

**Status 403.** Your key is valid, but your role does not allow this. Only an adjuster can work on claims, and only an admin can manage users.

## not_found

**Status 404.** The claim, the policy or the address does not exist, or the claim has no document to download. Check the claim ID or policy number and the path.

## method_not_allowed

**Status 405.** The address exists but does not support this method, for example `DELETE` on a claim. Claims cannot be deleted.

## wrong_status

**Status 409.** The claim's status does not allow this. For example, a document can be read only while its claim is `RECEIVED`, and only a `PROPOSED` claim can be decided.

## no_document

**Status 409.** The claim was not started from a file, so there is nothing to read.

## stale_proposal

**Status 409.** The decision names a proposal that is not the latest one. Look at the latest proposal, then decide.

## already_running

**Status 409.** The assistant is already working on this claim. Wait until it finishes.

## version_mismatch

**Status 412.** Someone changed the claim after you opened it. Get the claim again and check it before you change it.

## request_too_large

**Status 413.** The whole request is larger than the API accepts. A file can be up to 5 MB.

## document_too_large

**Status 413.** The file is over 5 MB, 50 pages or 100,000 characters. Send a smaller file.

## document_wrong_type

**Status 415.** The file is not a PDF or plain UTF-8 text. The API looks at the content of the file, not its name.

## document_unreadable

**Status 422.** The PDF is damaged. Export it again and send the new copy.

## document_locked

**Status 422.** The PDF has a password or restrictions. Send a copy without protection.

## document_no_text

**Status 422.** The file has no text. Scanned pages and photos cannot be read yet.

## idempotency_key_reused

**Status 422.** This `Idempotency-Key` was already used for a different request. Use a new key for a new claim, and the same key only to send the same request again.

## decision_refused

**Status 422.** The decision does not fit the claim, for example because the shares are not set, nothing is payable, or a reason is needed. `detail` says what to change.

## validation_error

**Status 422.** One or more values are missing or not allowed. `errors` lists each problem:

```json
"errors": [
  { "field": "reported_amount", "message": "Input should be greater than 0" },
  { "field": "payees", "message": "payee shares must add up to 100, got 90" }
]
```

Correct those fields and send the request again.

## internal_server_error

**Status 500.** Something unexpected went wrong. The response does not include the cause; it is in the server logs.

## service_unavailable

**Status 503.** The API cannot reach the database. Try again shortly. Sending a decision again with the same `Idempotency-Key` never pays twice. With Docker Compose, check the database with `docker compose ps`.

## ai_unavailable

**Status 503.** The AI could not be used, for example because it did not answer in time or the API has no Claude credentials. The claim has not changed. With a local model, `detail` says what to do, such as starting Ollama. For other causes, see the server logs.
