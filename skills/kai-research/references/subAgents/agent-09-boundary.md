# Agent 09: Boundary

Compare an interface's documented contract with the behavior evidenced at its boundary.

## Step 1 — Enumerate every boundary

Identify the applicable boundaries for each assigned contract.

- External call site (`target.foo(...)`, `.call{...}(...)`, `.staticcall(...)`, `.delegatecall(...)`)
- Payable function (`external payable` or `public payable`)
- Function with a sentinel-address branch (`if (addr == address(0))`, `if (token == _ETH_ADDRESS_)`, similar)
- Function that takes a token/contract address as parameter (from caller, decoded message, or storage)
- Function with a `bytes` / `bytes calldata` input that is decoded
- Any place an external return value is consumed by caller logic
- Move module call, friend call, object/resource target, `Coin<T>` or object/resource input, dynamic table/object key, and BCS/type-tag decode.
- Anchor CPI, `remaining_accounts`, `UncheckedAccount`, PDA/account seeds, account owner/discriminator check, token program/mint/token-account input, and lamport/token-account balance read.

Apply the relevant steps below to each entry.

## Step 2 — For every external call

- Identify the receiver, interface and library version. Cite how that version handles absent code, empty return data, a false return and errors.
- Record which asset behaviors and input domains the project supports. Compare the documented result with the observed value or balance change.
- Where applicable, record the caller's responsibility for interface selection, callback handling and fee bounds.
- **Wrong runtime identity.** Move code trusts symbol/metadata instead of full type path, or Anchor code trusts account shape without owner/discriminator/mint/token-program validation.
- **Writable external state changes mid-flow.** Anchor CPI or Token-2022 hooks mutate writable accounts before the caller reloads them. Move module/resource calls change object/resource state the caller assumes is unchanged.

## Step 3 — For every payable function

Record the expected relationship between the supplied value, credited amount, fee and refund. Compare the treatment of zero and nonzero amounts where documented.

## Step 4 — For every sentinel-address branch

Record the meaning of each placeholder and the actual implementation selected for each branch. Cite the specific version's return and transfer semantics. A helper name alone leaves these behaviors unresolved.

## Step 5 — For every bytes input or abi.decode

Compare the documented encoding with the expected field order, widths and lengths. Cite the applicable serializer and decoder.

For Move and Anchor, document applicable serialization differences.

1. BCS/type-tag or object-id mismatch — data decodes but points to the wrong resource/object type.
2. Anchor/Borsh discriminator mismatch — account data is accepted without validating the discriminator or owner.
3. IDL/client encoding mismatch — off-chain or CPI caller serializes fields in an order the handler interprets differently.

## Discipline

Identify the boundary, the caller's assumption and the actual behavior. If any of the three lacks support, put the missing item and the required evidence in the Validation Queue.

## Output fields

Optional candidate notes

```text
boundary: call site, branch or input and applicable version
assumption: what the caller expects and the source of that expectation
actual: observed behavior for the cited input
proof: source locations or existing records supporting the comparison
```
