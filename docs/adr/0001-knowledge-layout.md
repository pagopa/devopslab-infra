# ADR-0001: Establish the repository knowledge layout

* Status: accepted
* Level: strategic
* Area: devops-lab-infrastructure
* Date: 2026-12-03
* Deciders: setup requester, approved by the explicit setup plan
* Related: [Repository Knowledge index](../README.md)

## Context and Problem Statement

The repository has Terraform infrastructure code and component documentation,
but it does not declare a knowledge layout and has no `docs/` knowledge index,
Area owner, or ADR archive.

The setup must separate durable repository knowledge from operational work
without inventing semantic boundaries, Topics, or accepted claims that are not
supported by evidence.

## Decision Drivers

* The repository README identifies a Terraform infrastructure template.
* Existing component README files and manifests provide durable component
  ownership evidence.
* A code repository should keep operational code in its existing paths rather
  than introducing a `work/` mirror.
* No evidence establishes a distinct Topic boundary or resolved Topic language.

## Considered Options

* Establish one initial Area and declare zero Topics.
* Leave Areas and Topics undeclared.
* Infer multiple Topics from technical folders and Terraform components.

## Decision Outcome

Chosen option: "Establish one initial Area and declare zero Topics", because
the maintained repository purpose supports one initial infrastructure Area,
while the available evidence does not justify inferred Topic boundaries.

The Area is `devops-lab-infrastructure`. It owns the repository knowledge
placeholder and existing code paths under `src/`, `.identity/`, `scripts/`,
`.utils/`, `.github/`, and `.devops/`. No Topic glossary or glossary map is
created until a Topic is approved with evidence.

### Positive Consequences

* Durable knowledge has a canonical index and a bounded Area owner.
* Operational code remains in its existing paths.
* Setup scaffolds can remain clearly separated from accepted knowledge.

### Negative Consequences

* The Area Purpose is placeholder content until human-authorized evidence
  resolves it.
* Topic-level glossaries and Rules are deferred.
* Component structure is distributed across existing component READMEs rather
  than centralized in a new architecture document.

## Pros and Cons of the Options

### Establish one initial Area and declare zero Topics

This is the smallest layout supported by the maintained repository purpose
and existing code ownership.

* Good, because it creates a real owner for repository knowledge.
* Good, because it avoids fabricating Topic boundaries.
* Bad, because Purpose and scope remain unresolved placeholders.

### Leave Areas and Topics undeclared

This preserves the existing layout but does not provide a canonical knowledge
owner or index.

* Good, because it makes no Area or Topic assumptions.
* Bad, because it leaves the setup incomplete and knowledge ownership unclear.

### Infer multiple Topics from technical folders

This uses technical folders as semantic boundaries.

* Good, because it could provide finer-grained organization.
* Bad, because directory structure alone does not prove distinct language,
  lifecycle, or normative Rules boundaries.
