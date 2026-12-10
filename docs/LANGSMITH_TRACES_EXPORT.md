# LangSmith Observability & Trace Export

Exported directly from LangSmith project **`clinical-trial-screener`** (all API keys and OAuth tokens scrubbed via `redact_secrets()`).

## 1. Recent Root Runs Summary

| Run ID (Prefix) | Root Span | Status | Duration | Error |
|---|---|---|---|---|
| `01a26147` | `clinical_screener_pipeline` | `success` | 108.14s | None |
| `01a26146` | `clinical_screener_pipeline` | `success` | 57.08s | None |
| `01a26145` | `clinical_screener_pipeline` | `success` | 44.01s | None |
| `01a26144` | `clinical_screener_pipeline` | `success` | 38.50s | None |
| `01a26143` | `human_reject_delivery` | `success` | 0.00s | None |
| `01a26142` | `clinical_screener_pipeline` | `success` | 28.66s | None |
| `01a2613b` | `human_approve_and_send` | `success` | 0.00s | None |
| `01a2613b` | `human_approve_and_send` | `success` | 25.24s | None |
| `01a2613b` | `human_approve_and_send` | `pending` | n/a | None |
| `01a2613a` | `clinical_screener_pipeline` | `success` | 25.07s | None |
| `01a26137` | `human_approve_and_send` | `pending` | n/a | None |
| `01a26137` | `human_approve_and_send` | `pending` | n/a | None |
| `01a26137` | `human_approve_and_send` | `pending` | n/a | None |
| `01a26136` | `clinical_screener_pipeline` | `success` | 33.92s | None |
| `01a26131` | `human_reject_delivery` | `success` | 0.00s | None |

## 2. Representative Trace Details (With Child Spans)

### Trace 1: Normal Synthetic Pipeline (`clinical_screener_pipeline`)
- **Trace ID:** `01a26142-91c1-7dfd-b122-aa9a78b4d5f1`
- **Root Run ID:** `01a26142-91c1-7dfd-b122-aa9a78b4d5f1` | **Status:** `success` | **Total Duration:** 28.66s

| Span Order | Span Name | Run Type | Status | Duration |
|---|---|---|---|---|
| 1 | `clinical_screener_pipeline` | `chain` | `success` | 28.66s |
| 2 | `LangGraph` | `chain` | `success` | 28.66s |
| 3 | `search` | `chain` | `success` | 1.33s |
| 4 | `search_retrieval_agent` | `chain` | `success` | 1.33s |
| 5 | `rag_search_synthetic` | `retriever` | `success` | 1.33s |
| 6 | `eligibility` | `chain` | `success` | 13.92s |
| 7 | `eligibility_agent` | `chain` | `success` | 13.92s |
| 8 | `summarizer` | `chain` | `success` | 7.89s |
| 9 | `summarizer_agent` | `chain` | `success` | 7.88s |
| 10 | `critic` | `chain` | `success` | 5.53s |
| 11 | `critic_agent` | `chain` | `success` | 5.53s |
| 12 | `_route_after_critic` | `chain` | `success` | 0.00s |

**Agent Telemetry (Model, Attempts, Latency, Token Usage):**
```json
[
  {
    "agent": "eligibility_agent",
    "attempts": 3,
    "duration_ms": 13916.1,
    "model": "gemini-3.5-flash-lite",
    "records_screened": 8,
    "usage": {
      "initial_input_tokens": 1662,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 1662
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 1662,
      "total_output_tokens": 1340,
      "total_thought_tokens": 0,
      "total_tokens": 3002,
      "total_tool_use_tokens": 0
    }
  },
  {
    "agent": "summarizer_agent",
    "attempts": 1,
    "duration_ms": 7883.7,
    "included_pubmed_count": 0,
    "included_synthetic_count": 3,
    "model": "gemini-3.1-flash-lite",
    "usage": {
      "initial_input_tokens": 2098,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 2098
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 2098,
      "total_output_tokens": 1110,
      "total_thought_tokens": 0,
      "total_tokens": 3208,
      "total_tool_use_tokens": 0
    }
  },
  {
    "agent": "critic_agent",
    "attempts": 1,
    "duration_ms": 5525.7,
    "model": "gemini-3.1-flash-lite",
    "usage": {
      "initial_input_tokens": 4146,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 4146
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 4146,
      "total_output_tokens": 72,
      "total_thought_tokens": 0,
      "total_tokens": 4218,
      "total_tool_use_tokens": 0
    },
    "verdict": "pass"
  }
]
```
**Search, Critic, Approval & Delivery Snapshot:**
```json
{
  "search_mode": "synthetic_only",
  "search_date": "2026-12-10",
  "synthetic_count": 8,
  "pubmed_count": 0,
  "warnings": [],
  "errors": [],
  "critic_verdict": "pass",
  "revision_count": 0,
  "approval_status": "pending",
  "delivery_status": "not_sent"
}
```

