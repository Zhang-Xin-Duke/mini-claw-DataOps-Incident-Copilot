# mini-claw DataOps Incident Copilot 设计

Status: DRAFT  
Mode: gstack-autoplan architecture plan  
Owner: Main Agent  
Last updated: 2026-05-02  
Implementation gate: human Tech Lead must reply `设计通过` before any business code is written.

## 1. Decision Record

### Confirmed Product Direction

mini-claw 第一版不做通用 OpenClaw，也不做泛企业 Agent 平台。第一版做成面向 **腾讯 IEG 数据中台开发工程师/值班工程师** 的专业 OpenClaw 形态：

> DataOps Incident Copilot: 自动读取调度、日志、监控、血缘、元数据和数据质量证据，生成可审计排障报告，并自动发布到值班群和工单系统。Agent 只读生产系统，不直接执行重跑、补数、改 SQL、改 DAG、改资源队列等生产变更。

### Accepted Premises

1. 第一版核心价值是值班排障闭环，不是聊天能力本身。
2. 第一版一次性接入完整排障证据链：调度、日志、监控、血缘、元数据、数据质量。
3. 自动化边界到 report 发布为止：群里发摘要，工单保存完整报告和证据链。
4. 根因判断采用规则 + LLM 双层架构。规则抽取事实和候选根因，LLM 只在证据范围内解释、排序、生成报告。
5. 默认只展示脱敏样例。LLM 不直接接触未脱敏原始敏感值。
6. 每份 report 必须由人类工程师确认：正确、部分正确、错误、待确认。
7. 人类反馈进入事故知识库和规则/SOP 候选队列，由 owner 审核后发布。AI 可以建议规则，不能自己发布规则。
8. 产品护城河是专业、健壮、合规、可审计、可持续变准。

### Explicit Non-Goals

1. 不自动重跑任务。
2. 不自动补数。
3. 不自动修改 SQL、ETL、DAG、资源队列或告警策略。
4. 不把原始敏感样例写入群消息或默认工单报告。
5. 不让 LLM 绕过规则引擎直接访问内部系统。
6. 不做通用插件市场、通用企业 Agent 平台或面向所有岗位的 Copilot。

## 2. Users And Jobs

### Primary User

腾讯 IEG 数据中台开发工程师/值班工程师。

### Core Job

当离线或实时数据任务失败、延迟、质量异常或资源异常时，工程师需要在几分钟内知道：

1. 哪个任务失败了。
2. 为什么失败。
3. 现在影响多大。
4. 是否需要补数或重跑。
5. 谁需要被通知。
6. 哪些证据支持这个判断。
7. 后续怎样沉淀到复盘和周报。

### Output Surfaces

1. 值班群：6 行以内摘要，包含等级、任务、疑似根因、影响、建议、负责人、工单链接。
2. 工单系统：完整 report，包含证据链、置信度、脱敏样例、补数/重跑方案、审计 ID、反馈入口。
3. 事故知识库：工程师确认后的真实根因、处理动作、有效建议、SOP 更新候选。
4. 周报/复盘材料：任务成功率、延迟、质量异常、成本异常、事故 TopN。

## 3. Scope

### In Scope

1. Incident ingestion: 接收调度失败、监控告警、数据质量异常、人工触发分析。
2. Evidence collection: 拉取调度、日志、监控、血缘、元数据、数据质量结果。
3. PII guard: 在进入 LLM 前做敏感信息识别和脱敏。
4. Rule engine: 基于确定性规则生成事实、证据、候选根因。
5. LLM report writer: 基于结构化证据生成排障报告，不允许无证据结论。
6. Impact analyzer: 根据血缘、元数据、调度依赖分析下游影响。
7. Rerun planner: 生成补数/重跑计划，但只作为建议。
8. Publisher: 群摘要 + 工单完整报告。
9. Human feedback: 工程师确认根因和处理动作。
10. Learning loop: 自动生成规则/SOP 改进建议，由人审核发布。
11. Audit pipeline: 记录读取、脱敏、推理、发布、反馈、规则候选全链路。

### Not In Scope For First Approved Implementation

1. 自动执行生产变更。
2. SQL/ETL 初稿生成和 MR/PR。
3. 成本优化自动改写 SQL。
4. 跨租户商业化部署能力。
5. 复杂 UI 工作台。第一版可以用工单、群消息和 API 完成闭环。

## 4. Architecture

