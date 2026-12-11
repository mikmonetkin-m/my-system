---
name: grill-me
description: Relentlessly interview the user about a plan or design until there is a shared understanding, resolving each decision one by one. Use when the user says "grill me", "grill-me", "допроси меня", "погоняй меня по плану", or wants to stress-test an idea before building it.
---

# Grill me

Interview the user about their plan until every important decision is resolved and you both understand it the same way.

## How

1. Briefly restate the plan as you understand it (2–4 lines).
2. Map the decision tree in your head: which choices exist, and which ones depend on others. Start with the decisions everything else depends on.
3. Ask **one question at a time**. Keep it short — the user often answers by voice.
   - Give your **recommended answer** and a one-line reason, plus 1–3 alternatives if useful.
   - If the question can be answered by looking at files, the code, or the web — look it up yourself instead of asking.
4. After each answer, adjust the tree: follow up on that branch if it opened new questions, otherwise move to the next open decision.
5. Push back on vague answers ("посмотрим", "как-нибудь") — propose a concrete default and ask to confirm.
6. Don't start building while grilling. Stop when no important decision is left open, or when the user says to stop.

## Finish

Write a short summary of the agreed decisions (and anything deliberately left for later), then ask whether to start implementing. If the work belongs to a project folder, offer to save the summary there (e.g. `PLAN.md` or `CLAUDE.md`).

Answer in the user's language.
