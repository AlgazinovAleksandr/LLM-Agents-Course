# LLM Agents Course

**Lecturer:** Aleksandr Algazinov - https://algazinovaleksandr.github.io/

## Overview

This course is about how large language models actually work and how you can use them to build agent systems that do something useful. The course is taught bottom-up. We start with the mechanics of the model itself - tokenization, the transformer architecture, how text gets generated, and how inference works. From there we move to the agent and its parts: tools and function calling, RAG, context management, and persistent memory - what the next model call should contain, what survives across calls, and how to retrieve it. Then to systems: when multiple agents help, how they delegate work and coordinate shared state, how frameworks implement these choices, and advanced reasoning methods. And finally to practice - agentic coding, a close look at real agent systems and the evidence that they work, and what it takes to run an agent in production: evaluation, security, cost. We close on the open research frontier. Throughout, the emphasis is on concepts rather than on particular libraries. The frameworks in this field get updated and outdated fast. The ideas underneath them - the agent loop, the tool contract, the decision about what goes into context - do not.

## Lecture Plan

*The plan is not final: the order of topics, their composition, and how they are distributed across lectures may change.*

Slides are in [`lecture_slides/`](lecture_slides/). Linked lectures have slides available; lectures marked as planned do not have slides yet. The numbers in the table match the file names.

