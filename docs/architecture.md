# Architecture

How Claims Copilot works, and how the local AI (Ollama) will fit in. What it must do is in [spec.md](spec.md). Parts marked **planned** are not built yet.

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
    choice -. planned .-> ollama["ollama<br>on this computer, free"]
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

## The local AI: Ollama (planned)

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
| `OLLAMA_MODEL` | Open, see below | The name of a model you have downloaded |

### How it is asked

A new `OllamaProvider` has the same `ask` function as the other providers, so nothing else in the app changes. It calls `POST /api/chat` with:

- `format`: the form to fill in, as a JSON schema. Ollama then answers in that shape. It works for models that cannot use tools.
- `stream: false` and `temperature: 0`, for one complete and steady answer.
- `num_ctx`: how much text the model can hold. It is always set, because Ollama's own default depends on the computer and can be too small.

### What can go wrong

| Problem | What the app does |
|---|---|
| Ollama is not running, or the model is missing | The run fails with a clear message and the claim is safe. It never falls back to another AI |
| The letter is too long for `num_ctx` | It refuses before asking. Otherwise the model could miss the end of the letter without anyone knowing |
| The answer is cut off (`done_reason` is `length`) | It counts as no answer, so the second try starts |
| The model invents a quote | The same guardrails as for Claude catch it |
| A model name that runs in Ollama's cloud | It is refused, because the letter would leave the computer |

### Speed

First measurements, 2026-12-31, with `phi4` (9.1 GB) on an Apple M4 with 24 GB, while other programs used most of the memory:

| Test | Result |
|---|---|
| Read one letter (`claim-003`), including loading the model | 97 seconds. All fields right |
| One policy question with all 32 clauses | Not finished after 110 seconds |
| Speed | Reads 32 tokens a second, writes 4.5 |

One letter says nothing about quality in general. The speed leads to three decisions:

1. **More time per call.** Today a call may take 30 seconds. A local call gets 4 minutes.
2. **More time per run.** A run can need four calls. Today it counts as stuck after 10 minutes; with Ollama that becomes 20.
3. **One call at a time.** Two calls at once would make both slower, so the second one waits.

### Open: which model

`phi4` is too slow on a computer with little free memory. Step 2 of the plan compares it with a smaller model of 2 to 4 GB on the same claims. The smaller one becomes the default if it makes no more wrong approvals.

## Later: Bedrock

The app already has a Bedrock provider, tested only against a fake AWS. Moving from Ollama to Bedrock changes one setting, `LLM_PROVIDER=bedrock`. The pages, search, guardrails and database stay the same. Still to do: a sign-in that can only call the model, the AWS prices for the cost display, and the same scores.

## The database

The full definition is in [db_diagram.sql](db_diagram.sql). These are the links between the main tables:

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
