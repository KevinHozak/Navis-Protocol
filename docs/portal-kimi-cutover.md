# Navis-Protocol Portal cutover

## Current rollout

Desktop 1.11.58 supports independently registered Portal hosts for Neural
Chat, War Room and Reid. Their explicitly approved route is DeepSeek V4.1 Flash
(`deepseek/deepseek-v4.1-flash-20260910`) on `parasail/fp8`. Each workflow
uses a separate app credential, reviewed commitment, feature budget, and
Portal ledger. The selectors are `NAVIS_NEURAL_CHAT_PORTAL_PROFILE`,
`NAVIS_WARROOM_PORTAL_PROFILE`, and `NAVIS_REID_PORTAL_PROFILE`. The desktop
must launch its conversation worker with the Python runtime reviewed by Portal.
The worker runs with bytecode writes disabled.

Each live workflow has an approved $0.075 per-request cap, $0.30 daily cap,
$3 / 100 calls / 1.5 million tokens lifetime cap, and request limits of
12,000 UTF-8 bytes and 2,048 output tokens. Consent and the approved privacy
exceptions are scoped to those three workflows. A deployment still needs a
fresh authenticated receipt and an accepting dedicated host.

Neural Chat, War Room and Reid returned replies in controlled live tests.
Neural Chat and War Room also handle delayed generation records by polling
the original operation's metadata. Automatic inference retries and fallback
are disabled. Other workflows remain blocked for live dispatch pending
compatible, separately approved grants. Grimoire is outside the cutover.

## Historical Kimi/Wafer qualification

The following sections record the earlier inventory and qualification state
before the three dedicated DeepSeek/Parasail registrations. Their statements
about missing grants and offline-only readiness describe that earlier state.

The only eligible generation route is Kimi K3.1 Pro
(`moonshotai/kimi-k3.1-pro-20261023`) on `wafer/us`, through Navis-Portal.
Direct Gemini, OpenRouter and Ollama inference are disabled, including benchmark
execution and the old provider environment switches.

## Inference inventory

| Entry point | Data and controls | Cutover status |
| --- | --- | --- |
| Forge preview, FastAPI and native worker | Private user concept and entity name. Two application opt-ins, two per-request consent flags, approved Portal commitment and durable feature and Portal caps. Manifestation still requires approval. | Portal adapter fixture verified. Live blocked by missing Protocol profile and app grant. |
| Neural Chat, War Room, and Reid, web and native | Private conversation, role or squad context and selected Vault history. Reid's deterministic local commands keep their existing rules. | Scoped Portal client fixture verified. Live blocked by missing per-workflow grants. |
| Actionable Brief and journal polishing, web and native | Private journal excerpts and drafts. Selections, original text, and explicit saves retain their existing handling. | Generation blocked by missing grants. Existing save operations remain available. |
| Weekly Holocron AI debrief, web and native | Private Vault telemetry. Explicit synthesis errors report the blocker before replacing the debrief. | Generation blocked by missing grant. Scheduled/startup summaries and the ordinary weekly report are rule-based. |
| Squad banter, manual and automatic | Private realm and companion context. Manual generation, New Day/rollover, and realm-hop refresh share the banter policy. Journal embeddings stay excluded. | Generation blocked by missing grants. Rollover and realm hops also require separate background approval. Stored banter and authored quotes can still be displayed. |
| Benchmark CLI, including old local-only and paid flags | Synthetic prompts. The benchmark's experiment ceiling is retained and no budget is reserved when execution is denied. | Offline planning available. Execution blocked by missing synthetic benchmark grant and matching reviewed policy. |
| Journal embeddings and card artwork scripts | Embedding and image output require dedicated input/output and metering policies. | Blocked at their existing entry points. |
| Browser speech synthesis | The unused browser speech helper could select a remote voice. | Removed. There is no approved Portal speech-output workflow. Synthesized sound effects use Web Audio oscillators. |

