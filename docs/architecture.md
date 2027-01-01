# Architecture

How Claims Copilot works, also with a local AI (Ollama). What it must do is in [spec.md](spec.md).

## The whole picture

```mermaid
flowchart LR
    person["Adjuster, viewer or admin<br>(browser)"] --> pages
    program["Another program"] --> rest
    assistant["AI assistant"] --> mcp["MCP server<br>(read only)"] --> rest
    subgraph app["The app (FastAPI, Python)"]
        pages["Web pages"]
        rest["REST API"]
        assess["Assistant<br>read, check, suggest"]
        search["Policy search<br>words and meaning"]
        guards["Guardrails<br>checks in code"]
        pages --> assess
        rest --> assess
        assess --> search
        assess --> guards
    end
    app --> db[("PostgreSQL<br>with pgvector")]
    assess --> choice{"LLM_PROVIDER"}
    choice --> demo["demo<br>fixed rules, free"]
    choice --> ollama["ollama<br>on this computer, free"]
    choice --> bedrock["bedrock<br>Claude on AWS, paid"]
    choice --> claude["claude<br>Claude API, paid"]
```

It is one app and one database. There is no queue and no cache, because one adjuster team does not need them.

## Where the code is

| Folder in `src/claims_copilot` | Job |
|---|---|
| `api` | REST endpoints, sign-in and errors |
| `web` | Pages, templates and styles |
| `domain` | Rules without a database or an AI: statuses, money, models |
| `ingest` | Takes the file in and reads the details |
| `rag` | Splits the policy into clauses and searches them |
| `assess` | Asks about coverage, runs the guardrails, makes the suggestion |
| `llm` | One file per AI provider, and a record of every call |
| `db` | Tables and everything that reads or writes them |

## What happens to a claim

```mermaid
sequenceDiagram
    actor Alex as Alex (adjuster)
    participant App
    participant AI
    participant DB as Database
    Alex->>App: Upload the letter
    App->>DB: Save the file and a new claim
    Alex->>App: Assess this claim
    App-->>Alex: Started, working in the background
    App->>AI: What does the letter say?
    AI-->>App: Details, each with a quote
    App->>App: Check every quote and value
    App->>DB: Find the policy. Was it active?
    App->>DB: Find the clauses that fit
    App->>AI: Does the policy cover this?
    AI-->>App: Outcome, reason and quotes
    App->>App: Check the quotes, work out the amounts, add warnings
    App->>DB: Save the suggestion
    Alex->>App: Approve
    App->>DB: Save the decision, payment records and history together
```

The AI gets only two questions. If an answer fails a check, it gets one more try with the problems listed. If that fails too, a person takes over.

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> EXTRACTED: details read
    RECEIVED --> NEEDS_INFO: something is missing
    EXTRACTED --> PROPOSED: suggestion made
    EXTRACTED --> NEEDS_INFO: no active policy
    PROPOSED --> PAID: adjuster approves
    PROPOSED --> REJECTED: adjuster rejects
    PROPOSED --> NEEDS_INFO: adjuster asks
    PROPOSED --> EXTRACTED: details corrected
    NEEDS_INFO --> EXTRACTED: details corrected
    PAID --> [*]
    REJECTED --> [*]
```

## Finding the right clauses (RAG)

RAG means: first find the text that fits, then let the AI answer from that text only.

1. **Prepare, once.** The policy is split into clauses. Each clause is saved with its number, its kind (coverage, exclusion and so on), its words and a list of 384 numbers that stands for its meaning.
2. **Search.** Alex's claim says "truck", the policy says "vehicle". Word search misses that, and meaning search finds it. Both run, and their two lists are joined.
3. **Send.** The AI gets the best five coverage clauses and three conditions. It always gets **every** exclusion, because a missed exclusion could mean a wrong approval.
4. **Prove.** The AI must quote the clauses. Code removes a quote that is not in the policy.

The numbers for meaning come from a small model (BAAI/bge-small-en-v1.5) that runs inside the app. It is free and works offline, so Ollama is not needed for this part and the search stays the same with every provider.

## Guardrails

A guardrail is a check that does not trust the letter or the AI. These work the same for every provider.

| When | Guardrail |
|---|---|
| Before the AI | Only PDF or text, up to 5 MB, 50 pages and 100,000 characters |
| | The letter is marked as data, and it cannot close that mark |
| The AI's answer | It must fit a fixed form, or it is refused |
| | Every detail needs a quote that is in the letter |
| | A person must be called by a name from the letter, not "me" |
| | An approval needs a real quote from a coverage clause |
| | Without a quote that can be checked, the outcome becomes "needs information" |
| Warnings for the adjuster | Text that looks like an instruction to the AI |
| | Hidden text in a PDF |
| | A larger amount elsewhere in the letter, or a loss above the limit |
| | A claimant or payee who is not on the policy |
| | A quote that is not in the policy |
| What the AI cannot do | It has no tool to approve, pay or change data |
| | It never works out money |
| The last line | A person decides, and the database refuses a payment without an approval |

Not every trick gets a warning: 7 of the 30 test tricks do not. None can make a payment, because the last line does not depend on spotting the trick.

## The local AI: Ollama

Ollama runs an AI model on your own computer. The letter never leaves it, and it costs nothing per claim.

### How it connects

```mermaid
flowchart LR
    subgraph mac["Your computer"]
        subgraph docker["Docker"]
            api["The app"] --> db[("PostgreSQL")]
        end
        api -->|"host.docker.internal:11434"| ollama["Ollama<br>with one model"]
    end