| # | Lecture | Topics |
|---|---|---|
| 00 | **[Course Introduction](lecture_slides/00_course-introduction.pdf)** | &bull; The agent harness as the motivating example<br>&bull; Six waves of agent development<br>&bull; Breaking a harness down into the building blocks this course teaches<br>&bull; The course arc, the group project, and grading |
| 02 | **[LLM Fundamentals](lecture_slides/02_llm-fundamentals.pdf)** | &bull; Tokenization (BPE) and word embeddings<br>&bull; How a transformer works: Q/K/V, and what attention actually computes<br>&bull; Next-token prediction - why a model does not "think", it generates<br>&bull; Generation parameters: temperature, top-p, top-k, min-p, repetition penalties<br>&bull; Determinism and its limits<br>&bull; Reasoning effort as a generation knob |
| 03 | **[LLM Inference & Serving](lecture_slides/03_llm-inference-and-serving.pdf)** | &bull; Prefill and decode; serving metrics TTFT and TPOT<br>&bull; The KV cache and prefix reuse<br>&bull; Static vs. continuous batching, PagedAttention<br>&bull; Constrained decoding<br>&bull; From weights to an endpoint: quantization (GGUF, GPTQ, AWQ), vLLM vs. SGLang, latency triage<br>&bull; Briefly: speculative decoding |
| 04 | **[Introduction to Agents](lecture_slides/04_introduction-to-agents.pdf)** | &bull; From classical ML to LLMs to LLM agents: control vs. universality<br>&bull; What an agent is - it need not involve an LLM at all: rule-based and RL agents, autonomy as a scale<br>&bull; The anatomy of an LLM agent, and termination: the part you have to write<br>&bull; Workflow vs. agent: routing, reflection, orchestrator-worker, ReAct, Plan-and-Execute<br>&bull; Build vs. adopt: write your own loop, or take an existing harness<br>&bull; Human-in-the-loop as architecture; when not to use an agent |
| 05 | **[Agent Development Basics](lecture_slides/05_agent-development-basics.pdf)** | &bull; Agent tools, their categories, and their contracts<br>&bull; Function calling end to end with raw provider SDKs and the wire format<br>&bull; A bounded tool loop: typed arguments, validation, and parallel calls<br>&bull; Structured output and constrained decoding; validation and repair<br>&bull; Timeouts, backoff, idempotency, per-call logs, and token accounting<br>&bull; Computer-use and browser agents |
| 06 | **[RAG: Basics, Practice, and Custom Retrieval](lecture_slides/06_rag-in-practice.pdf)** | &bull; The knowledge problem, chunking, contextual retrieval, and embeddings<br>&bull; Parent/child and sentence-window retrieval; adapting chunks to the corpus<br>&bull; Vector stores and ANN search; hybrid dense + BM25 retrieval with reciprocal rank fusion<br>&bull; Demo: the Backrooms Archive RAG pipeline with LlamaIndex<br>&bull; Two-stage retrieval, training sets, hard negatives, and reranking with GBDT or a cross-encoder<br>&bull; Stage-specific recall@k, MRR, nDCG, and retrieval serving trade-offs |
| 07 | **[Memory in Agents & Agentic RAG](lecture_slides/07_memory-сontext-and-agentic-rag.pdf)** | &bull; Effective context length, context degradation, and common context failures<br>&bull; Managing context: map-reduce, summaries, retrieval, offloading, and reconstruction<br>&bull; Working and long-term memory: episodic, semantic, and procedural; persistent records and supporting evidence<br>&bull; Memory selection through recency, importance, and relevance; Smallville and MemGPT<br>&bull; Harness compaction, durable instructions, and preserving access to source material<br>&bull; Agentic RAG: corrective, self, adaptive, multi-hop, and GraphRAG |
| 08 | **[Multi-Agent Systems](lecture_slides/08_multi-agent-systems.pdf)** | &bull; When multiple agents help; coordination costs and comparison under matched budgets<br>&bull; Five composable patterns: sequential, orchestrator-worker, hierarchical, group chat, and debate<br>&bull; Delegation specifications, handoff contracts, ownership, and acceptance checks<br>&bull; Subagents with isolated contexts; deciding what to delegate and what to return<br>&bull; Shared state: conflicting writes, stale reads, and consistency mechanisms<br>&bull; Bounded execution, progress detection, explicit exit outcomes, and escalation |
| 09 | **[Agent Frameworks Landscape](lecture_slides/09_agent-frameworks-landscape.pdf)** | &bull; Choosing between provider SDKs, visual workflows (n8n), and agent frameworks<br>&bull; LangChain, LCEL, and legacy AgentExecutor; LangGraph state, reducers, and conditional edges<br>&bull; Checkpoints, durability, human-in-the-loop, unattended runs, replay, and idempotency<br>&bull; Demo: Campus Lost & Found with specialist agents, tool access, evidence, and cross-thread memory<br>&bull; create_agent middleware and Deep Agents; AutoGen and Microsoft Agent Framework<br>&bull; Termination controls, explicit execution budgets, and budget exhaustion outcomes |
| 10 | **[Advanced Reasoning Methods](lecture_slides/10_advanced-reasoning-methods.pdf)** | &bull; Zero-shot and few-shot prompting; chain-of-thought and its limits<br>&bull; Budget forcing, self-consistency, and best-of-N selection<br>&bull; Tree of Thoughts and the generator-verifier paradigm<br>&bull; Executable, trained, and LLM-based verifiers<br>&bull; Program-of-Thoughts and SGR<br>&bull; DSPy signatures, modules, and optimizers, with code examples |
| 11 | **[Agentic Coding: From Vibe Coding to Agentic Engineering](lecture_slides/11_agentic-coding.pdf)** | &bull; Vibe coding vs. agentic engineering; is writing code really the bottleneck?<br>&bull; Instruction files, skills, and context hygiene in a coding agent<br>&bull; Permission modes, hooks, guardrails, and sandboxing<br>&bull; Extending the harness: skills vs. plugins vs. MCP<br>&bull; Spec-driven development, and TDD as a way to steer a coding agent<br>&bull; Independent review: cross-model review and CI checks<br>&bull; Followed by a hands-on session: a project built end to end with a coding agent |
| 12 | **Real Agent Systems: Mechanics, Evidence, Patterns** *(planned)* | &bull; Comparing mechanisms across real systems: role pipelines, deep-research agents, and persistent personal agents<br>&bull; Systems with numbers behind them: SWE-bench-class coding agents, Voyager, Reflexion<br>&bull; Agent benchmarks in their own right: SWE-bench, GAIA, WebArena, OSWorld, τ-bench - and why a score means nothing without its harness<br>&bull; The binding constraint: model vs. harness vs. operator |
| 13 | **[AgentOps](lecture_slides/13_agentops.pdf)** | &bull; Outcome, step, and trajectory evaluation; task success, partial credit, pass@k, pass^k, and repeatability<br>&bull; Task-specific metrics: precision/recall and error costs for incident triage; faithfulness and completeness for research summaries<br>&bull; Deterministic graders, LLM-as-judge bias, and calibration with human judgments<br>&bull; Unit, integration, and load tests; traces, failure diagnosis, and data handling<br>&bull; Direct and indirect prompt injection, guarded actions, and CaMeL<br>&bull; Token and run budgets, caching, latency, retries and recovery, circuit breakers, fallbacks, and scheduled runs with independent monitoring |
| 14 | **Frontiers** *(planned)* | &bull; The agent harness as a research frontier<br>&bull; Self-improving and self-creating agents (Ouroboros)<br>&bull; World models, and the case against LLMs<br>&bull; Is AGI the goal?<br>&bull; What becomes scarce for humans |

