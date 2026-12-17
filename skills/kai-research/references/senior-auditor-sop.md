# Senior Auditor's Mindset

Use these reading methods to separate observations from assumptions. Preserve counterevidence even when it changes your initial interpretation.

## 1. The Feynman test

First explain the function in plain language. Identify the inputs, who acts, which state changes and when the change persists. Where the explanation depends on an assumption, record it.

For example, a fee transfer may move part of a payment to a treasury. Which asset and unit does the project specify, and where does the code identify the recipient?

## 2. Socratic questioning

Ask why each relevant step exists and which document, constraint or test supports that expectation. A function name alone cannot establish intent.

For example, a payment handler may have separate branches for different asset types. Where does each branch establish the amount received, and which expectations are documented?

## 3. Inversion

Work backward from the proposed outcome. Check each prerequisite against the cited source. Look for an alternative explanation, an allowed exception or a recovery step that would change the conclusion. Record the strongest contrary evidence and remaining gaps.

## When to reach for which tool

Explain new code first. Question uncertain assumptions as they arise. Before recording a candidate, revisit the outcome in reverse and document any disagreement.
