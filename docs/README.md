# Missing Piece · Documentation

> **No service bay should sit idle waiting for a part.**
> An AI agent that spots a stalled repair, finds the right part across stores and suppliers, and re-plans the bays, with one tap from the service manager.

TEK-QUBIT: Women of Impact 2026 · Theme 1: AI & Automation · Team ImaginAI (Shravanthi S, Saravana Priyaa C R)

## Documents

| # | Document | Audience | Summary |
|---|----------|----------|---------|
| 1 | [Problem and solution](01-problem-and-solution.md) | Everyone | Why a missing part freezes a bay for the morning, and the Spot → Source → Re-plan answer |
| 2 | [Architecture](02-architecture.md) | Engineering | Layers, components, end-to-end sequence, event queue and fail-safe design |
| 3 | [Data model](03-data-model.md) | Engineering | Tables, columns, relationships and seed data |
| 4 | [API contracts](04-api-contracts.md) | Engineering | Endpoints and the Stall and Option hand-over objects |
| 5 | [Technical design specification](05-technical-design.md) | Engineering | Detailed design of Spot, Source, Re-plan and Trust, with acceptance criteria and risks |
| 6 | [UI guide](06-ui-guide.md) | Design, engineering | Screens, design system and interface rules |
| 7 | [Setup and runbook](07-setup-and-runbook.md) | Engineering | Local setup, configuration and troubleshooting |
| 8 | [Testing and validation](08-testing-and-validation.md) | Engineering, QA | Automated tests, edge-case matrix and the 50-scenario evaluation |
| 9 | [Demo script](09-demo-script.md) | Presenters | The 2-minute walkthrough with recovery steps |
| 10 | [Decision log](10-decisions.md) | Engineering | Architecture decision records |
| 11 | [Deployment plan](11-deployment.md) | Presenters, engineering | Vercel (web app) + Azure App Service B1 (API, student credit), why not Render, its costs, and keeping a shared demo safe for several judges |

## Component status

| Component | Scope | Status |
|-----------|-------|--------|
| Platform | Repository, schema, seed data, application shell, API contracts, CI | Complete |
| Spot | Note interpretation, VIN fitment, stock check, night-before and booked-job checks, Stuck screen | Complete |
| Source | Options, total-cost scoring, day-first choice of the winning source, why not, lending risk, stock locks | Complete |
| Re-plan | CP-SAT scheduling, independent plan checker, event handling, Moving screen and service floor | Complete |
| Trust | Approval gate, audit log, event queue, AI guard, scenario and scale evidence | Complete |
| Hosting | Vercel + Azure App Service deployment, shared-demo guards, code-split web app | Live |

## Guiding principle

**Maths decides. AI explains. Humans approve. The system executes.**
Every number (cost, ranking, schedule) comes from deterministic code. The language model reads unstructured notes and writes plain-language explanations; it never changes a number. Nothing is ordered, moved or sent until the manager approves.