```mermaid
flowchart LR
  Alert["告警/调度事件"] --> Ingest["Incident Ingestion API"]
  Human["值班工程师手动触发"] --> Ingest

  Ingest --> Queue["Incident Event Queue"]
  Queue --> Orchestrator["Incident Orchestrator"]

  Orchestrator --> Scheduler["Scheduler Adapter"]
  Orchestrator --> Log["Log Adapter"]
  Orchestrator --> Metrics["Metrics Adapter"]
  Orchestrator --> Lineage["Lineage Adapter"]
  Orchestrator --> Metadata["Metadata Adapter"]
  Orchestrator --> DQ["Data Quality Adapter"]

  Scheduler --> Evidence["Evidence Store"]
  Log --> PII["PII Redaction Gateway"]
  Metrics --> Evidence
  Lineage --> Evidence
  Metadata --> Evidence
  DQ --> Evidence
  PII --> Evidence

  Evidence --> Rules["Root Cause Rule Engine"]
  Rules --> Candidates["Candidate Causes + Evidence"]
  Candidates --> LLM["Evidence-Bounded LLM Reporter"]
  LLM --> Report["Incident Report Service"]

  Report --> Ticket["工单系统"]
  Report --> Chat["值班群发布器"]
  Report --> Audit["Audit Pipeline"]

  Ticket --> Feedback["Human Feedback Collector"]
  Feedback --> KB["Incident Knowledge Base"]
  KB --> Suggestions["Rule/SOP Suggestion Queue"]
  Suggestions --> Owner["Owner Review"]
  Owner --> Rules
```

### Component Responsibilities

| Component | Responsibility | Hard Boundary |
| --- | --- | --- |
| Incident Ingestion API | 接收告警、任务失败、人工触发 | 不做根因判断 |
| Incident Orchestrator | 编排证据拉取、规则判断、report 生成 | 不直接访问未授权数据 |
| Adapter Layer | 对接 IEG 调度、日志、监控、血缘、元数据、数据质量系统 | 只读 |
| PII Redaction Gateway | 敏感字段识别、掩码、哈希、日志清洗 | LLM 前置，不能绕过 |
| Evidence Store | 保存结构化证据和来源引用 | 原始敏感值单独隔离 |
| Root Cause Rule Engine | 生成候选根因、置信度、证据引用 | 不生成自然语言结论 |
| Evidence-Bounded LLM Reporter | 解释证据、排序根因、生成报告 | 不能调用内部系统 |
| Report Service | 生成完整工单报告和群摘要 | 群摘要不得包含样例数据 |
| Feedback Collector | 收集工程师确认和真实根因 | 不直接更新生产规则 |
| Rule/SOP Suggestion Queue | 生成规则和 SOP 改进候选 | 需 owner 审核发布 |
| Audit Pipeline | 全链路留痕 | 高危审计不可采样 |

## 5. Data Flow

### 5.1 Alert To Report

```mermaid
sequenceDiagram
  participant A as Alert/Scheduler
  participant I as Ingestion API
  participant O as Orchestrator
  participant E as Evidence Adapters
  participant P as PII Gateway
  participant R as Rule Engine
  participant L as LLM Reporter
  participant T as Ticket
  participant C as Chat Group
  participant H as Human Engineer

  A->>I: incident event(task_id, time, severity)
  I->>O: normalized incident
  O->>E: fetch scheduler/log/metrics/lineage/metadata/dq
  E->>P: raw logs and samples
  P-->>O: redacted evidence
  O->>R: structured evidence
  R-->>O: candidate root causes + confidence + evidence refs
  O->>L: bounded evidence packet
  L-->>O: report draft
  O->>T: create full ticket report
  O->>C: publish concise group summary + ticket link
  H->>T: confirm root cause and action
```

### 5.2 Human Feedback To Rule Improvement

```mermaid
flowchart TD
  Feedback["工程师反馈"] --> Normalize["Feedback Normalizer"]
  Normalize --> KB["Incident Knowledge Base"]
  KB --> Mine["Pattern Miner"]
  Mine --> Candidate["规则/SOP 候选"]
  Candidate --> Review["Owner Review"]
  Review -->|approve| Publish["Rule/SOP Release"]
  Review -->|reject| Archive["Reject With Reason"]
  Publish --> RuleEngine["Rule Engine"]
```

## 6. Root Cause Model

### Candidate Cause Taxonomy

| Code | Meaning | Required Evidence |
| --- | --- | --- |
| `UPSTREAM_DELAY` | 上游任务延迟或失败 | 上游任务状态、依赖边、延迟时长 |
| `RESOURCE_INSUFFICIENT` | 队列、CPU、内存、Shuffle、slot 资源不足 | 资源指标时间窗、任务运行日志 |
| `SQL_RUNTIME_ERROR` | SQL 语法、字段、函数、运行时异常 | 错误日志、SQL 片段、失败阶段 |
| `SCHEMA_CHANGE` | 表结构或字段语义变更导致失败 | 元数据版本 diff、下游字段引用 |
| `DATA_QUALITY_ANOMALY` | 空值、重复、枚举、波动、SLA 异常 | 质量规则 ID、命中分区、阈值 |
| `PERMISSION_DENIED` | 权限、Token、账号、表权限问题 | 权限错误码、访问主体、资源 ID |
| `INFRA_TIMEOUT` | 平台、网络、服务调用超时 | 调用链、超时服务、重试记录 |
| `UNKNOWN_WITH_EVIDENCE` | 证据不足，需人工确认 | 已收集证据、缺失证据列表 |

### Evidence-Bounded LLM Contract

LLM 输入必须是结构化 `EvidencePacket`，不能包含未脱敏原始敏感值。LLM 输出必须满足：

