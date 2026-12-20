---
name: memory-cleanup
description: Review this project's auto memories and move what's worth keeping into AGENTS.md, aiming for zero memories
disable-model-invocation: true
---

Clean up this project's auto memories. Goal: end with zero.

1. Read every file in the memory folder and MEMORY.md. Check each claim against the repo and other current state (config, git history, whether the work is finished).
2. Put each memory in one of three groups:
   - Delete: the work is finished, it was a one-off incident, it's common sense, or the repo already says it (code, comments, config).
   - Standing rule: replace it with one short line in this repo's AGENTS.md. Keep only the rule itself: no dates, incident story or reasoning.
   - Knowledge about another repo or system: move it to that repo's AGENTS.md, keeping only what that repo doesn't already say. Drop "state as of" snapshots.
3. Before changing anything, show me a table: memory | verdict | reason, plus the exact AGENTS.md lines you'd add. Wait for my OK. Deleted memories can't be restored.
4. When I approve: edit the AGENTS.md files, then delete the memory files and MEMORY.md.
5. Don't commit until I ask. When I do, commit only AGENTS.md, following the repo's commit message style. If the repo is public, check that the new lines reveal nothing sensitive.
