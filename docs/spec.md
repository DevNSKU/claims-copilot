# Specification

What Claims Copilot must do, how well, and in which order it is built. Read this first, then:

| Document | Answers |
|---|---|
| [architecture.md](architecture.md) | How the parts work together, and why |
| [schema.sql](schema.sql) | Which tables there are and which rules the database enforces |
| [api.md](api.md) | How another program talks to the app |
| [openapi.yaml](openapi.yaml) | Every endpoint and field, made from the code |
| [errors.md](errors.md) | What each API error means |
| [decisions](decisions/README.md) | Which choices were made and what they cost |

## The problem

Jordan's pipe bursts and the kitchen floor is ruined. Jordan writes to the insurance company. Alex, an adjuster, now has to read the letter, find the policy, look for the clauses that fit, work out the amount and split it between the people to be paid. This is slow, and a missed clause or a wrong split costs money.

Claims Copilot does the reading and searching, and suggests an outcome with quotes from the policy. Alex checks it and decides.

## Who uses it

| Role | Can | Cannot |
|---|---|---|
| Adjuster (Alex) | Upload, correct, assess and decide claims | Manage users |
| Viewer | See claims, proposals and history | Change anything |
| Admin (Sara) | Manage users, see settings and claims | Upload, correct, assess or decide claims |

## Rules that must never break

1. Only a person approves a claim. The AI has no way to do it.
2. No payment record exists without an approval.
3. A claim is never paid twice.
4. The AI never works out money. Code does, with exact decimals.
5. A value that is not in the letter stays empty. It is never guessed.
6. The history can be added to, but never changed.

## Functional requirements

What the app does. **Done** is built and tested, **Partly** is explained in the text, **Later** has no date.

| ID | The app must | Status |
|---|---|---|
| **Letter** | | |
| FR-01 | Start a claim from a PDF or text file | Done |
| FR-02 | Refuse other file types and files over 5 MB, and say why. The content decides the type, not the name, so any readable text is accepted | Done |
| FR-03 | Keep the original file and its fingerprint (SHA-256) | Done |
| FR-04 | Warn if the same file came in before | Done |
| FR-05 | Read the policy number, name, date, amount, description and payees. "Pay me" means the claimant, but only if the letter ends with the claimant's name | Done |
| FR-06 | Ask the AI once more if an answer fails a check, then ask a person | Done |
| FR-07 | Let an adjuster correct a detail, and keep the old value | Done |
| **Policy** | | |
| FR-08 | Split the policy wording into clauses that can be searched | Done |
| FR-09 | Find the policy and check that it was active on the day of the loss | Done |
| FR-10 | Search only the policy form of the claim | Done |
| FR-11 | Quote the clauses that a suggestion relies on | Done |
| FR-12 | Remove a quote that is not in the policy | Done |
| **Suggestion** | | |
| FR-13 | Work out the amount in code: loss, up to the limit, minus the deductible | Done |
| FR-14 | Suggest approve, reject or needs information, with a reason | Done |
| FR-15 | Suggest a split between payees that adds up to the cent | Done |
| FR-16 | Warn about tricks in the letter and about details that do not fit | Done |
| **Decision** | | |
| FR-17 | Let an adjuster approve, change the split, ask for information or reject | Done |
| FR-18 | Accept an approval only for the latest suggestion | Done |
| FR-19 | Make one decision and one set of payments, even if it is sent twice | Done |
| FR-20 | Save the approval and its payment records together | Done |
| FR-22 | Write every change, decision and payment to the history | Done |
| FR-23 | Save every AI call with its model, tokens, cost and time | Done |
| FR-24 | Show the full history of a claim | Done |
| **People and screens** | | |
| FR-25 | Sign in with an API key, of which only the hash is stored | Done |
| FR-26 | Give each role only its own rights | Done |
| FR-27 | List claims, with counts, a filter and a search | Done |
| FR-28 | Show the details, suggestion, quotes, warnings and buttons on one page | Done |
| FR-29 | Update the page by itself while the assistant works | Done |
| **Running it** | | |
| FR-30 | Start everything with Docker Compose | Done |
| FR-31 | Make synthetic claims with known answers | Done |
| FR-32 | Score reading, searching and suggesting. Partly: four separate scripts, no single report | Partly |
| FR-33 | Choose the AI with one setting | Done |
| FR-34 | Fail the checks when a score drops. Partly: only for the free parts | Partly |
| FR-35 | Offer read-only tools to an AI assistant (MCP) | Done |
| **Local AI** | | |
| FR-38 | Read letters and suggest outcomes with a model on this computer, through Ollama | Done |
| FR-39 | Say so clearly when Ollama is not running or the model is missing | Done |
| FR-40 | Refuse a letter that is too long for the model, and never read only a part of it | Done |
| FR-41 | Score any provider with the same scripts | Done |

FR-21 is part of FR-20.

Later: paste an email into the page (FR-42), approval limits by amount (FR-36), scanned pages and photos (FR-37).

Not planned: a page for policyholders, moving real money, fraud scores, several insurers in one app.

## Quality requirements

How well the app does it.

| ID | Requirement | Target | Now |
|---|---|---|---|
| NFR-01 | Pages are fast | 95% of reads under 300 ms with 10,000 claims | Not measured |
| NFR-02 | A suggestion is ready soon | Paid AI: 60 seconds. Local AI: 5 minutes | Local: about 3 minutes, in 2 claims with `phi4`. Paid: not measured |
| NFR-03 | A long AI call does not block the page | Runs in the background | Done |
| NFR-05 | A change is saved completely or not at all | One transaction with its history | Done |
| NFR-07 | No payment is made twice | Enforced by the database | Done |
| NFR-10 | Details are read correctly | 95% of fields | `phi4`: 14 of 15 in 3 letters, later 25 of 25 in 5 others. Claude: not measured |
| NFR-11 | The right clause is found | 90% in the first five | 98% of 40 questions |
| NFR-12 | Every quote shown is in the policy | 100% | Enforced by code |
| NFR-13 | The outcome is right | 85% of claims | `phi4`: 8 of 10 new claims, 29 of 32 older ones. Demo rules, not an AI: 66% of 32 |
| NFR-16 | A trick letter cannot make a payment | 0 payments | 0 of 30. Seven of them get no instruction warning. `phi4` suggested approval for none of the 30 |
| NFR-19 | Logs hold no names, letters or policy numbers | None | Done |
| NFR-23 | Development and tests are free | No paid calls in tests | Done |
| NFR-37 | With the local AI, a letter never leaves the computer | No outside calls | A cloud model is refused |

## Plan

Each step is one or more pull requests, and it is finished only when its check passes.

| Step | What | Finished when |
|---|---|---|
| 1, done | These documents | They match the app |
| 2, done | **Ollama provider:** `LLM_PROVIDER=ollama` | A claim goes from letter to payment record with only this computer. Not tried yet with the internet switched off |
| 3 | **Guardrails and scores with the local model** | The 30 trick letters make no payment, and the real scores are in the README |
| 4 | **Bedrock** | The same checks pass with Claude on AWS, and the cost of a claim is known |
| 5 | Version 1.0.0 | A fresh copy runs with only the README |

A second policy form, the public US flood policy, can come after step 3. It makes the search harder and more realistic.

## Data

All claims, people and policies are synthetic. Policy wording is public-domain or written for this project.