1. 每个根因结论绑定 `evidence_ref`。
2. 每个修复建议绑定 `action_risk`。
3. 没有证据时写 `待人工确认`。
4. 不允许新增未出现在 evidence packet 中的表名、任务名、负责人或指标。
5. 不允许输出生产执行命令。

## 7. Data Contracts

### 7.1 Incident Event

```yaml
incident_event:
  incident_id: string
  idempotency_key: string
  source: scheduler|monitor|dq|manual
  severity: P0|P1|P2|P3
  task_id: string
  task_name: string
  project: string
  biz_domain: string
  partition: string
  event_time: string
  trigger_reason: string
  raw_ref: string
```

### 7.2 Evidence Packet

```yaml
evidence_packet:
  incident_id: string
  task:
    task_id: string
    task_name: string
    owner: string
    schedule_time: string
    current_state: string
  scheduler_events:
    - ref_id: string
      event_type: string
      event_time: string
      summary: string
  log_findings:
    - ref_id: string
      pattern: string
      redacted_excerpt: string
      line_range: string
      confidence: float
  metric_findings:
    - ref_id: string
      metric: string
      window: string
      value: number
      threshold: number
  lineage:
    upstream_tasks: array
    downstream_tasks: array
    downstream_tables: array
    downstream_reports: array
    downstream_owners: array
  metadata:
    tables: array
    schema_versions: array
    data_labels: array
  dq_findings:
    - ref_id: string
      rule_id: string
      partition: string
      actual: string
      expected: string
  redaction:
    policy_version: string
    matched_types: array
    raw_sensitive_values_removed: boolean
```

### 7.3 Root Cause Candidate

```yaml
root_cause_candidate:
  incident_id: string
  cause_code: string
  confidence: float
  evidence_refs: array
  missing_evidence: array
  suggested_actions:
    - action: string
      risk: low|medium|high
      requires_human_approval: boolean
```

### 7.4 Incident Report

```yaml
incident_report:
  report_id: string
  incident_id: string
  report_version: integer
  idempotency_key: string
  severity: P0|P1|P2|P3
  summary: string
  primary_root_cause:
    cause_code: string
    confidence: float
    evidence_refs: array
  alternative_causes: array
  impact:
    downstream_tasks: array
    downstream_tables: array
    downstream_reports: array
    business_impact: string
  repair_suggestions: array
  rerun_plan:
    required: boolean
    partitions: array
    dependency_order: array
    risks: array
    requires_human_approval: true
  redaction_summary:
    policy_version: string
    raw_sensitive_values_in_report: false
  audit_id: string
  feedback_required: true
```

### 7.5 Human Feedback

```yaml
human_feedback:
  report_id: string
  incident_id: string
  feedback_id: string
  reviewer: string
  root_cause_judgement: correct|partially_correct|wrong|unknown
  true_root_cause: string
  suggestion_usefulness: useful|partially_useful|not_useful
  rerun_needed: yes|no|executed|not_applicable
  final_action: rerun|fix_sql|increase_resource|wait_upstream|rollback|manual_fix|other
  review_note: string
```

### 7.6 Incident State Machine

The implementation must make incident state explicit. Hidden state in worker memory is not acceptable because queue retry, duplicate alerts and network partition are normal production events.

```text
NEW
  |
  v
QUEUED
  |
  v
COLLECTING_EVIDENCE
  |-------------------------------.
  v                               |
PARTIAL_EVIDENCE                  |
  |                               |
  v                               |
RULE_CLASSIFIED                   |
  |                               |
  v                               |
REPORT_GENERATED                  |
  |                               |
  v                               |
PUBLISHING ------------------> PUBLISH_RETRY
  |
  v
PUBLISHED
  |
  v
AWAITING_FEEDBACK
  |
  v
FEEDBACK_RECEIVED
  |
  v
KNOWLEDGE_CAPTURED

Terminal states:
  CANCELLED          manual cancellation
  REDACTION_BLOCKED  PII gateway could not prove safe output
  DEAD_LETTER        invalid event or repeated unrecoverable failure
```

State transitions require:

1. `incident_id`.
2. `state_version` for optimistic concurrency.
3. `transition_reason`.
4. `actor`: system, engineer, owner.
5. `trace_id` and `audit_id`.

### 7.7 Adapter Budget Contract

Every adapter call must declare a bounded budget. This prevents one slow internal system from consuming the entire P0/P1 report latency budget.

```yaml
adapter_budget:
  incident_id: string
  adapter: scheduler|logs|metrics|lineage|metadata|dq
  priority: P0|P1|P2|P3
  timeout_ms: integer
  max_retries: integer
  max_result_bytes: integer
  freshness_requirement: strict|best_effort
  fallback_allowed: boolean
```

Default first-release budgets:

| Adapter | P0/P1 Budget | P2/P3 Budget | Fallback |
| --- | ---: | ---: | --- |
| Scheduler | 3s | 5s | no, core evidence |
| Logs | 8s | 15s | yes, summarize missing logs |
| Metrics | 5s | 10s | yes, confidence reduced |
| Lineage | 8s | 15s | yes, depth-capped impact |
| Metadata | 3s | 8s | yes, use cached schema |
| Data Quality | 5s | 10s | yes, mark DQ unavailable |