### Trace 2: Live PubMed + Retry/Failover Pipeline (`clinical_screener_pipeline`)
- **Trace ID:** `01a26147-4300-71d1-a059-dfe618d5b502`
- **Root Run ID:** `01a26147-4300-71d1-a059-dfe618d5b502` | **Status:** `success` | **Total Duration:** 108.14s

| Span Order | Span Name | Run Type | Status | Duration |
|---|---|---|---|---|
| 1 | `clinical_screener_pipeline` | `chain` | `success` | 108.14s |
| 2 | `LangGraph` | `chain` | `success` | 108.14s |
| 3 | `search` | `chain` | `success` | 35.31s |
| 4 | `search_retrieval_agent` | `chain` | `success` | 35.31s |
| 5 | `pubmed_live_search` | `retriever` | `success` | 2.04s |
| 6 | `eligibility` | `chain` | `success` | 16.45s |
| 7 | `eligibility_agent` | `chain` | `success` | 16.45s |
| 8 | `summarizer` | `chain` | `success` | 5.16s |
| 9 | `summarizer_agent` | `chain` | `success` | 5.16s |
| 10 | `critic` | `chain` | `success` | 15.21s |
| 11 | `critic_agent` | `chain` | `success` | 15.21s |
| 12 | `_route_after_critic` | `chain` | `success` | 0.00s |
| 13 | `summarizer` | `chain` | `success` | 19.20s |
| 14 | `summarizer_agent` | `chain` | `success` | 19.20s |
| 15 | `critic` | `chain` | `success` | 16.81s |
| 16 | `critic_agent` | `chain` | `success` | 16.81s |
| 17 | `_route_after_critic` | `chain` | `success` | 0.00s |

**Agent Telemetry (Model, Attempts, Latency, Token Usage):**
```json
[
  {
    "model": "gemini-3.5-flash-lite",
    "attempts": 2,
    "duration_ms": 33266.1,
    "usage": {
      "initial_input_tokens": 205,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 205
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 205,
      "total_output_tokens": 122,
      "total_thought_tokens": 0,
      "total_tokens": 327,
      "total_tool_use_tokens": 0
    },
    "agent": "search_query_planner"
  },
  {
    "model": "gemini-3.5-flash-lite",
    "attempts": 2,
    "duration_ms": 16448.8,
    "usage": {
      "initial_input_tokens": 7292,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 7292
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 7292,
      "total_output_tokens": 1833,
      "total_thought_tokens": 0,
      "total_tokens": 9125,
      "total_tool_use_tokens": 0
    },
    "agent": "eligibility_agent",
    "records_screened": 8
  },
  {
    "model": "gemini-3.1-flash-lite",
    "attempts": 1,
    "duration_ms": 5155.1,
    "usage": {
      "initial_input_tokens": 3718,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 3718
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 3718,
      "total_output_tokens": 600,
      "total_thought_tokens": 0,
      "total_tokens": 4318,
      "total_tool_use_tokens": 0
    },
    "agent": "summarizer_agent",
    "included_synthetic_count": 0,
    "included_pubmed_count": 2
  },
  {
    "model": "gemini-3.1-flash-lite",
    "attempts": 1,
    "duration_ms": 15205.0,
    "usage": {
      "initial_input_tokens": 9720,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 9720
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 9720,
      "total_output_tokens": 307,
      "total_thought_tokens": 0,
      "total_tokens": 10027,
      "total_tool_use_tokens": 0
    },
    "agent": "critic_agent",
    "verdict": "revise"
  },
  {
    "model": "gemini-3.1-flash-lite",
    "attempts": 1,
    "duration_ms": 19203.0,
    "usage": {
      "initial_input_tokens": 4674,
      "input_tokens_by_modality": [
        {
          "modality": "text",
          "tokens": 4674
        }
      ],
      "total_cached_tokens": 0,
      "total_input_tokens": 4674,
      "total_output_tokens": 1321,
      "total_thought_tokens"
... (truncated)
```
**Search, Critic, Approval & Delivery Snapshot:**
```json
{
  "search_mode": "pubmed_only",
  "search_date": "2026-12-10",
  "synthetic_count": 0,
  "pubmed_count": 8,
  "warnings": [],
  "errors": [],
  "critic_verdict": "pass",
  "revision_count": 1,
  "approval_status": "pending",
  "delivery_status": "not_sent"
}
```

