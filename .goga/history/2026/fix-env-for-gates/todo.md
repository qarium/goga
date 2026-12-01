## What does not work

In a workflow, a stage can declare a check performed by an LLM controller
that reads the stage result and answers with a verdict:

```yaml
stages:
  verdict:
    gates:
      - name: LLM gate
        agent: claude
        prompt: |
          Check the stage result and answer with a single JSON object.
```

Per the goga documentation this is supported. In practice the check does
not work: the controller starts without an LLM key and immediately answers

```
Not logged in · Please run /login
```

afm retries the launch three times (about a second apart) and marks the
stage failed, although the stage's own work is done. The stages after it
never run.

## Why

1. goga launches the controller not with the `claude` command but with its
   own script `/home/goga/bin/claude-as-claude.sh`. When the step carries
   `env`, a second wrapper `/tmp/goga-gate-env/…` is added on top, which
   `exec`s the same script.
2. afm deliberately does not pass the author's key to LLM checks: the
   verifier must have credentials of its own. There is exactly one
   exception — the command being exactly `claude`: then the verifier is
   considered the same agent and receives the author's key. This is
   described in the afm documentation (AI-verify page, Trust note
   section):

   > A bare `claude` verifier keeps its Claude credentials (it needs them
   > to authenticate); a recipe verifier carries its own auth and does not
   > inherit the author's Claude credentials.

3. The goga wrapper does not fall under this exception, so the controller
   has no key.
4. Giving the controller its own key through goga is also impossible. The
   gate step `env` values are authored in the workflow file, and the
   templater sees only profile data — the key from `~/.goga/config.yml`
   cannot be pulled in there. The key must not be committed to the
   repository. The personal profile (`~/.goga/profiles/`) is not merged
   with the project one, so one would have to keep a full copy of the
   profile with the key.

That is, an LLM check in a gate works neither with `env` nor without it,
under any project settings. The goga documentation ("Gate step env"
section) says nothing about this. afm behaves per its own documentation
here; goga is what needs fixing.

Where in the goga code: the gate step wrapper is assembled in
`goga/pipeline/gate_env_wrappers.py` (`_render_step_closure`).

## How to reproduce

Environment: goga 2.1.1, afm v2.2.8, Claude Code 2.1.286, goga container.

Minimal workflow:

```yaml
stages:
  probe:
    prompt: "Answer with one word: done."
    gates:
      - name: AI review
        agent: claude
        prompt: |
          Return strictly JSON: {"status": "APPROVED"}
```

Expected: the stage runs, the controller answers with JSON, the stage
completes. Actual: `Not logged in · Please run /login`, the stage fails.

Through goga end-to-end we ran our working variant (with `env`). The
variant without `env` was checked at the afm level — with the command
goga compiles it into; it behaves the same way.

## What was checked

Experiments on bare afm, without goga configuration: the same `afm run`
process with the key in the environment, different environment only for
the verifier.

| Launched by | Key arrived | Result |
|---|---|---|
| stage agent | yes | works |
| script check (`run:`) | yes | works |
| LLM check: wrapper with `env` (as goga does) | no | Not logged in |
| LLM check: `/home/goga/bin/claude-as-claude.sh` | no | Not logged in |
| LLM check: `claude-as-claude.sh` (alias) | no | Not logged in |
| LLM check: `claude` | yes | works |

For the two middle rows the conclusion is drawn from the identical
symptom; the environment composition was captured directly for the
`env`-wrapper row.

- Exactly `ANTHROPIC_API_KEY` and `ANTHROPIC_BASE_URL` do not arrive; the
  other variables (GitLab and WB tokens, the model) are passed to the LLM
  check.
- It does not depend on the Docker mode: without `AFM_IN_DOCKER` the
  result is the same.
- The controller's answer format is not the problem. With
  `command: claude` afm correctly parses both approval and rejection, and
  launches the correction.
- The same wrapper, launched manually with the key in the environment,
  works.

From a real run (2026-11-22, stage verdict):

```
=== /tmp/goga-gate-env/verdict-1-LLM-… agent | stage: Verdict | started: 14:58:51 ===
14:58:51  text    Not logged in · Please run /login
=== FAILED | 14:58:52 | duration: 1s | exit status 1 ===
```

Repeated at 14:59:00 and 14:59:09.

The wrapper goga generated:

```sh
#!/bin/sh
export ANTHROPIC_MODEL=sonnet
export ANTHROPIC_DEFAULT_SONNET_MODEL=glm-5.3-flash
export ANTHROPIC_BASE_URL=https://api.z.ai/api/anthropic
exec /home/goga/bin/claude-as-claude.sh "$@"
```
