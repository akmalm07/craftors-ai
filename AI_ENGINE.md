# AI engine

Provider mode now runs separate planning and generation calls with project memory, reviewed source retrieval, checkpointing, and final validation. See [ENGINEERING_UPGRADE.md](ENGINEERING_UPGRADE.md).

The AI Builder submits the prompt, current specification, active project requirements, recent conversation, relevant historical records, the previous report, and catalog data to the selected server-side provider. The first tool call creates an engineering plan and identifies questions and research queries. The worker retrieves sources and makes a second call for `submit_design_plan`, with up to 12 operations and engineering configuration. Pydantic validates the response and the worker dispatches operations through the same entry point used by the direct controls.

OpenAI and compatible endpoints use streaming Chat Completions. Anthropic uses Messages tool input deltas. Gemini uses streaming function calls. Model defaults, allowlists, and credentials are configured in the environment. The configured compatible base URL is trusted operator input. The browser receives provider names, model names, and configuration status.

- Live provider runs stream job stages while the server assembles a structured response. A final chat message is published once the plan completes.
- Invalid design operations can trigger one provider repair. Provider requests receive one transient retry. The worker records actual input and output tokens when supplied and computes cost only for configured model prices.
- Both provider requests and CAD compilation can be cancelled. A successful message is recorded after publication. A missing provider or rejected key surfaces an error rather than switching modes.
- Local commands are deterministic and selected explicitly in the chat composer. They cover the five reference families, named width, depth, height, or wall dimensions, relative increases, material, enclosure vents and mount options, port side, and selected battery or sensor edits.

Inspection, validation, clearance analysis, revision operations, and export are available through the dedicated workspace controls and API. The agent sees the existing results as context. Arbitrary scripts and executable tool arguments have no entry point.

See the provider documentation for [OpenAI tool calls](https://developers.openai.com/api/docs/guides/function-calling), [Anthropic tool use](https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview), and [Gemini function calling](https://ai.google.dev/gemini-api/docs/function-calling).

## Engineering graph and AI-native verification

Prompt jobs run through a LangGraph state graph in `craftors/pipeline.py`:

`understand → research → design → apply → plan_tests → compile → verify → (repair → apply …) → finish | approve`

- **understand** produces the structured engineering plan, including `target_device` for fitted accessories. Device names resolve against the reviewed registry in `craftors/devices.py`.
- **research** searches the local reviewed corpus. With the OpenAI provider it also calls the Responses API `web_search` tool, falling back to `web_search_preview`. Citations are stored as untrusted `web` sources. Set `CRAFTORS_WEB_SEARCH=0` to disable it, or `OPENAI_WEB_SEARCH_MODEL` to use a different model. A failed or slow search never blocks a design.
- **design** returns bounded operations. A case, cover or bumper for a registered device always comes from `create_device_case`. A primitive box answer is replaced, which fixes the earlier "rectangle instead of a case" behavior.
- **plan_tests** asks the model for additional declarative tests through `create_verification_plan`. These tests are data, not code. Product defaults always run and cannot be removed or weakened. Individually invalid proposals, such as a minimum above its maximum, are dropped.
- **compile / verify** run the CAD subprocess, which also executes every test against the compiled solids (`craftors/fitted.py`). Results become `TEST_*` findings and a `verification` summary in the report.
- **repair** sends failed tests to the model. A change-only answer is composed onto the previous plan. If the model cannot produce an applicable plan, deterministic engineering rules (`verification.auto_repair`) continue from the last compiled candidate. An explicitly requested material is kept, and a conflict is reported rather than silently changed. The loop is bounded to five compiles and three AI repairs.
- **approve**: the user is asked only when an AI change would overwrite a value they set with the Manual tools, or remove something they added. `approval.py` finds the last author of each value from the saved revisions. Other AI changes apply directly and can be undone. The candidate is verified and repaired first, and consent covers the overwritten values, so a repair elsewhere does not ask again. Typed local commands and templates do not count as hand edits.

## Design library (RAG)

Each published revision is parsed into a clean, versioned JSON record by `craftors/library.py` (`craftors.design-document/1`). The record holds the title, family, requirements, parameters, components, hardware, device, materials, environment, options, verification summary and a material-cost estimate. It is built only from validated design data, and never contains code. Records are stored in `design_documents`.

Retrieval combines two rankings with reciprocal rank fusion (k = 60):

- **BM25:** Okapi BM25 (k1 = 1.2, b = 0.75) over field-labeled tokens. It is scored in Python over the documents the caller may open, up to 5,000 candidates.
- **Embeddings:** stored in PostgreSQL with pgvector, `vector(256)` with an HNSW cosine index, using the `pgvector/pgvector:pg17` image.
  - **Model:** OpenAI `text-embedding-3-small` at 256 dimensions when a key is set.
  - **Fallback:** a deterministic hashed embedding (`hash-256-v1`), which is lexical rather than semantic.
  - **Other databases:** SQLite keeps vectors as JSON, for development and tests only.

Access follows project ownership. Example projects are public.

For a blank project, the research step offers the top three verified matches to the AI as `library_matches`. The AI can start from one with `use_library_design`, then make only the small edits the customer asked for. The pipeline then:

- **Re-checks access:** the library design must still be accessible to the project owner.
- **Re-plans tests:** verification tests are planned again for the adapted design.
- **Records the source:** the source revision is added to the design's assumptions.

In local mode, words such as "based on the existing" trigger reuse.

API:

- `GET /api/library/search?q=` searches the library.
- `GET /api/library/documents/{revision_id}` returns one record.
- `POST /api/library/reindex` rebuilds missing records, or records embedded with another model.

## Evaluation suite

`python -m benchmarks.eval --mode local|provider [--check]` runs `benchmarks/eval_scenarios.json` through the real API. The scenarios cover cases, electronics, environments, known conflicts and library reuse. The suite scores:

- **Outcome accuracy:** whether the verified result matches the expected one.
- **Expectation coverage:** whether the expected operations, tests and material appear.
- **Builds, time and provider cost** per scenario.

Reports go to `output/eval/`. `--check` enforces `benchmarks/eval_thresholds.json`. The local run is part of pytest (`tests/test_eval.py`).