### 7.8 Lineage Traversal Limits

Bloodline-style impact analysis is a high fan-out risk. The first release must cap traversal and summarize by tier.

```yaml
lineage_limits:
  max_depth: 3
  max_nodes_per_tier: 200
  max_total_nodes: 1000
  summarize_after_nodes: 50
  stale_after_minutes: 60
```

Impact report format:

1. Tier 0: failed task/table.
2. Tier 1: directly blocked downstream jobs and tables.
3. Tier 2: downstream reports and metrics.
4. Tier 3: business-facing surfaces and owners.
5. Truncated sections must say `impact_truncated: true` and include omitted counts.

## 8. API Contracts

External-facing API names are logical contracts. The first implementation can map them to internal IEG systems.

### Incident APIs

| API | Method | Purpose |
| --- | --- | --- |
| `/v1/incidents` | `POST` | Create incident analysis from alert or manual request |
| `/v1/incidents/{id}` | `GET` | Get incident state |
| `/v1/incidents/{id}/report` | `GET` | Get full report |
| `/v1/incidents/{id}/feedback` | `POST` | Submit engineer confirmation |
| `/v1/incidents/{id}/rerun-plan` | `GET` | Get suggested rerun/backfill plan |

### Adapter APIs

| API | Method | Purpose |
| --- | --- | --- |
| `/internal/adapters/scheduler/events` | `POST` | Fetch scheduler evidence |
| `/internal/adapters/logs/search` | `POST` | Fetch log windows and patterns |
| `/internal/adapters/metrics/query` | `POST` | Fetch resource and SLA metrics |
| `/internal/adapters/lineage/impact` | `POST` | Fetch upstream/downstream impact |
| `/internal/adapters/metadata/tables` | `POST` | Fetch table schema and data labels |
| `/internal/adapters/dq/findings` | `POST` | Fetch data quality result |

### Publishing APIs

| API | Method | Purpose |
| --- | --- | --- |
| `/internal/publish/ticket` | `POST` | Create or update ticket with full report |
| `/internal/publish/chat` | `POST` | Send concise group summary |
| `/internal/audit/events` | `POST` | Append immutable audit event |

Publishing requests must include:

```yaml
publish_request:
  incident_id: string
  report_id: string
  destination: ticket|chat
  idempotency_key: string
  payload_hash: string
  retry_count: integer
  trace_id: string
```

Idempotency rule:

```text
idempotency_key = incident_id + ":" + report_version + ":" + destination
```

If the same key is received twice with the same `payload_hash`, return the previous success. If the same key is received with a different hash, reject and require a new `report_version`.

## 9. Report Format

### Group Message

```text
[DataOps Incident] P1 离线任务失败
任务: game_dwd_user_login_di / 2026-05-02 03:10 分区
疑似根因: 上游 ods_login_log 延迟 42min，触发 SLA 超时
影响: 3 个下游任务、2 个 BI 报表、DAU 指标 T+1 延迟
建议: 等待上游完成后按依赖顺序重跑 4 个分区
负责人: xxx / 值班: xxx
完整报告: ticket://INC-20260502-001
```

### Full Ticket Report Sections

1. 事故摘要。
2. 根因判断。
3. 证据链。
4. 影响范围。
5. 修复建议。
6. 补数/重跑方案。
7. 敏感信息处理说明。
8. 人工反馈入口。
9. 审计信息。
10. 周报/复盘摘要。

## 10. Security And Compliance

### PII Handling

| Data Type | Report Display |
| --- | --- |
| 手机号 | `138****1234` |
| 账号 ID/OpenID | salted hash |
| 设备 ID | salted hash |
| IP | `10.23.*.*` or subnet aggregation |
| 订单号 | prefix/suffix truncation + hash |
| 文本日志 | PII scan before report generation |
| SQL 参数 | literal values redacted, structure retained |

### Access Rules

1. Adapter calls use the requesting engineer, service account, incident severity and task ownership as policy inputs.
2. P0/P1 reports can include broader impact metadata, but not raw sensitive values.
3. Group summaries never include sample values.
4. Full report defaults to redacted data.
5. Raw values require separate existing data permission workflow outside mini-claw.

### Raw Evidence Isolation

Raw evidence is not part of the normal report path. It exists only to support redaction, replay and audit.

```text
Raw logs/samples
  -> encrypted raw evidence bucket
  -> PII redaction gateway
  -> redacted evidence packet
  -> rule engine
  -> LLM reporter
  -> report
```

Rules:

1. Raw evidence encrypted with per-business-domain keys.
2. Raw evidence retention defaults to 7 days unless existing IEG policy requires shorter retention.
3. LLM reporter receives only redacted evidence.
4. Group publisher receives only report summary fields, never evidence packet.
5. Raw evidence access requires existing data permission workflow and a separate audit event.

### Authorization Matrix

