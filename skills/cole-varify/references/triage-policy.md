# Triage Policy

Cole validates hypotheses. It does not search for more leads.

For every candidate, answer these in order:

1. **Trigger:** Which externally callable function or transaction sequence starts the path?
2. **Actor:** Can an ordinary user trigger it, or does it require owner/admin/governance/keeper permissions?
3. **Guard:** Which modifiers, require checks, allowlists, or state preconditions block or allow the path?
4. **State/value effect:** What state, balance, price, accounting, permission, or message effect changes?
5. **Impact:** Can the effect produce user loss, protocol loss, insolvency, stuck funds, unauthorized control, broken mint/burn accounting, griefing, UX degradation, or gas-only waste?
6. **Design boundary:** Is this behavior documented/intended, a governance choice, a configuration risk, or a code-level bug?

Apply these questions using runtime-native evidence. For Move, check signer/resource/capability ownership, type identity, abort/resource state, and coin/object movement. For Anchor, check account constraints, signer bit, PDA seeds/bump, owner/discriminator, token program/mint/token-account ownership, CPI targets, and lamport/token deltas.

## Five assessments

Record each layer's `status`, `reason` and `refs` in `assessment`. Keep the corresponding explanations in the Judge record.

| Layer | Status | Evidence to review |
| --- | --- | --- |
| `code` | `observed`, `contradicted` | Cite the relevant behavior in the bound source. |
| `semantics` | `violated`, `intended` | Compare the behavior with project commitments. A violation requires a `spec` reference. |
| `reach` | `ordinary`, `trusted_only`, `blocked` | Identify who satisfies the permissions and prerequisites. Explain any decisive restriction. |
| `impact` | `demonstrated`, `disproved`, `gas_only`, `none` | Establish the final outcome and review recovery. A revert or an intermediate discrepancy alone cannot demonstrate harm. |
| `submission` | `eligible`, `ineligible` | Verify scope, duplicates, known issues and configuration independently of severity. |

Condition statuses are strings. Use `true` for a proven condition, `false` only with a nonempty `counterevidence` array of refuting references, and `depend on role` for proven trusted-role dependence. Pair `depend on role` with `trusted_only` reachability. If a material question remains open, write only `missing.json`. An unresolved impact cannot justify `Invalid` or a downgrade to `Info`.

## Completed decisions

Set `classification` and `verdict` to the same exact label.

- `Invalid` requires a decisive contradiction or trusted-role restriction and at least one `false` or `depend on role` condition. For a contradiction, include the same reference in the condition's `counterevidence` and the decisive layer (`contradicted`, `intended`, `blocked` or `disproved`). For example, explicit permission can refute a claim that an action is prohibited.
- `Info` requires `observed` code and `none` impact. It can include `depend on role` and cannot include `false`.
- `Gas` requires `observed` code, `ordinary` reachability, `gas_only` impact and all conditions `true`.
- `High`, `Medium` and `Low` require `observed` code, `violated` semantics, `ordinary` reachability, `demonstrated` final impact and all conditions `true`.

Only for `Invalid` may `semantics`, `reach` or `impact` use `not_applicable`. Cite the earlier decisive reference and explain why the later question no longer matters. Submission remains `ineligible`.

## Submission

Reserve `eligible` for `High`, `Medium` or `Low` with a passed local build. Require `scope_ok`, `duplicate_checked`, `known_checked` and `config_checked` to be true, with `duplicate_found` and `known_found` false. These six fields are booleans. A false `found` flag alone says nothing about whether a check occurred.

`Submit bounty` is optional only for an `eligible` decision with all required evidence. Otherwise use `Do not submit`. A duplicate or an out-of-scope issue can retain its internal severity.