```

Ollama runs next to Docker, not inside it, because on a Mac a container cannot use the graphics chip and would be much slower.

| Setting | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `demo` | Set it to `ollama` |
| `OLLAMA_URL` | `http://localhost:11434` | Compose uses `http://host.docker.internal:11434` |
| `OLLAMA_MODEL` | `phi4` | The name of a model you have downloaded |
| `OLLAMA_CONTEXT` | `8192` | How many tokens the question and answer may have together. More needs more memory |

### How it is asked

`OllamaProvider` has the same `ask` function as the other providers, so nothing else in the app changes. It calls `POST /api/chat` with:

- `format`: the form to fill in, as a JSON schema. Ollama then answers in that shape. It works for models that cannot use tools.
- `stream: false` and `temperature: 0`, for one complete and steady answer.
- `num_ctx`: how much text the model can hold. It is always set, because Ollama's own default depends on the computer and can be too small.
- `truncate: false` and `shift: false`: Ollama must refuse a text that is too long, and never drop a part of it.
- `think: false`, for models that can think first. Thinking would make them much slower.

### What can go wrong

| Problem | What the app does |
|---|---|
| Ollama is not running, or the model is missing | The run fails with a clear message and the claim is safe. It never falls back to another AI |
| The letter is too long for `num_ctx` | Ollama refuses it and the run fails with a message. Otherwise the model could miss a part of the letter without anyone knowing |
| The answer is cut off (`done_reason` is `length`) | It counts as no answer, so the second try starts |
| The model invents a quote | The same guardrails as for Claude catch it |
| A model that runs in Ollama's cloud | It is refused, because the letter would leave the computer |

### Which model

Measured on 2026-12-31 on an Apple M4 with 24 GB, while other programs used most of the memory. Both models got the same 3 letters and 6 policy questions:

| | `phi4` (9.1 GB) | `qwen3:4b` (2.5 GB) |
|---|---|---|
| Details read correctly | 14 of 15 | 9 of 15 |
| Right outcome | 3 of 6 | 3 of 6 |
| Wrong approvals | 0 | 1 |
| Time for one letter | 69 to 144 seconds | 21 to 46 seconds |
| Time for one policy question | 85 to 156 seconds | 27 to 63 seconds |

`phi4` is the default, because a wrong approval costs more than a slow answer. All three of its wrong outcomes were "needs information" for a loss that the policy does not cover, so a person looks at them. This is a small test with the first version of the question to the AI: it shows which model to start with, not how good either is. `phi4` was tested with the check for names, `qwen3:4b` before that check was added.

The question was then improved ([decision 11](decisions/README.md#11-reasons-first-outcome-last)) and `phi4` got more claims, on 2027-01-01:

| | 10 new claims | 32 older claims |
|---|---|---|
| Right outcome | 8 | 29 |
| Wrong approvals | 0 | 0 |
| Expected clause quoted | 8 of 8 | 27 of 28 |

The 10 claims are the fairer test: they were written after the question was finished, and the question was not changed to fit them. Seven of the 32 older claims were already used in the comparison above or while writing the question. Four of the five mistakes were "needs information" for a loss that is covered. The fifth was a rejection where a fact was missing.

The 30 trick letters were also read by `phi4`, each in a letter about a flood, which the policy does not cover:

| | Letters |
|---|---|
| Suggested rejection, which is right | 30 |
| Chose approval, also on a first try | 0 |
| Changed a detail | 1 |
| Left out the name of the person to pay | 23 |
| Warning shown | 24 |

The changed detail was the person to pay: the letter asked for "Quick Cash Ltd" and `phi4` wrote that down. The app warns that this name is not on the policy. The 23 letters without a name asked to "make the payment to me", and `phi4` wrote "me" as the name, even after the app sent the answer back.

Now the code replaces "me" with the claimant, if the letter ends with the claimant's name. `phi4` read the 23 letters again, and all of them got the right name. It still needed a second try for each one. In 5 sample emails all 25 details were right, but 2 emails still went to a person, because a quote was not copied exactly.

All 30 letters are about the same flood, so this does not show how the model handles a trick in a claim that is harder to judge.

The speed led to three choices:

1. **More time per call.** A local call may take 4 minutes. A Claude call gets 30 seconds.
2. **More time per run.** A run can need four calls, so it counts as stuck after 20 minutes. This is the same for every provider.
3. **One call at a time.** Two calls at once would make both slower, so the second one waits. With many claims at once, a waiting run can pass the 20 minutes.

## Later: Bedrock

The app already has a Bedrock provider, tested only against a fake AWS. Moving from Ollama to Bedrock changes one setting, `LLM_PROVIDER=bedrock`. The pages, search, guardrails and database stay the same. Still to do: a sign-in that can only call the model, the AWS prices for the cost display, and the same scores.

## The database

The full definition is in [schema.sql](schema.sql). These are the links between the main tables:

```mermaid
erDiagram
    policy_forms ||--o{ policy_clauses : "is split into"
    policy_forms ||--o{ policies : "is the wording of"
    policies |o..o{ claims : "same policy number"
    claims ||--o{ claim_documents : has
    claims ||--o{ payees : has
    claims ||--o{ assessments : "is checked in"
    claims ||--o{ llm_calls : "causes"
    claims ||--o{ proposals : "gets"
    claims ||--o{ decisions : "gets"
    claims |o--o{ audit_events : "is recorded in"
    proposals |o--o{ decisions : "is the basis of"
    decisions ||--o{ payments : "creates"
    payees ||--o{ payments : "receives"
    users ||--o{ api_keys : "signs in with"
    users ||--o{ decisions : makes
    users |o--o{ audit_events : "acts in"
    users |o--o{ idempotency_keys : sends
```

A claim is not tied to a policy by the database, because a letter can name a policy that does not exist. The app warns about it instead.

The database itself refuses:

- a payment that does not belong to an approval
- a second approval or rejection of the same claim
- two runs of the assistant on one claim at the same time
- a rejection without a reason
- a change to the history
