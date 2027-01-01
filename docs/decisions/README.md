# Decisions

Each entry says what was chosen, why, and what it costs.

## 1. A person decides, and the code enforces it

A payment is written only inside the function that saves an approval by an adjuster. The AI has no tool or endpoint that reaches it. The cost is that no claim is ever paid automatically, even an easy one.

## 2. Fixed steps instead of an agent that chooses its own

The steps are always the same: read, check the policy, find clauses, suggest. The code runs them in order and asks the AI only two questions: what does the letter say, and does the policy cover it. This is easier to test, cheaper, and gives a trick in a letter nothing to steer. The cost is less freedom for unusual claims, which go to a person.

## 3. The AI never works out money

The limit, the deductible and the split are calculated with exact decimals in code. The AI only says if the loss is covered.

## 4. Every quote is checked

A quote counts only if its words are in the clause it names. An approval needs a quote from a coverage clause. If the second try fails too, the suggestion becomes "needs information".

## 5. All exclusions are always sent

Search picks the coverage clauses and conditions, but the AI gets every exclusion, because a missed exclusion can lead to a wrong approval. This works because a policy form has few exclusions.

## 6. Search by words and by meaning

Word search misses synonyms, such as "truck" for "vehicle". A small free model on the same computer (BAAI/bge-small-en-v1.5, MIT licence) turns each clause into a vector, and pgvector finds the clauses closest to the question. The two ranked lists are joined by place. The right clause is in the first five for 39 of 40 test questions, against 30 with words only.

The cost is 134 MB in the Docker image. If the model is missing, search uses words only. There is no vector index, because comparing 32 clauses one by one is fast.

## 7. Background work inside the API process

An assessment runs as a background task of the API, with its state in the database. There is no queue to operate. If the process stops, the assessment is lost and can be started again after 20 minutes.

## 8. API keys instead of passwords

Keys are long and random, and only their hash is stored. The web pages keep the key in a cookie that scripts cannot read. Single sign-on would be needed for real use.

## 9. The person who gives access cannot pay

An admin manages users but cannot upload, assess or decide claims. Nobody can change their own account, so there is always an admin left. Every change on the Users page is saved in the history, without the key.

An admin could still make a key for an adjuster and use it. The history shows that a key was made and by whom, but it cannot prevent it. Single sign-on, where nobody else sees a person's sign-in, would close this gap.

## 10. Local AI first, cloud AI second

Ollama comes before Bedrock. With a model on your own computer, the whole flow can be tested for free and no letter leaves it. Both sit behind the same `ask` function, so the change to Bedrock is one setting.

The cost is speed and probably quality: a model that fits on a laptop is smaller than Claude. The scores in the README will show the difference for each provider. The design is in [architecture.md](../architecture.md#the-local-ai-ollama).

## 11. Reasons first, outcome last

A local model writes the fields of its answer in the order of the schema. When the outcome came first, `phi4` chose before it had looked at the clauses, and then invented causes that the letter did not mention. Now it writes the clauses and the reason first, and the outcome last. The question also says to judge only what the claim says happened.

Claims used while writing the question cannot show how good it is. So 10 claims in `data/eval/outcomes_check.json` were written afterwards, and the question must not be changed to fit them.

## 12. The code works out who "me" is

A letter often says "pay me". A local model may write "me" as the name, even when it is told not to. So the code uses the claimant's name, but only if it is the last line of the letter. If somebody else signed, or the letter says "us", a person fills in the name. The quote from the letter is kept as it was.
