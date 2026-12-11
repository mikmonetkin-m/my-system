---
name: consultant-tax-review
description: Prepare a privacy-safe review of Russian tax authority demands involving property sales, tax periods, amounts, and ownership periods. Use when analyzing a demand or drafting a response to a tax authority.
---

# Consultant tax review

Use this workflow for recurring review of Russian tax authority demands concerning an individual or organization.

## Privacy rules

- Keep the original document and the identity-to-placeholder mapping on the user's computer. Do not ask for or transmit the raw document when an anonymized version is sufficient.
- Remove the addressee's full name, INN, passport details, personal address, postal code, phone number, email, and other direct identifiers before any external analysis.
- Keep legally relevant facts: that a property was sold, the tax year, sale proceeds and other relevant amounts, and the ownership period. Keep cadastral value when it matters to the question, but replace the cadastral number and all addresses with placeholders.
- Preserve the wording and structure of the tax authority's request where possible. Mask personal values; do not erase the legal issue or replace the fact of sale with a generic label.
- Review the entire anonymized text manually before sending it outside the computer. Regex redaction is not proof that every identifier was removed.

## Local placeholder workflow

- Replace each private value with a stable token such as `[[PERSON_1]]`, `[[ADDRESS_1]]`, or `[[INN_1]]`. Keep the token-to-value map only in the local browser/app session; never include it in the analysis packet.
- Tell the AI to preserve every token exactly. After review, restore the values on the user's computer only, then let the accountant check and send the final response.
- If the app session ends before restoration, do not try to reconstruct identities from the AI output; reload the original file and regenerate the local map.
## Legal review

- Identify each requested item, the tax period, the stated deadline, and the legal basis cited in the demand.
- Check the law and its version applicable to the relevant period. Prefer primary legal texts and, when the user has access, verify the same provision and version in ConsultantPlus.
- Separate what the authority expressly requested from what the law permits or requires. For each issue, give the conclusion, the supporting provision and its effective date, and any factual uncertainty.
- Ask for only material facts not present in the anonymized text. If a value should stay private, reason conditionally or let the user apply a placeholder locally.
- Draft a response that addresses every numbered request, lists attachments, and uses placeholders for personal details. Do not present a template as a completed legal opinion.
- Return source titles, provision numbers, links when available, and a clear note when ConsultantPlus itself was not directly accessed.