### Trace 3: Human Approval & Real Gmail OAuth Delivery (`human_approve_and_send`)
- **Trace ID:** `01a2613b-f717-7406-aecc-2fcf9058cc9f`
- **Root Run ID:** `01a2613b-f717-7406-aecc-2fcf9058cc9f` | **Status:** `success` | **Total Duration:** 0.00s

| Span Order | Span Name | Run Type | Status | Duration |
|---|---|---|---|---|
| 1 | `human_approve_and_send` | `chain` | `success` | 0.00s |
| 2 | `gmail_send_approved_email` | `tool` | `success` | 0.00s |

**Approval & Delivery Audit Output:**
```json
{
  "approval": {
    "content_hash": "88b59c1e69e7041fc2c0277664178720b64e154ed3b110f8f85f5c18c1684fcf",
    "human_feedback": "",
    "recipient": "aaryankarthik4710@gmail.com",
    "status": "approved",
    "subject": "Synthesis of Synthetic Clinical Trial Evidence: Metformin and Cardiovascular Outcomes",
    "timestamp": "2026-12-10T18:34:09.560518+00:00"
  },
  "delivery": {
    "error_message": "Duplicate send prevented: already delivered as message 1a2613bead2517f1 at 2026-12-10T18:34:06.841424+00:00.",
    "gmail_message_id": "1a2613bead2517f1",
    "idempotency_key": "88b59c1e69e7041fc2c0277664178720b64e154ed3b110f8f85f5c18c1684fcf",
    "recipient": "aaryankarthik4710@gmail.com",
    "status": "duplicate_blocked",
    "subject": "Synthesis of Synthetic Clinical Trial Evidence: Metformin and Cardiovascular Outcomes",
    "timestamp": "2026-12-10T18:34:09.561253+00:00"
  }
}
```

### Trace 4: Human Rejection — Zero Emails Sent (`human_reject_delivery`)
- **Trace ID:** `01a26143-cb44-71e9-953a-e2eaaa58ba89`
- **Root Run ID:** `01a26143-cb44-71e9-953a-e2eaaa58ba89` | **Status:** `success` | **Total Duration:** 0.00s

| Span Order | Span Name | Run Type | Status | Duration |
|---|---|---|---|---|
| 1 | `human_reject_delivery` | `chain` | `success` | 0.00s |

**Approval & Delivery Audit Output:**
```json
{
  "approval": {
    "content_hash": "77bc2a902c945dc2e295f66ec2dbed092acfc348d02fb06e675ef5fc2017ac08",
    "human_feedback": "Rejected in Streamlit UI",
    "recipient": "aaryankarthik4710@gmail.com",
    "status": "rejected",
    "subject": "Synthesis of Synthetic Clinical Trial Evidence on Metformin and Cardiovascular Outcomes",
    "timestamp": "2026-12-10T18:42:42.629075+00:00"
  },
  "delivery": {
    "error_message": "Not sent: rejected by human reviewer.",
    "idempotency_key": "77bc2a902c945dc2e295f66ec2dbed092acfc348d02fb06e675ef5fc2017ac08",
    "recipient": "aaryankarthik4710@gmail.com",
    "status": "not_sent",
    "subject": "Synthesis of Synthetic Clinical Trial Evidence on Metformin and Cardiovascular Outcomes",
    "timestamp": "2026-12-10T18:42:42.629089+00:00"
  }
}
```
