# Listening model calls

| Consumer | Client arguments | On exhaustion or timeout |
|---|---|---|
| L-29 post-submit explanation | learner_path=True and a cache key derived from model, prompt version, language and normalized answer/evidence inputs | Catch LearnerFallbackError and serve the §11 explanation template. Call FeedbackLimiter.check with the authenticated user before an explicit regeneration. |
| L-30 tagging fallback | learner_path=True after rule-based tags are exhausted | Keep deterministic tags. |
| Recommendation tip | learner_path=True and a key including the model, prompt version, language and recommendation context | Return the deterministic practice recommendation without a generated tip. |
| Offline script, question and critic nodes | Default offline path | BudgetExceededError stops model work. Resume after the budget resets or the operator changes the limit. |

Use listening_core.llm.cache.cache_key to build keys. Successful results live in the PostgreSQL llm_cache table. Specify cache_ttl to override the one-day default. Concurrent misses can generate twice; each provider request reserves its own budget. No cache connection stays open during generation.

Apply the migration before setting LLM_DAILY_BUDGET_USD. A short transaction reserves estimated input and maximum output cost against the shared UTC day's balance before each provider attempt. Successful calls settle to reported token costs. A crash or an uncertain provider failure retains the reservation for that day. An unpriced model fails closed when the budget is configured. Leave the setting empty to disable budgeting. The feedback regeneration limiter is local to one API worker. L-46 owns login, register and submit limits. Feedback regeneration belongs to the feedback service and introduces no additional HTTP route.
