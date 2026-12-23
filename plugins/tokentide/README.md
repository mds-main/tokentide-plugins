# Tokentide for Claude, ChatGPT, Codex and Grok Build

Tokentide is the daily sale on AI inference: frontier and private AI models below list price (each model's Venice
list price) through one OpenAI-compatible API, with zero data retention at Tokentide. The price follows a tide table
published in advance and falls through the UTC day, an opt-in Low Tide lane is cheaper still for work that can wait,
and the supply is limited and renews every day at 00:00 UTC. This plugin connects Claude, ChatGPT, Codex or Grok Build to your
Tokentide account and adds three video skills (`professional-video`, `reference-video` and `motion-graphics`).

Building an app on Tokentide? Make it your first provider and keep your current one as the fallback: whenever
Tokentide can't serve a request (today's supply sold out, no credit, a spend cap, a rate limit or an incident), your
app carries on with your usual provider, and refused requests are never charged. The code for Anthropic, OpenAI,
Gemini and other providers is at https://tokentide.app/docs/fallback.

## What's inside

- **Tokentide connector** (`https://api.tokentide.app/mcp/studio`). Your agent can explain how Tokentide
  pricing works (tide prices, Low Tide, quotes, the daily reset, job cutoffs), read the live market,
  estimate and quote costs before you spend, browse the model catalog, show your balance, caps and
  usage, run chat, embeddings and decision requests under your own price caps, generate and edit
  images, create video and music jobs (finished files come back as download links), and link the video
  skill's scripts to your account.
- **Professional video skill** (`skills/professional-video`). Produces any kind of studio-grade video
  (`16:9`, `9:16` or `1:1`) — films, personal stories, app/SaaS walkthroughs and tutorials, commercials,
  explainers, trailers and social campaigns for YouTube, TikTok, Instagram Reels, X, LinkedIn or direct
  delivery — with Tokentide's image, video, voice and music models and FFmpeg. It grounds every real
  visual anchor first (asking for multi-angle reference photos for real subjects, capturing live apps or
  sites via browser or computer-use tools — pausing at the login screen when gated — or locking style
  sheets), and proposes the **Pro** tier by default (**Seedance 2.5 Flash** for video, **ElevenLabs TTS
  v4 Turbo** for voice-over, **Lyria 3 Pro** for music, and **ElevenLabs Sound Effects v2** for FX, plus
  live Pro image models) alongside all three levels (**Essential**, **Pro**, **Max** — built from the
  newest models on Tokentide, Arena leaderboard ratings for video and images, and the skill's estimate for
  voice, music and SFX) or your own custom model picks. You get the full itemized price before anything is made.
- **[Reference video skill](https://tokentide.app/docs/reference-video)** ([`skills/reference-video`](skills/reference-video/SKILL.md)). Directs a single shot
  or a sequence from your prompt, original images, audio and details extracted from briefs or web pages. It assigns
  each reference a role, checks the plan against available models, quotes the takes, and uses FFmpeg to join
  reviewed shots with a continuous soundtrack. It accepts stills and sound as media inputs and excludes input
  footage. Generation can vary. The skill compares the takes and final edit to the originals. Local assembly
  requires the full plugin with its shared video scripts.
- **Motion graphics skill** (`skills/motion-graphics`). Turns flat UI mockups, slides and diagrams into 60 fps
  agency motion graphics (`16:9`, `9:16` or `1:1`) — 3D perspective scrolling social feeds, multi-device ecosystems,
  animated persona/network clusters and diagonal reveal plates — combining deterministic **Remotion** 3D/SVG compositing
  with Tokentide's media API (**Muse Image 2** for all images, clean plates and portrait restoration; **Kling 4.5
  Preview** for Living Screens inside UI cards/devices and seamless `start == end` looping backdrops; **Lyria 3 Pro**
  and **ElevenLabs SFX v2** for frame-exact motion sound design). Exports clean text-free plates, previews with editable
  `props.json`, optional transparent alpha overlays and separated audio stems, always quoting the full price first.

One package serves every host: `.claude-plugin/plugin.json` and `.mcp.json` describe it to Claude;
`plugin.json` and `mcp.json` (the portable Agent Plugins format, with OpenAI's listing and sign-in
settings) describe it to ChatGPT and Codex; `.cursor-plugin/plugin.json` describes it to the desktop app of Grok
Build, formerly Cursor (its terminal app reads the Claude files). All three skills are shared.