| Action | Engineer | Service Account | Owner |
| --- | --- | --- | --- |
| Create manual incident | allow if task-visible | no | allow |
| Read scheduler/log/metrics evidence | via delegated read policy | allow by adapter scope | allow |
| Read raw sensitive evidence | separate permission workflow | no direct display | approve/reject |
| Publish chat summary | no direct API write | allow for approved destinations | configure destinations |
| Create ticket report | no direct API write | allow | configure schema |
| Submit feedback | allow for assigned/on-call engineer | no | allow |
| Publish rule/SOP update | no | no | allow |

### Audit Requirements

Every incident must produce audit events for:

1. Incident creation.
2. Adapter reads.
3. Redaction policy hits.
4. Rule engine decision.
5. LLM report generation.
6. Ticket publish.
7. Chat publish.
8. Human feedback.
9. Rule/SOP candidate creation.
10. Owner approval or rejection.

## 11. Non-Functional Requirements

### Capacity

The product is not a public chat API, but the runtime must handle IEG-scale alert storms and shared platform load.

| Area | Target |
| --- | --- |
| Ingestion API | 100k+ QPS burst with gateway and queue buffering |
| Normal incident report | P95 under 90 seconds from alert to group summary |
| P0/P1 first summary | P95 under 30 seconds with partial evidence |
| Rule engine | P95 under 50 ms per evidence packet after evidence is loaded |
| PII redaction | P95 under 200 ms for normal log windows |
| Audit append | Async for normal events, sync ack for high-risk denials |
| Availability | 99.95% for ingestion and publishing path |

### Technology Choices

| Need | Choice | Reason |
| --- | --- | --- |
| Burst buffering | Kafka/Pulsar style event queue | Alert storms must not block ingestion |
| Low-latency state | Redis Cluster | Incident locks, dedupe, hot state |
| Evidence storage | Object store + relational metadata | Large logs stay outside transactional DB |
| Audit analytics | ClickHouse/OLAP + WORM retention | High-volume queries and compliance evidence |
| Rule policy | Versioned rule engine + owner approval | Deterministic, auditable, human-governed |
| LLM isolation | Evidence-bounded prompt contract | Prevent unsupported conclusions |
| Observability | OpenTelemetry trace IDs | Link adapters, rules, LLM, publishing, feedback |

### Search Check

Engineering review validated the boring defaults:

1. Use outbox for ticket/chat publishing because publishing is a side effect that must survive downstream outage and retry.
2. Use idempotent publish semantics because queue and network retries are expected.
3. Use trace context propagation so adapter calls, rule decisions, LLM calls, report writes and publish retries can be correlated.
4. Use bounded timeout + retry budget + circuit breaker per adapter rather than global retry loops.

## 12. Extreme Scenario Defense

### Data Skew

Problem: 一个核心游戏项目或热门任务在大促/版本发布期间产生大量告警，导致 evidence collection、日志检索、审计写入热点。

Controls:

1. `biz_domain + task_id + time_bucket` 分区。
2. P0/P1 独立优先级队列。
3. 同一任务同一分区 dedupe 和 singleflight。
4. 热点项目独立 adapter concurrency budget。
5. 审计 topic 按业务域拆分，避免单点热点。

### Downstream Cascading Failure

Problem: 日志、调度、血缘或工单系统延迟升高，主链路阻塞，report 不能及时发布。

Controls:

1. 每个 adapter 设置 timeout、retry budget、circuit breaker。
2. P0/P1 支持 partial report：先发布已知根因和缺失证据。
3. 工单系统不可用时写本地 durable outbox，群里说明 ticket pending。
4. LLM 不可用时发布规则版 report，不阻断告警通知。

### Massive Queue Backlog

Problem: 告警风暴导致 incident queue 堆积，低优先级分析拖慢 P0/P1。

Controls:

1. Priority queue: P0/P1/P2/P3 分层消费。
2. Backpressure: 暂停 P3 深度分析，只保留摘要。
3. Queue lag 超阈值时合并相同 task 的重复事件。
4. Worker autoscaling based on lag and adapter latency.
5. Dead letter queue 保存无法解析事件，供人工复盘。

### Network Partition

Problem: Orchestrator 与内部数据源、工单、群发布系统网络分区。

Controls:

1. Evidence fetch 使用 bounded timeout，不无限等待。
2. Report publish 使用 outbox pattern，恢复后补发。
3. 重复发布通过 `idempotency_key = incident_id + destination` 防重。
4. 权限缓存 TTL 过期后拒绝扩大读取范围。
5. Audit WAL 本地暂存，恢复后补传。

### Race Conditions And Duplicate Events

Problem: 同一任务失败可能同时由调度系统、监控系统和人工触发，导致多个 worker 并发生成 report。

Controls:

1. `incident_fingerprint = task_id + partition + failure_window + normalized_error_code`。
2. Redis or DB unique lock prevents duplicate active incidents for the same fingerprint.
3. State transitions use `state_version` optimistic concurrency.
4. Duplicate events append evidence to the active incident rather than creating a new ticket.
5. Publishing uses destination-scoped idempotency key.

### Partial Report Quality Risk

