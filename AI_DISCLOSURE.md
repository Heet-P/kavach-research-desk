# AI disclosure

## AI used to build Kavach
**Claude Code (Anthropic)** was used as a pair-programming assistant during the hackathon (9–10 December 2026), as the PromptWaves rules allow. The participant directed the product, design and technical decisions, reviewed the code, and ran and verified it.

## AI used at runtime
| Component | Model | Role | What constrains it |
|---|---|---|---|
| Bull, Bear and Skeptic analysts (2 rounds) | Google Gemini (`gemini-3.8-flash`, newest Flash discovered at startup) | Argue from the evidence | Every claim is checked in code against its cited passage. Failures are dropped before anyone else sees them. |
| Judge | Gemini (newest Pro if the key allows it, otherwise Flash) | Weighs the verified debate and proposes a bounded adjustment | Adjustment capped at ±0.8 log-odds, forced to 0 with no verified reasons, forecast clipped to 10–90% |
| Explainer | Gemini Flash | Plain English and Hindi summary | Promissory-language filter. A disclaimer is always shown. |
| Firewall second opinion | Gemini Flash | Classifies new feed items | Can only add flags, never clear them |

## Deterministic (no AI)
Market statistics, fundamentals, sentiment score, citation verification, injection and hype detection, source trust tiers, corroboration rules, base-rate forecast, position sizing, risk limits, stress tests, paper orders and the drawdown halt.

## Data and money
No real trades and no brokerage connection: paper trading only. The Gemini API key is read from the environment and never sent to the browser. A daily call cap limits spending.
