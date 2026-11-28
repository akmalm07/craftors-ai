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