## Seminars and Demos

Each seminar lives in its own folder with a README that covers setup and how to run it. All demos use [OpenRouter](https://openrouter.ai) with free-tier models, so a free key is enough. Each demo has its own `.env.example`; copy it to `.env` inside that demo and fill in your key. The root `.gitignore` keeps local environment files out of Git across all demos.

| # | Folder | Lecture | What is inside |
|---|---|---|---|
| 1 | [demo1-intro-llms](demo1-intro-llms/) | 02 · LLM Fundamentals | &bull; A notebook that turns every generation parameter through the API - temperature, top-k, top-p, penalties, `max_tokens`, reasoning effort - and shows the next-token distribution via `logprobs`<br>&bull; A minimal FastAPI service (a joke generator with creativity presets and configurable reasoning) packaged with Docker, as a template for the group project |
| 2 | [demo2-rag](demo2-rag/) | 06 · RAG | &bull; The Backrooms Archive: a Streamlit document browser and question-answering app over 50 bundled English articles<br>&bull; LlamaIndex sentence-aware chunking, local CPU embeddings, a persisted vector index, and top-5 retrieval<br>&bull; One OpenRouter generation request per question, with numbered source references<br>&bull; Standalone Docker Compose setup and offline backend/UI tests |
| 3 | [demo3-lost-and-found](demo3-lost-and-found/) | 09 · Agent Frameworks Landscape | &bull; Campus Lost & Found: student conversations with photo and text reports<br>&bull; Two OpenRouter agents in a LangGraph workflow with typed tool calls, evidence cards, and cross-thread SQLite memory<br>&bull; Standalone Docker Compose setup and an offline classroom replay |

Demo 2 runs embeddings locally using `BAAI/bge-small-en-v1.5`; OpenRouter generates the answers. Its first run downloads the embedding model and builds the index. The demo README includes a preparation command that does this before class without a generation request. The corpus is included, and Docker volumes retain the model cache and index between starts.

## Grading

**Grade = 0.4 × project proposal + 0.6 × final defense**

Projects are done in teams of four. Each stage is marked out of 10. The full rules - teams, repository requirements, presentation format, attendance - are in [GROUP_PROJECT.md](GROUP_PROJECT.md).

### Project Proposal - 10 points

- **4** - an idea that actually makes sense: what problem it solves, and why it needs an LLM
- **4** - a working MVP: 1 point for running live, 1 for a clean and well-organized repository, 2 for the core LLM feature
- **2** - answers to technical questions

### Final Defense - 10 points

- **2** - Deployment and access
- **2** - Delivered functionality
- **2** - Experiments and results
- **2** - Engineering decisions and technical depth
- **2** - Individual answers

The first four criteria are shared team points. Deployment is optional, and teams that skip it forgo its two points. See the [final-defense rules](GROUP_PROJECT.md#final-defense-10-points) for the detailed rubric, deadline, and service check.