Portal Forge reuses the existing reviewed package loader, host binding, idempotency,
per-call ceiling, token and cumulative caps, and settlement handling. It checks
the Protocol app commitment for the pinned model, endpoint, private-text
classification, and absence of an alternate before invoking the adapter.
No application-level retry follows a refusal, invalid output, or unknown cost.
Other text workflows use the installed Portal SDK with a separate committed
Protocol app per workflow and the existing feature approval, daily budget,
per-call caps, and unresolved-usage holds. The legacy budget file and ledger
path are preserved. Legacy provider credentials and old route approvals convey
no authority to send a request to Portal.

`NAVIS_PORTAL_TEXT_PROFILES` points at a protected directory containing one
schema 2 shared-host profile per workflow. Each profile binds the installed
release and registered host and selects the workflow's private-text app,
fresh commitment and scoped Credential Manager target. For example,
`neural_chat.json` uses app and workflow ID `navis-protocol-neural-chat`.
Background banter uses `banter-background.json` and a separate grant, and also
requires the original background opt-in. These profiles do not start Portal.
The existing per-feature budget must be separately reviewed for the exact Kimi
model and Wafer endpoint before generation is eligible.

## Installed configuration observation

The shared Portal config lists the exact Wafer route under a Grimoire-specific
route ID and contains zero Protocol app grants. The reviewed metadata lists
private text and public text, zero data retention, possible legal retention and
possible memory caching. Portal admission checks both possible-retention flags
against the requesting app. A route entry or a readiness response alone does
not confer that approval. The reviewed data classes exclude the synthetic
benchmark.

The configured loopback listener refused `GET /ready`. No live workflow is
qualified. The installed shared policy was inspected read-only. No inference
request or grant update was made during verification.

The installed Portal includes its app grants in the shared policy fingerprint.
An in-memory comparison confirmed that adding a Protocol grant changes that
fingerprint. The existing Grimoire commitments bind the shared fingerprint,
so live provisioning through that policy would require a coordinated review.

## Next qualification gate

Forge can explicitly select DeepSeek V4.1 Flash on `parasail/fp8` using
`NAVIS_FORGE_PORTAL_PROFILE` and a schema 2 `protocol-forge` profile. It binds
`NavisProtocol-Forge-Portal` to a Forge-only application and route policy,
a Forge-scoped credential target, and separate gateway and feature ledgers.
The dedicated host must already be running. The existing shared Forge path
continues to require Kimi/Wafer. A dedicated profile needs a Portal package
containing the dedicated Forge adapter and separate approval before live use.

The extracted Navis desktop 1.11.62 installer was exercised with a registered
Portal 0.2.28 test host, synthetic credentials, and a fake upstream. The
Forge panel displayed the pinned DeepSeek/Parasail route, required both consent
checkboxes, rendered and discarded the preview, and recorded one fake
dispatch in separate settled gateway and feature ledgers. The test registration
and synthetic credentials were removed afterward.

### Kimi/Wafer qualification

Start with a Forge-only Portal policy in disposable state. Portal 0.2.48
rejects the installed Kimi/Wafer billing profile when assigned to
`navis-protocol-forge` because the profile is scoped to Grimoire. A
separate Protocol profile needs its own narrowly scoped route policy for the
same canonical model and endpoint. Keep both the Grimoire profile and the
shared production policy outside this change.

Before enabling the route, review fresh endpoint metadata and explicitly
resolve the possible legal-retention and memory-cache flags for private Forge
text. Bind the grant to separate Protocol credentials and ledgers, with
approved spend and token ceilings, and deny alternate routes. Qualify the
packaged desktop's shared-host connection in an isolated host context. The
production native client resolves the registered host from the Windows user
profile, so changing only the Forge profile does not isolate that connection.

The disposable worker test used the packaged 1.11.54 Python resources and
a synthetic pricing policy with the genuine model and endpoint identifiers.
It obtained one settled fake preview and verified the consent refusal, wrong
endpoint refusal, and both feature and gateway call caps. Repeat those
checks through the packaged desktop against a disposable host before any
live provisioning. Keep the upstream fake throughout qualification.

