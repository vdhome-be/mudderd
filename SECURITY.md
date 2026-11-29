# Security

## Reporting a weakness
Report privately, never in a public issue, pull request or discussion, through a private security advisory:
https://github.com/vdhome-be/mudderd/security/advisories/new

Include what you found, how to reproduce it, and the impact as you see it. We agree a disclosure timeline with you
before anything is made public, and credit you if you want it.

### Response targets
- We acknowledge a report within 5 working days.
- For a confirmed weakness we give you a fix or a plan with dates within 30 days.

These are targets for a small project, not guarantees; if we need longer we say so and why.

## Supported versions
| Version | Supported |
|---|---|
| 0.1.x | yes, the latest patch release gets fixes (once 0.1.0 is published) |
| older | no |

## Scope
In scope: this repository's own code and how Mudder composes its components. A weakness in an upstream component
goes to that project; tell us too if the composition makes it worse.

Out of scope here: the full threat model, the residual-risk register and any live deployment. They are kept with the
maintainer; ask privately if a report needs them.

## Status
Early: for local test worlds and supervised play, not yet for production use.
