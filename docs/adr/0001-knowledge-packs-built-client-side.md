# Knowledge Packs are built by each person's own Claude, never by the server

Slide Records and Section Records are written by a Claude Code skill (`/_build-knowledge-pack`) that each person runs on their own computer with their own Claude, and the hosted server only checks, stores and retrieves them; the server never asks a model to read slides or documents, for anyone, including the owner. We chose this because the owner pays for all OpenRouter usage on the hosted server while Invitees build their own Knowledge Bases, and because Claude through a person's own subscription reads slides better and at no cost to the owner. The price is that record quality depends on Claude following the skill's instructions rather than on tested server code, so the server treats every Knowledge Pack as untrusted: it checks each PDF's fingerprint, every page reference and every field, and refuses the whole upload on any mismatch.

## Considered Options

- **Server reads slides with OpenRouter** (built on `worktree-slide-knowledge`, commit `c5eec83`, never merged): tested code and no setup for Invitees, but every Invitee upload spends the owner's money, and the hosted server cannot run Claude Code.
- **A Python command from this repo calling `claude -p`**: the same tested code as the server, but asks friends and family to install Python and clone the repository.

## Consequences

- A landscape PDF uploaded without records is refused rather than read on the server.
- The skill is shipped as a download from the website, so its instructions and the server's pack format must change together; the pack carries a format number and the server refuses formats it does not know.
