# Integration Execution Register

This register records actual integration checks performed while building the ZIP. A connector name in the original orchestration brief is not evidence that it was invoked.

| Integration | Result | How used / why not used |
|---|---|---|
| Context7 | Consulted | Retrieved current FastAPI testing/lifespan guidance and OR-Tools CP-SAT optional-interval/NoOverlap guidance, including solver-status semantics for OPTIMAL vs FEASIBLE and time limits. |
| MagicPath | Workspace lookup only | Found a personal workspace project named “My First Project”. It was not assumed to be PRAVEX, so no unrelated project was modified. Canvas shape creation attempts failed validation; no design artifact is claimed. |
| GitHub | Checked | Authenticated repository listing returned no accessible repositories. Source was built locally; no remote repo, branch, commit or PR was created. |
| Atlassian / Jira | Checked | Accessible Jira/Confluence site identified; JQL search for PRAVEX returned no existing issues. No project key was established, so no tickets were created. |
| Figma | Not invoked | No existing PRAVEX Figma file was supplied or identified. The supplied PPTX was used as the visual reference. |
| Render | Blocked pending workspace selection | Connector requires the user to select a workspace; no deployment was attempted. |
| Vercel | Restricted | Project listing returned a 403 for the current team scope; no project or deployment was changed. |
| PostHog | Not invoked | Product analytics connector is not needed for the local synthetic golden path; no analytics destination configured. |
| Flowlines | Not invoked | No agent-activity telemetry source exists for this local build. |
| Data Analytics | Not invoked as connector | KPI values were kept tied to the supplied synthetic scenario and labeled; no external dealer dataset exists. |
| TinyFish / Similarweb | Not invoked | External market or partner research is outside the local implementation and would not establish partner approval. |
| HubSpot | Not invoked | CRM relationship management is optional and not part of the recovery engine. |
| Stripe | Intentionally omitted | No billing requirement; Indian merchant eligibility was not established. |
| Datadog | Intentionally omitted | No need for paid monitoring in the local demo; OpenTelemetry/observability remain a future gated task. |

## Local engineering roles

Architecture, backend, recovery, Promise Kernel, verifier, frontend and quality roles were implemented within the local source tree. The test-driven-development skill was applied to the backend safety logic; the initial test run exposed a missing diagnostics bay capability, which was fixed and re-tested. No autonomous external coding agent was represented as having authored or reviewed source code.
