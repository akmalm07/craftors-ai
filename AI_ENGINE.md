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
- **approve**: edits to an existing design are verified and repaired first. Consent is then requested once for the final candidate, together with its verification summary.