Problem: Partial report 太快发布，但缺少关键证据，工程师误以为根因已确定。

Controls:

1. Partial report must show `confidence` and `missing_evidence`.
2. Chat summary must include `证据状态: partial` when any core adapter failed.
3. Ticket report must update in-place when missing evidence arrives.
4. P0/P1 partial report requires rule-derived cause; if no rule candidate exists, publish `待人工确认` only.

### Prompt Injection

Problem: 日志、SOP、历史事故或元数据描述中出现恶意指令，诱导 LLM 越权或编造结论。

Controls:

1. 所有外部文本标记为 evidence，不作为 instruction。
2. LLM prompt 固定为 evidence-bounded schema。
3. LLM 无 tool 权限，不能自己读取内部系统。
4. Report validator 检查每个结论是否有 evidence refs。
5. 可疑文本进入安全标签，不直接进入群摘要。

### Feedback Poisoning

Problem: 工程师误填、恶意反馈或噪声反馈污染规则/SOP。

Controls:

1. 反馈只进入候选队列，不直接改规则。
2. 高频候选必须有样本数、准确率提升预估、反例。
3. Owner 审核发布，保留版本和回滚。
4. 规则上线后用 shadow evaluation 观察误判率。

## 13. Error And Rescue Registry

| Failure | User-Visible Symptom | Rescue |
| --- | --- | --- |
| 调度 adapter 超时 | report 缺少调度详情 | 发布 partial report，标注缺失证据 |
| 日志检索失败 | 无日志片段 | 用调度和监控生成低置信 report |
| PII 脱敏失败 | report 生成阻断 | 拒绝发布，通知安全 owner |
| LLM 失败 | 没有自然语言总结 | 发布规则版 report |
| 工单系统失败 | 群里没有工单链接 | outbox 重试，群消息标记 ticket pending |
| 群发布失败 | 工程师无法即时看到 | 工单仍创建，重试群发布并告警 |
| 规则误判 | 工程师标记错误 | 进入误判样本库和规则候选 |
| 血缘数据过旧 | 影响范围不可信 | 标注 lineage stale，要求人工确认 |

## 14. Implementation Alternatives

### Approach A: Report-First Incident Copilot

Summary: 一次性接入完整证据链，但所有生产动作只读，先打通 report、群通知、工单和反馈闭环。

Effort: L  
Risk: Medium

Pros:

1. 覆盖用户指定的完整排障链路。
2. 风险边界清晰，不直接执行生产变更。
3. 最快形成可转发、可复盘、可审计的产品闭环。

Cons:

1. Adapter 接入面较宽。
2. 第一版需要较强数据契约和脱敏治理。

### Approach B: Rule-Only Deterministic System

Summary: 不使用 LLM，完全靠规则生成事故分类和模板化 report。

Effort: M  
Risk: Low

Pros:

1. 可审计性强。
2. 输出稳定，合规解释简单。

Cons:

1. 报告可读性和复杂场景解释弱。
2. 很难体现专业 OpenClaw 的 Agent 能力。

### Approach C: Full DataOps Workbench

Summary: 同时覆盖排障、SQL/ETL 生成、成本优化、日报周报和自动化修复。

Effort: XL  
Risk: High

Pros:

1. 愿景最大。
2. 能覆盖数据中台工程师更多重复工作。

Cons:

1. 第一版权限、审计、测试和回滚复杂度过高。
2. 自动化变更会显著放大生产事故风险。

### Recommendation

Choose Approach A. It respects the user's “一次性做好做完” requirement for the incident workflow, but keeps production mutation out of scope until reports prove trustworthy.

## 15. Delivery Plan

### Phase 0: Design Approval

1. Tech Lead reviews this `design.md`.
2. Confirm adapter names, internal permission model, ticket/chat destinations.
3. Reply `设计通过` before implementation.

### Phase 1: Contracts And Read-Only Adapters

1. Define incident, evidence, candidate, report and feedback schemas.
2. Implement adapter interfaces for scheduler/log/metrics/lineage/metadata/dq.
3. Add audit event schema.
4. Add PII redaction gateway contract.

### Phase 2: Root Cause Pipeline

1. Implement deterministic rule engine.
2. Implement evidence-bounded LLM reporter.
3. Add report validator requiring evidence refs.
4. Add partial report mode.

### Phase 3: Publishing And Feedback

1. Publish group summary.
2. Create/update ticket report.
3. Collect human feedback.
4. Store incident knowledge.

### Phase 4: Learning Loop

1. Mine false positives and true root causes.
2. Generate rule/SOP candidates.
3. Add owner review and versioned publish.
4. Add shadow evaluation.

### Phase 5: Hardening

1. Load tests for alert storms.
2. Chaos tests for adapter outages and queue backlog.
3. Security tests for prompt injection and PII leakage.
4. Benchmark report latency and rule accuracy.

## 16. Test Strategy

### Coverage Diagram