### Installed Wafer billing bound

The installed 0.2.48 billing profile reserves its full 770,000-token input
context even for a short prompt. Calling its reservation function offline with
a 512-token output limit produced a hold of 770,512 tokens and $0.337558
before dispatch. Its minimum one-token output hold is 770,001 tokens and
$0.333419. These are admission holds, not expected charges.

The installed Protocol Forge adapter accepts at most 16,384 input tokens in a
profile. It passes that limit plus the output limit as its client ceiling.
The gateway rejects a larger reservation with
`CLIENT_CEILING_EXCEEDED` before dispatch. A separate app grant alone would
therefore leave Forge blocked even after resolving the Grimoire-only route
scope. The next viable route design needs either a reviewed smaller bound
for the exact Kimi/Wafer route or explicit approval of a larger hold and an
updated Protocol adapter. The existing caps remain enforced.

## Neural Chat offline qualification

The FastAPI handler and desktop conversation dispatcher reached the scoped
Neural Chat Portal client in fixtures. They passed synthetic history and
persona context and accepted a settled result from the pinned model. The
fixtures refused a wrong endpoint, missing external-text consent, and an
insufficient request budget before SDK dispatch. Portal denial released the
local reservation, and an unknown charge blocked another dispatch.

Installed Portal 0.2.48 still refuses a dedicated private-text Neural Chat
app on its existing Kimi/Wafer billing profile. The token ceiling is a second
independent blocker. At 512 output tokens, the installed route holds 770,512
tokens and $0.337558 before dispatch. Using the largest existing Protocol
input setting allows a client ceiling of only 48,768 tokens for that request.
The configuration probe constructed the app in memory and opened no sockets.
Qualification establishes fixture behavior. The installed route remains
blocked and the desktop executable was not used for a live request.

### Smaller reservation feasibility

An offline check of the installed Portal 0.2.48 accounting registry covered
a short prompt, Unicode history with persona context, and the maximum
12,000-byte Neural Chat input. With 512 requested output tokens, Portal
reserved 770,512 tokens in every case. The matching Protocol ceilings were
796, 936, and 48,768 tokens. Removing both profile identifiers in memory
returned `TOKEN_BOUND_UNQUALIFIED` for every case.

The reviewed endpoint evidence supplies a context window and output limit,
but supplies no enforced per-request input-token limit. A smaller hold
requires evidence for the exact Wafer tokenizer and final server-side chat
framing, or a provider-enforced input ceiling for the pinned endpoint. The
Protocol byte estimate and post-dispatch token counts cannot establish
either. No smaller reservation was enabled.

### Explicit DeepSeek profile for Neural Chat

The separate [Neural Chat profile example](neural-chat-portal-profile.example.json)
selects DeepSeek V4.1 Flash on `parasail/fp8`. This choice is explicit and
available only to Neural Chat. Each request still requires the scoped
Protocol grant, matching commitment, reviewed per-feature budget, and
private-text consent. The same limits and ledger apply to either model.
The app does not switch its selected route after a refusal or unknown cost.

The example is intentionally unbound. Live setup requires fresh Parasail
evidence, a reviewed Protocol grant and host registration, a credential,
and the existing approved budget file. This checkout has no configured
Neural Chat budget file to populate or migrate. No live profile or spend
policy is activated by the example.

Moonshot's published reference encoder at revision `80aff651e9b2`
was exercised locally without model weights. Across ASCII, CJK, emoji,
combining characters, and strings resembling control markers, its plain
system-plus-user shape added 203 to 522 UTF-8 bytes under the tested
thinking settings. Low thinking added the largest prefix. This measures
reference framing only. A one-token-per-rendered-byte ceiling also requires
proof about the tokenizer and any extra tokens outside the rendered bytes.
The exact Wafer deployment still lacks that binding, and the current
Protocol per-request ceiling must be checked for short prompts as well as
maximum-size requests.
