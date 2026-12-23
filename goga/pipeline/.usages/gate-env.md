# Gate step env delivery

## Domain

How the `stages.<name>.gates[*].env` workflow instruction reaches a check
step's execution: authoring, the wrapper mechanism, and the layering rules.
Target audience: workflow authors declaring per-step gate environments and
contributors reasoning about the compiled verify emission.

## Authoring

Inside the workflow stages block, a gate check step may carry `env` — a map
of environment variables for that step, literal and/or rendered from profile
data, valid on BOTH step kinds (a shell `script` step and an AI `agent`
step alike):

```yaml
stages:
  implementation:
    gates:
      - name: Unit tests
        script: pytest -q
        env:
          FOO: bar
      - name: Code review
        agent: reviewer
        prompt: Review the diff.
        env:
          REVIEW_STRICTNESS: strict
```

An empty map equals absence. Keys must be legal environment variable names
(POSIX shape: a letter or underscore, then letters, digits, or underscores)
— anything else is a strict pre-run error naming the stage, the step, and
the key, raised before any wrapper is written.

## Delivery mechanism

The engine's verify-step schema carries no `env` field — an emitted key is
rejected at flow load — so a step's env travels through a generated sh
closure wrapper the step's `run` (a script step) or `command` (an agent
step) field points at. The compiler emits the step exactly as it would
without env; after compilation goga patches the claimed steps' lines in the
written flow-file to point at their wrappers — a targeted patch; every other
byte of the flow-file stays untouched, and a run whose gates declare no step
env is not rewritten at all (byte-identical).

Env delivery uses the workflow stage recorded by the compiler, including
for workflow-only gates and loop-expanded copies. In a mixed gate, a
workflow step at index i occupies the compiled index equal to the pipeline
prefix length plus i. Equal labels remain independent. Direct callers that
construct a gate with the default boundary can use the existing exact-id
and loop-suffix lookup.

The wrapper:

1. exports the step's env values (above every global env layer),
2. carries the payload — the authored script lines as-is on a script step
   (the same shell, working directory, and exit status the engine gives the
   authored `run` value), or execs the agent's in-container wrapper
   forwarding `"$@"` on an AI step (the per-stage env closure shape).

### The claude credential re-injection

The engine withholds the author's Claude credentials — exactly
`ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` — from any AI verifier whose
command is not the bare alias `claude` (the AI-verify trust note: a bare
`claude` verifier keeps its Claude credentials; every other command carries
its own). A closure is never a bare command, so a `claude` AI step's closure
re-injects the pair itself: the values present in the goga process
environment at wrapper-generation time (the container entrypoint inherits
the launch environment the engine re-distributes) are exported BENEATH the
authored env, keeping the env-carrying reviewer authenticated exactly like
the bare-alias form. An env-free `claude` step needs none of this — the
compiler emits it as the bare `command: claude` and the engine passes the
credentials natively.

Layering and hygiene:

- a key the authored env also sets is not re-injected — the authored value
  is the winner, one export line per key;
- a key absent from the process environment contributes no export line (an
  environment that authenticates stage agents elsewhere needs no
  re-injection);
- only the two withheld keys are captured — a non-claude agent's closure
  stays credential-free because its own auth environment flows through the
  engine untouched;
- the pair lives only in the owner-only closure file (0o700, per-launch,
  container-local) and never in logs or error messages — the same
  discipline as every authored env value.

Wrappers are generated per run in a container-local temp directory
(`/tmp/goga-gate-env`, owner-only) and never touch the project directory.
The file name separates the encoded stage id, authored workflow step index,
and safe step name with `+`. The stage id and index identify the check even
when labels repeat. Names over 255 bytes use a digest of the composed name.
Loop-expanded copies each receive their own wrapper.

## What stays identical

Steps without `env` compile and serialize without wrappers — the flow output
of a gate-env-free workflow stays byte-identical to the compiler's direct
composition. The step's `name`/`timeout`/`prompt` values and the gate
settings ride the emission unchanged; only the claimed step's `run`/`command`
line differs. The stage-level `env` instruction (see `per-stage-env`) is a
separate surface with its own wrappers — the two layer independently.