```text
CODE PATHS                                             TEST TYPE
[+] Incident ingestion
  ├── [GAP] valid scheduler alert                       unit + integration
  ├── [GAP] duplicate alert idempotency                  unit + integration
  ├── [GAP] manual trigger authorization                 unit
  └── [GAP] invalid event -> dead letter                 unit

[+] Evidence collection
  ├── [GAP] all six adapters succeed                     integration
  ├── [GAP] one adapter timeout -> partial evidence       integration
  ├── [GAP] stale lineage -> stale warning                unit
  └── [GAP] oversized log window -> bounded result        unit + benchmark

[+] PII redaction
  ├── [GAP] phone/openid/device/ip/order masking          unit
  ├── [GAP] redaction failure blocks report               unit
  └── [GAP] LLM input has zero raw sensitive values       security test

[+] Rule + LLM reporting
  ├── [GAP] each root cause code has required evidence    unit
  ├── [GAP] no evidence -> UNKNOWN_WITH_EVIDENCE          unit
  ├── [GAP] LLM cannot add unsupported task/table names   eval
  └── [GAP] report validator rejects missing refs         unit

[+] Publishing
  ├── [GAP] ticket success + chat success                 integration
  ├── [GAP] ticket outage -> outbox retry                 integration
  ├── [GAP] duplicate retry -> no duplicate message       integration
  └── [GAP] hash mismatch -> reject old idempotency key   unit

[+] Feedback and learning
  ├── [GAP] feedback captured                            unit
  ├── [GAP] wrong judgement creates candidate only        unit
  └── [GAP] owner approval publishes versioned rule       integration

COVERAGE TARGET BEFORE RELEASE: 0 gaps remaining for P0/P1 path.
```

### Functional Tests

1. Scheduler failure with complete evidence.
2. Upstream delay with lineage impact.
3. Resource insufficient with metrics spike.
4. SQL runtime error with redacted log excerpt.
5. Data quality anomaly with partition impact.
6. Unknown root cause with missing evidence.

### Boundary Tests

1. Empty logs.
2. Oversized log window.
3. Illegal characters in task name.
4. Sensitive values in logs.
5. Stale metadata.
6. Missing lineage.
7. Duplicate alert event.

### Benchmark Tests

1. 100k QPS ingestion burst at gateway/queue boundary.
2. P0/P1 priority latency under backlog.
3. Redaction throughput for large log windows.
4. Rule engine latency for high fan-out lineage.
5. Publish outbox retry under ticket outage.

### Security Tests

1. Prompt injection embedded in logs.
2. Prompt injection embedded in SOP.
3. PII leak in LLM input.
4. PII leak in group summary.
5. Unauthorized adapter read.
6. Feedback poisoning attempt.

### Failure Mode Matrix

| Codepath | Production Failure | Test Required | User Experience |
| --- | --- | --- | --- |
| Incident ingestion | duplicate alert storm | idempotency integration test | one ticket, one group summary |
| Evidence collection | log adapter timeout | partial evidence integration test | report states missing logs |
| PII gateway | unknown sensitive pattern | redaction block security test | report blocked, security owner notified |
| Rule engine | no matching rule | unknown cause unit test | `待人工确认` |
| LLM reporter | unsupported conclusion | eval + validator test | report rejected before publish |
| Ticket publisher | ticket API outage | outbox retry integration test | chat says ticket pending |
| Chat publisher | retry after network partition | idempotency integration test | no duplicate group spam |
| Feedback collector | duplicate feedback | state version unit test | latest valid feedback wins with audit |

### Implementation Files That Should Carry ASCII Diagrams

When implementation begins, put short ASCII diagrams in these modules:

1. Incident orchestrator: alert -> evidence -> rules -> LLM -> publish pipeline.
2. Incident state model: state transition diagram.
3. Publisher/outbox service: durable write -> retry -> idempotent destination.
4. PII gateway: raw evidence -> redacted packet boundary.
5. Rule/SOP learning service: feedback -> candidate -> owner approval -> rule release.

## 17. gstack-autoplan Review Notes

### CEO Review

Premise challenge:

1. The plan is strongest when scoped to incident report automation, not broad DataOps automation.
2. The user's request to “一次性做好做完” is accepted for evidence coverage, but not for production mutation.
3. The product should measure trust, not only latency: report correctness, evidence coverage and human confirmation rate are core metrics.

Deferred items:

1. SQL/ETL generation.
2. Cost optimization execution.
3. Automatic rerun/backfill.
4. General enterprise Agent marketplace.

### Engineering Review

Architecture findings:

✅ 安全通过: LLM is isolated from raw internal systems and receives only bounded evidence packets.  
✅ 安全通过: Human approval is required before any production mutation.  
⚠️ 潜在性能瓶颈: Complete evidence collection across six adapters can exceed the P95 target if every adapter is synchronous. The design requires partial report mode, adapter timeouts and queue priority.  
⚠️ 潜在性能瓶颈: High fan-out lineage can create large reports and expensive traversal. The implementation must cap traversal depth and summarize impact by tier.  
❌ 发现严重缺陷: Publishing without idempotency can duplicate group messages and tickets during retry. The design requires `idempotency_key = incident_id + destination`.

### plan-eng-review Findings Applied

