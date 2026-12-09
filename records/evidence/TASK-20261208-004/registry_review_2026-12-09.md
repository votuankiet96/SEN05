# Registry review: identity versus deployment state (2026-12-09)

Reviewer: MA-AGE session d8b728d9. Read only: nothing in `registry/` was changed.

Scope:
- `registry/systems.yaml`, `registry/modules.yaml` and `registry/roles.yaml` at HEAD;
- the same files in the installed release 69618a9, which are byte-identical (`git diff 69618a9 HEAD -- registry`
  is empty; `verify --repo` OK).

## 1. How the runtime uses the registry (VERIFIED from installed age.py)

| Registry field | Runtime use | Effect when it is wrong or missing |
|---|---|---|
| `systems.hosts[].hostname` | `host_vm()`: hostname (any case) to host id in REALITY | `VM UNKNOWN` |
| `modules[].workspace` | `workspace_module()`: main checkout folder name to module | `WORKSPACE UNKNOWN`, `module UNKNOWN`; no module record injected |
| `modules[AGE].hosts` | `reality()`: `AGE PRIMARY yes` only on a VM listed there | A host listed there would claim to hold the records |
| whole module records | injected in part 4; digests compared for `AGE UPDATE` | Text only |

Every registry file is inside the release package. Any registry change is therefore a new package: a D3 decision, a
new build, and reinstalling AGE on every host.

## 2. Findings

**F1.** `modules[AGE].hosts: [OG8]` is identity, not deployment. The runtime reads it as "where the AGE repository
and records are" (the primary host). Adding BO20 there to show the deployment would make BO20 sessions report
`AGE PRIMARY yes`. That is wrong, because BO20 creates no records. The value is correct as it is.

**F2.** Deployment state appears in the registry only as stale text written before deployment:
- `systems.yaml` OG8:
  - `function`: "planned AGE host and independent SA session";
  - `environment`: "research / governance (planned)".
- `modules.yaml` AGE: `verification.method` ends "true only once the Owner has deployed the package", and its status
  is `INFERRED`.

Nothing in the registry says where AGE is installed. The DEC records hold that, and the white paper (section 5.2)
holds a snapshot.

**F3.** The OE and DE module records have no `workspace` field. On OE and og18, sessions will see
`WORKSPACE UNKNOWN` and `module UNKNOWN`, and get no module record in context. This does not block anything: the
gate, the role, REALITY's host part and catchup.md do not depend on it. The workspace folder names on OE and og18
are UNKNOWN today. The DE record names `~/Desktop/decision_engine/de`, but the folder that `git rev-parse` reports
as the main checkout has not been checked.

**F4.** The hostnames for the next hosts are present and match the runtime's lookup:
- OE: `WIN-LJ33FHB00VT`;
- og18: `og18`.

These were VERIFIED on 2026-12-07 over SSH. They are to be rechecked by the kit's REALITY line at installation.

**F5.** `roles.yaml` says "Instances below are PLANNED: none is running". This is stale (MA-AGE, MA-WE, MA-BO and
SA sessions have run), but nothing in the runtime reads it.

## 3. Options

**A (recommended, minimal): no registry change now.**
- Keep the registry as identity: hosts, modules, roles.
- Deployment state stays in the decision records: who installed what, where and when.
- Deploy OE and DE with the current v1.4 package and kit. Their sessions report `WORKSPACE UNKNOWN` truthfully, and
  their MA confirms the workspace name during acceptance.
- Collect F2, F3 and F5 into one registry revision for the next governance release, with the confirmed workspace
  names. One rebuild and one reinstall per host, instead of one now and another after OE and DE.

**B: registry-only release before OE and DE.**
- Survey the workspace names on OE and og18 first.
- Correct F2, F3 and F5.
- Build a new package, approve it, then reinstall on OG8 and BO20 before OE and DE.
- Cost: a new package now, reinstalls on two accepted hosts, and decisions on facts not yet verified (F3).

**Not recommended:** adding deployment fields (installed hosts, versions) to the registry. They change with every
installation, so every installation would need a new governance release.
