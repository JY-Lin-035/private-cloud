# Agent Instructions

## Production Deployment (`deploy-meowcloud`)

Whenever the user asks to deploy, install, stand up, migrate, or configure MeowCloud on a server or new machine:

1. Read and follow [.agents/skills/deploy-meowcloud/SKILL.md](./.agents/skills/deploy-meowcloud/SKILL.md) and its templates in `.agents/skills/deploy-meowcloud/resources/`.
2. Run host pre-flight checks silently first, then interview the user for required domains, admin credentials, SMTP, and optional sponsorship/ad variables before generating `0600` `.env` files.
3. Never echo raw passwords or tokens into chat logs, and never commit `.env` files to Git.
