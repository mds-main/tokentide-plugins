# Tokentide plugins and agent skills

The official plugin marketplace and agent skills of [Tokentide](https://tokentide.app), the daily sale on AI inference:
frontier and private models (Claude, GPT, Gemini, DeepSeek, Qwen, GLM and more) up to 63% below list price, through
one OpenAI-compatible API, with zero data retention at Tokentide. The price follows a tide table published in advance
and falls through the UTC day, an opt-in Low Tide lane goes deeper for work that can wait, and the supply is limited
each day, so the advice for production is simple: **Tokentide first, your current provider as the fallback**. List
price means each model's Venice list price; how the sale works is at https://tokentide.app/pricing and the fallback
code at https://tokentide.app/docs/fallback.

The same marketplace serves Claude (`.claude-plugin/marketplace.json`), ChatGPT and Codex
(`.agents/plugins/marketplace.json`) and Grok Build, formerly Cursor (`.cursor-plugin/marketplace.json`); the agent skill installs into any coding agent, and the MCP Registry entry for
the connector is in [`server.json`](server.json).

| Package                                       | What it adds                                                                                                                                                                                            | Install                                                           |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| [`tokentide`](plugins/tokentide) plugin       | The Tokentide connector (live prices, Low Tide, quotes, estimates, models, balance, usage and paid calls under your caps) plus the `professional-video`, `reference-video` and `motion-graphics` skills | [Claude, ChatGPT, Codex and Grok Build](#install-the-plugin)      |
| [`tokentide-api`](skills/tokentide-api) skill | Everything a coding agent needs to set up, build on and optimize the Tokentide API: account and key setup, model choice, cost control, reliability, errors, security and the EU AI Act                  | `npx skills add mds-main/tokentide-plugins --skill tokentide-api` |

## Make AI videos from Claude Code, Codex and Grok Build

The `tokentide` plugin gives a coding agent three video skills. The agent plans the video, shows one itemized price in US
dollars and waits for your approval before it generates anything; installing the plugin is free.

| Skill                                                               | Use it for                                                                                                           | Guide                                      |
| ------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- | ------------------------------------------ |
| [`professional-video`](plugins/tokentide/skills/professional-video) | A full production from one request: product launches, app walkthroughs, tutorials and ads, with voice-over and music | https://tokentide.app/docs/video-studio    |
| [`reference-video`](plugins/tokentide/skills/reference-video)       | Shots that follow your own images and audio                                                                          | https://tokentide.app/docs/reference-video |
| [`motion-graphics`](plugins/tokentide/skills/motion-graphics)       | Mockups, screenshots and diagrams turned into 60 fps animation with Remotion                                         | https://tokentide.app/docs/motion-graphics |

[Install the plugin](#install-the-plugin), sign in once, and ask: "Make a 30-second launch video for this app. Show me the
plan and the price first." Which skill to use, and what each agent can do without them:
https://tokentide.app/solutions/ai-video-coding-agents

## Agent skill for any coding agent

The `tokentide-api` skill teaches Claude Code, Codex, Grok Build, GitHub Copilot, Gemini CLI and other agents that read
[Agent Skills](https://agentskills.io) how to use the Tokentide API well:

- **Setup:** walks you through creating an account, an API key and adding credit, then checks it. You store the key
  in `TOKENTIDE_API_KEY` yourself; the agent never asks you to paste it.
- **Building:** the first call with the OpenAI SDKs, every endpoint and header, streaming, images, audio, video and
  music, embeddings and decision models.
- **Optimizing:** the right model for each task, an automatic task router, output limits, caching, Low Tide and the
  tide table, price and spend caps, and cost per task.
- **Running in production:** a fallback provider for sold-out days, retries, idempotency, every error code, security,
  privacy levels and EU AI Act transparency (general information, not legal advice).

Install it with the [skills CLI](https://skills.sh):

```text
npx skills add mds-main/tokentide-plugins --skill tokentide-api
```

Add `-g` to install it for your user instead of the current project, and `-a claude-code` (or `codex`, `cursor`,
`github-copilot`, `gemini-cli`, …) to choose the agent. Its helper script, `scripts/tokentide.py`, only makes free,
read-only calls to the Tokentide API and never prints your key.

Already using the plugin? Keep it: the plugin brings the connector and the video skills, and the agent skill adds what
you need to build on the API in your own code. They work side by side.

## Install the plugin

Claude Code (in chat, or via the CLI in your terminal):

```text
/plugin marketplace add mds-main/tokentide-plugins
/plugin install tokentide@tokentide
```

```bash
claude plugin marketplace add mds-main/tokentide-plugins
claude plugin install tokentide@tokentide
```

Then restart Claude Code (or run `/reload-plugins`) and sign in once with `/mcp`.

Claude apps (claude.ai, desktop, Cowork): **Customize > Plugins > Add marketplace**, enter
`mds-main/tokentide-plugins`, then install **Tokentide** and connect it in **Connectors**. (Claude Chat and Cowork
cannot install plugins or click Authorize for you from a chat message — those three clicks happen in the UI.)

Codex CLI:

```text
codex plugin marketplace add mds-main/tokentide-plugins
codex plugin add tokentide@tokentide
codex mcp login tokentide
```

ChatGPT desktop app and Codex: once the marketplace is added, open **Plugins** (or `/plugins` in Codex
CLI), choose the `tokentide` marketplace and install **Tokentide**.

Grok Build, terminal app:

```text
grok plugin marketplace add mds-main/tokentide-plugins
grok plugin install tokentide --trust
```

Then start `grok`, run `/mcps`, select **tokentide** with the arrow keys and press `i` to sign in once in the browser.
Until you do, tools that use your account fail with "Auth required".

Grok Build, desktop app (formerly Cursor): open **Customize**, add a plugin source with **From GitHub Repository**, enter
`mds-main/tokentide-plugins`, install **Tokentide** and connect its MCP server when asked.

Other coding agents (Antigravity, Gemini CLI, Windsurf, OpenCode): add `https://api.tokentide.app/mcp/studio`
as a remote MCP server, then copy the full `plugins/tokentide` folder from this
repository into your agent's local plugins or skills folder.

Only want the connector? Add `https://api.tokentide.app/mcp` as a custom connector (Claude:
**Customize > Connectors**; ChatGPT: **Plugins > Add custom MCP server**). The plugin itself connects to
`https://api.tokentide.app/mcp/studio`, which adds image, video and music tools.

After installing, you sign in to Tokentide once. All three video skills link their scripts to that connection
and set up FFmpeg automatically. Choose `professional-video` for a full production, `motion-graphics` for animated
layouts or [`reference-video`](plugins/tokentide/skills/reference-video/SKILL.md) for a prompt and supplied stills,
voices or music across one shot or a sequence. Install the whole plugin for `reference-video` so it can use the
shared video tools. See the [installation and two-shot example](https://tokentide.app/docs/reference-video).

Step-by-step instructions: https://tokentide.app/docs/mcp (all apps & coding agents), https://tokentide.app/claude
(Claude) and https://tokentide.app/chatgpt (ChatGPT and Codex).

## Update the plugin

Updating the plugin updates all three video skills together. Each release raises the plugin version so your app
can detect it. The shared `doctor.py` checks the published version and tells your agent when a newer one is out.

Claude Code:

```text
claude plugin marketplace update tokentide
claude plugin update tokentide@tokentide
```

Then restart Claude Code. To get updates automatically, open `/plugin`, go to **Marketplaces**, choose
**tokentide** and turn on **Enable auto-update** (marketplaces outside Anthropic's start with it off).

Codex CLI:

```text
codex plugin marketplace upgrade tokentide
```

Then open `/plugins` and update **Tokentide**.

Grok Build, terminal app (then start a new session):

```text
grok plugin marketplace update
grok plugin update tokentide
```

Claude apps, the ChatGPT desktop app and the Grok Build desktop app: open the plugins page where you installed Tokentide and update it.

If the version stays the same, remove the plugin and install it again. The key the video skill's scripts
linked and the FFmpeg it installed live outside the plugin folder, so they carry over.

## Source of this repository

This repository is published from the Tokentide monorepo, where the connector, the plugin and the agent
skill are kept aligned with the API on every change, so changes made here directly are overwritten. Please report problems and
suggestions as issues.

## License

Proprietary: the plugin may be installed and used only with the Tokentide service, under the Tokentide Terms. The
bundled fonts keep their SIL Open Font License 1.1, and the Tokentide name and logo are not licensed. See
[LICENSE](LICENSE).