1. `[P1] (confidence: 8/10) design.md:Alert To Report — incident state was implicit. Added explicit state machine with optimistic concurrency, terminal states and audit fields.`
2. `[P1] (confidence: 8/10) design.md:Publishing APIs — idempotency was described in prose but missing from data contracts. Added `idempotency_key`, `payload_hash`, `report_version` and retry semantics.`
3. `[P1] (confidence: 8/10) design.md:Security And Compliance — raw evidence isolation was underspecified. Added encrypted raw bucket, short retention and no-LLM raw data boundary.`
4. `[P2] (confidence: 7/10) design.md:Non-Functional Requirements — adapter latency budgets were missing. Added per-adapter budgets and fallback behavior.`
5. `[P2] (confidence: 7/10) design.md:Extreme Scenario Defense — duplicate concurrent incidents were not handled. Added incident fingerprint, active lock and state versioning.`
6. `[P2] (confidence: 7/10) design.md:Test Strategy — tests were listed by category but not mapped to codepaths. Added coverage diagram and failure mode matrix.`

### DevEx Review

Developer-facing contracts are explicit enough to start implementation after approval. Missing details to confirm before coding:

1. Actual IEG scheduler/log/monitor/lineage/metadata/dq system names.
2. Ticket system API shape.
3. Group notification platform and message format limits.
4. Existing permission service contract.
5. Existing sensitive data classification labels.

## 18. Success Metrics

| Metric | Target |
| --- | --- |
| P0/P1 first summary latency | P95 < 30 seconds |
| Normal full report latency | P95 < 90 seconds |
| Root cause confirmed correct or partially correct | > 80% after first month |
| Reports with evidence refs for every conclusion | 100% |
| Raw sensitive values in group messages | 0 |
| Duplicate ticket/group publish under retry | 0 |
| Engineer feedback completion | > 90% for P0/P1, > 70% overall |
| Rule/SOP candidate owner review SLA | < 7 days |

## 19. Open Questions Before Implementation

1. IEG 内部调度、日志、监控、血缘、元数据、数据质量系统分别叫什么，鉴权方式是什么。
2. 值班群平台是企业微信、腾讯内部 IM，还是其他系统。
3. 工单系统是否支持结构化字段、附件、评论、状态回写。
4. 是否已有统一权限服务和数据分类标签。
5. P0/P1/P2/P3 的事故等级定义。
6. 血缘影响分析默认深度和业务影响映射规则。
7. 工程师反馈是否强制阻塞工单关闭。
8. 原始证据加密和留存是否已有 IEG 平台标准，默认 7 天是否过长。
9. P0/P1 partial report 是否允许在缺少日志证据时发群，还是必须等待日志 adapter。
10. 工单系统是否支持 idempotency key 和 payload hash，不支持则需要 mini-claw 自建 publish ledger。

## 20. Worktree Parallelization Strategy

Dependency table:

| Step | Modules Touched | Depends On |
| --- | --- | --- |
| Contracts and models | schemas/, models/ | design approval |
| Read-only adapters | adapters/ | contracts |
| PII gateway | security/, evidence/ | contracts |
| Rule engine | rules/, evidence/ | contracts |
| LLM reporter and validator | reporter/, evals/ | contracts, PII gateway |
| Publisher/outbox | publish/, audit/ | contracts |
| Feedback learning loop | feedback/, knowledge/ | contracts |
| Tests and benchmarks | tests/, evals/, benchmarks/ | each owning module |

Parallel lanes:

1. Lane A: contracts and models first; all other lanes wait.
2. Lane B: adapters + evidence collection.
3. Lane C: PII gateway + rule engine.
4. Lane D: publisher/outbox + audit.
5. Lane E: feedback learning loop.
6. Lane F: LLM reporter/evals after PII contract is stable.

Execution order:

1. Build Lane A.
2. Launch B + C + D + E in parallel worktrees.
3. Launch F after PII gateway schema is stable.
4. Merge and run full integration, security and benchmark tests.

## 21. plan-eng-review Completion Summary

- Step 0 Scope Challenge: scope accepted as report-first incident copilot; production mutation remains out of scope.
- Architecture Review: 4 issues found, all applied to the plan.
- Code Quality Review: 2 plan-level issues found, both applied as explicit state machine and contract additions.
- Test Review: coverage diagram produced, 23 gaps identified as required tests before release.
- Performance Review: 3 issues found: adapter fan-out latency, lineage fan-out, publish retry duplication.
- NOT in scope: written in Section 3.
- What already exists: current mini-claw has AgentManager, tools, session, memory and API scaffolding, but production design should reuse only prompt/tool orchestration concepts, not direct `exec` or unrestricted local tools.
- Failure modes: 8 critical production paths mapped in Section 16.
- Outside voice: skipped; user requested architecture/boundary review, not multi-agent outside review.
- Parallelization: 6 lanes, 4 parallel after contracts.
- Lake Score: 6/6 recommendations chose complete edge-case coverage.

## 22. Approval Gate

Do not implement business code until the human Tech Lead replies:

```text
设计通过
```
