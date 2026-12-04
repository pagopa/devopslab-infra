# Repository Knowledge

This index maps strategic and tactical knowledge to its maintained owners.
Operational work stays outside `docs/`; it cites knowledge IDs and uses
`align harvest` for approved promotions.

## Knowledge types

| Type | Outcome | Owner or Load when | Evidence |
| --- | --- | --- | --- |
| Purpose | Planned placeholder | [DevOps Lab Infrastructure](areas/devops-lab-infrastructure/README.md); load when clarifying repository scope or boundaries | Root [README](../README.md) identifies the repository as a Terraform infrastructure template |
| Principles | Considered, not evidenced | Load when adding a reusable principle; no owner created | No repository evidence establishes a principle yet |
| Direction | Considered, not evidenced | Load when goals or horizons are proposed; no owner created | No directional record or horizon is established |
| Language | Not applicable | No Topic glossary or root glossary map is required while zero Topics are declared | The layout ADR establishes the initial Area set without Topics |
| Strategic decisions | Existing owner covers | [ADR-0001](adr/0001-knowledge-layout.md); load when changing the knowledge layout | Accepted repository layout decision |
| Rules | Not applicable | No `RULES.md`; no Topic is declared | No evidenced Topic boundary or normative Topic rules |
| Standards | Considered, not evidenced | Load when a recurring repository convention is established; no owner created | Existing automation and workflows are implementation evidence, not an accepted standards document |
| Structure | Existing owner covers | Component READMEs under [src/](../src/) and the root [README](../README.md); load when understanding infrastructure components | Maintained component README and code manifests exist |
| Tactical decisions | Considered, not evidenced | Load when a reversible implementation choice becomes a durable ADR | No implementation decision ADR exists beyond the layout decision |

## Initial Area

- [DevOps Lab Infrastructure](areas/devops-lab-infrastructure/README.md) —
  placeholder owner for repository-wide infrastructure purpose and boundaries.

## Decisions

- [ADR-0001: Establish the repository knowledge layout](adr/0001-knowledge-layout.md)