## Use it

1. Install the plugin from the Tokentide marketplace, `mds-main/tokentide-plugins`.

   Claude Code:

   ```text
   /plugin marketplace add mds-main/tokentide-plugins
   /plugin install tokentide@tokentide
   ```

   In the Claude apps, open **Customize > Plugins**, add the marketplace and install **Tokentide**.
   Full instructions: https://tokentide.app/claude

   Codex CLI:

   ```text
   codex plugin marketplace add mds-main/tokentide-plugins
   codex plugin add tokentide@tokentide
   ```

   Or open `/plugins` in Codex, or **Plugins** in the ChatGPT desktop app, and install **Tokentide** from
   the `tokentide` marketplace. Full instructions: https://tokentide.app/chatgpt

   Grok Build, terminal app:

   ```text
   grok plugin marketplace add mds-main/tokentide-plugins
   grok plugin install tokentide --trust
   ```

   In the Grok Build desktop app (formerly Cursor), open **Customize**, add a plugin source with **From GitHub
   Repository**, enter `mds-main/tokentide-plugins` and install **Tokentide**. Full instructions:
   https://tokentide.app/docs/mcp#grok-build

2. Sign in once. Your app opens a Tokentide sign-in page (in Codex CLI, run `codex mcp login tokentide`;
   in the Claude Code terminal, `/mcp`; in the Grok Build terminal, `/mcps`, select tokentide and press `i`); you choose a daily spending cap and a privacy mode, and Tokentide
   creates an API key just for this connection. Revoke it any time under **Dashboard > API keys**.
3. Ask, for example: "How does Tokentide pricing work?", "When is the cheapest time today to run 2
   million tokens on the best coding model?", "What did I spend this week?", or "Use /professional-video to
   create a 90-second product walkthrough video for my app". For a reference sequence, try "Use /reference-video
   to show this lamp turning on in two shots. Keep the same shade and room, play my recording across the cut
   and show the plan and price first."

That sign-in is the only step for you. When a video skill first runs its Python scripts, your agent
links them to the connection itself (the connector's `link_local_scripts` tool returns a one-time code,
which `scripts/auth.py exchange` swaps for a key stored in your config folder, readable by you only) and
installs FFmpeg for the plugin if it is missing (`scripts/doctor.py --fix`, a pinned, checksum-verified
build). You never create, copy or paste a key. The scripts' key appears under the connection in your
dashboard, with the same privacy mode and caps, and revoking the connection revokes it too. Keep
privacy mode `all`, preselected when you connect (or choose `private_text`): the edit, video and music models the skill
uses are mostly anonymized. In apps without a shell, the connector's image, video and music tools do the
generation. The skill's README lists every requirement.

## What data it sends

- **Connector:** each tool call sends its arguments (for example a prompt you ask your agent to run, or
  the filters of a usage report) to Tokentide's API over HTTPS, authenticated with the connection's key.
  Model requests go on to Venice and, for anonymized models, to the model's provider.
- **Video skills:** the scripts send prompts, reference images, keyframes, voice samples and other conditioning audio to
  Tokentide's API. The scripts keep playback-only recordings local in `reference-video`. Generated files stay
  in your project folder. Linking sends a one-time code and your computer's
  name (shown in the key's name in your dashboard); the key never appears in the chat or in logs.
- Tokentide never stores prompts, inputs or outputs; it keeps account data, request metadata and the
  billing ledger. For Private models, Venice's privacy policy says Venice retains nothing either. Anonymized models' providers may
  retain content under their own policies, without your identity. See
  https://tokentide.app/docs/privacy and https://tokentide.app/legal/privacy

## License

Proprietary: install and use the plugin only with the Tokentide service, under the Tokentide Terms. The bundled
fonts keep their SIL Open Font License 1.1, and the Tokentide name and logo are not licensed. See [LICENSE](LICENSE).

## Support

Email support@tokentide.app or open an issue in https://github.com/mds-main/tokentide-plugins.
Tokentide is an independent service, not affiliated with Venice.ai, Anthropic, OpenAI or xAI.
