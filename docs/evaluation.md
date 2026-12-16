# Evaluation

## Four kinds of quality

| Kind | Question it answers |
|---|---|
| **Retrieval quality** | Did we fetch the right chunks? |
| **Generation quality** | Given the chunks, is the answer correct and relevant? |
| **Groundedness** | Is every claim supported by the retrieved context (no hallucination)? |
| **End-to-end quality** | Does the whole system behave correctly, including refusing when it should? |

A system can retrieve perfectly and still answer badly, or answer fluently from
the wrong chunks. That's why each kind is measured separately.

## The dataset

Each item (UI rows or `POST /api/runs/evaluation`):

```json
{
  "question": "What do predictive maintenance contracts include?",
  "expected_answer": "Monthly sensor reports.",
  "expected_sources": ["northwind.pdf"],
  "should_abstain": false
}
```

All fields except `question` are optional. A metric is only computed when its
inputs exist. Up to 50 items per run. Every item runs through the **real** query
pipeline and is recorded as a normal query run (linked by `query_run_id`).

## Metrics that are actually computed

| Metric | Kind | Definition | Needs |
|---|---|---|---|
| `context_recall_source` | Retrieval | Share of `expected_sources` found among **accepted** chunks (substring match on filename/URL) | `expected_sources` |
| `context_precision_source` | Retrieval | Share of accepted chunks that come from an expected source | `expected_sources` |
| `citation_validity` | Groundedness | Share of `[S#]` citations that point to a real context block | Answer with citations |
| `lexical_support` | Groundedness (signal) | Share of the answer's content words (stop-words removed) that appear in the context | An answered question |
| `answer_token_f1` | Generation | SQuAD-style token-overlap F1 between answer and expected answer | `expected_answer` |
| `abstention_correct` | End-to-end | Whether the system abstained exactly when `should_abstain` says so | `should_abstain` |

Results show per-item values and the mean of each metric with its `n` (how many
items it was computed for).

### How to read them carefully

* `answer_token_f1` is **lexical**. "The firm offers repair services" vs "Repairs are provided" scores low even though both are correct. Use it to spot trends, and read the answers.
* `lexical_support` is a **cheap hallucination signal, not proof**. An answer can reuse context words and still state something false. A low score is worth investigating.
* Source-level precision/recall are approximations of RAGAS-style context precision/recall, based on *which document* chunks came from rather than on judging each chunk's content.

## What is *not* computed

| Metric | Status |
|---|---|
| LLM-judged faithfulness (RAGAS / DeepEval) | Not run. Needs a judge LLM and extra dependencies |
| LLM-judged answer relevancy | Not run |
| Semantic answer correctness | Not run |
| LangSmith tracing | Not integrated |

The API returns these under `metrics_not_run`, and the UI lists them as "not run". They're
never shown as measured. Adding RAGAS with a local Ollama judge is a possible
extension, but a 3B judge model is itself unreliable, so its scores would need
their own validation.

## Suggested workflow

1. Index your company documents.
2. Write ~10 answerable questions with `expected_sources` (and `expected_answer` where it's short and factual).
3. Add ~5 off-topic questions with `should_abstain: true`.
4. Run, then tune `ISAII_RELEVANCE_THRESHOLD`, chunk sizes or `ISAII_RETRIEVAL_K`, and re-run.
5. Compare the means. Note that history resets on server restart, so record results you want to keep.
