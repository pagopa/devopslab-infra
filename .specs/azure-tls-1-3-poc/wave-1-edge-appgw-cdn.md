Status: ready-for-agent

Area: Azure TLS 1.3 PoC
Topic: Foundation and Wave 1 edge services
Feature: Static Website, Application Gateway, and Front Door
Outcome: Provide an independently toggleable edge baseline for coexistence and TLS 1.3-only testing.

# Wave 1 — Foundation, Edge, and App Gateway

## Scope

This spec covers the independently toggleable Wave 1 edge products and their shared foundation. It excludes zone ownership, certificate issuance, and all optional Wave 2–4 product resources.

## Files

- `00_data.tf`: read the existing Azure DNS zone `devopslab.pagopa.it` in `dvopla-d-itn-vnet-rg` and the existing Key Vault by data source. Do not create the zone or manage its parent delegation.
- `01_network.tf`: create the PoC's `italynorth` network and Application Gateway prerequisites using the `dvopla-d-itn-rsa-*` naming tuple.
- `02_storage_static.tf`: create a minimal StorageV2 `Standard_LRS` Static Website with `index.html`, used as Front Door origin and App Gateway's default/static backend.
- `03_app_gateway.tf`: create the `Standard_v2` gateway, public IP, Key Vault identity/policy, listeners, SSL profiles, routing, and gated records.
- `04_front_door.tf`: create Front Door Standard profile, endpoint, origin group/origin, route, custom domain, Key Vault secret, and gated DNS validation records.

Foundation runs automatically when either product flag is true: `enable_app_gateway || enable_front_door`. Wave 1's exact flags are `enable_app_gateway = true` and `enable_front_door = true` in `terraform.tfvars`. They remain independent: either can be disabled while the other and its needed foundation continue to work.

## Foundation and network contract

- Every regional resource is in `italynorth`; Azure DNS and Front Door are global services.
- Read the existing zone with `data "azurerm_dns_zone"`; create records only below `rsa.devopslab.pagopa.it`. Resource-group/zone inputs are explicit. Never create, import, replace, or edit the existing zone.
- The supporting Static Website is provisioned when either edge product needs it. Its `primary_web_host` is the Front Door origin hostname; the App Gateway static backend uses the website endpoint and returns the index page.
- Keep the VNet isolated to the PoC and dedicate its App Gateway subnet. Public backend endpoints remain available where required for native-versus-proxied TLS comparisons.
- Every Key Vault certificate read and access policy is conditional on its consuming product flag. The existing vault remains an external dependency, not an owned resource.

## Application Gateway listener and routing contract

Create two HTTPS listeners with distinct SSL profiles on one `Standard_v2` gateway:

| Listener FQDN | SSL profile | Protocol policy | Expected client-facing posture |
| --- | --- | --- | --- |
| `coexist.rsa.devopslab.pagopa.it` | `AppGwSslPolicy20220101S` | TLS 1.3 plus hardened TLS 1.2 | TLS 1.3 and TLS 1.2 ECDHE-GCM; reject TLS 1.2 Static RSA/CBC and TLS 1.1. |
| `tls13.rsa.devopslab.pagopa.it` | `CustomV2` | `min_protocol_version = "TLSv1_3"`; omit `cipher_suites` | TLS 1.3 only; reject TLS 1.2 and TLS 1.1. TLS 1.3 cipher suites are implicit. |

Do not mix legacy pre-2022 SSL policies with `AppGwSslPolicy20220101S`/`CustomV2` on this gateway. Use a Key Vault-backed listener certificate through the gateway's user-assigned identity and a versionless secret URI.

Use a dynamic path map with the Static Website as default. Add `/static*` unconditionally while App Gateway is enabled; add `/api*` only for APIM, `/app*` only for App Service, and `/aca*` only for Container Apps. Apply the backend HTTP-setting `path = "/"` override to root-backed static/image targets so a matched prefix does not cause backend 404/502 responses; use explicit health probes (`/` for Static Website, `/health` for App Service and Container Apps, and `/api/health` for APIM). Preserve `/api/health` and `/api/app` when forwarding APIM traffic; do not blanket-rewrite API paths to `/`. `enable_app_gateway = false` removes the gateway, public IP, gateway identity/policy, both listeners and their certificate reads, all gateway A records, path rules, probes, and associated outputs.

## Front Door contract

- Use `Standard_AzureFrontDoor`, `CustomerCertificate` backed by the existing Key Vault, and the `cdn.rsa.devopslab.pagopa.it` custom domain.
- Pin `tls.minimum_version = "TLS12"`; the `azurerm` 4.81.0 schema rejects `"TLS13"`. Add `tls.cipher_suite { type = "TLS12_2023" }`, which is supported in that provider version and supplies the hardened TLS policy.
- Point the Front Door origin at the foundation Storage Static Website `primary_web_host` over HTTPS. Do not make Front Door depend on an App Gateway origin.
- `enable_front_door = false` removes every Front Door resource, the `cdn` CNAME and `_dnsauth.cdn` TXT records, its Key Vault access policy, its certificate data source, and its outputs. It must not remove Storage Static Website if App Gateway remains enabled.

## DNS records owned by this stack

| Record | Type | Target/value | Gate |
| --- | --- | --- | --- |
| `coexist.rsa.devopslab.pagopa.it` | A | App Gateway public IPv4 | `enable_app_gateway` |
| `tls13.rsa.devopslab.pagopa.it` | A | App Gateway public IPv4 | `enable_app_gateway` |
| `cdn.rsa.devopslab.pagopa.it` | CNAME | Front Door endpoint hostname | `enable_front_door` |
| `_dnsauth.cdn.rsa.devopslab.pagopa.it` | TXT | Front Door custom-domain validation token | `enable_front_door` |

Create records only within the pre-existing parent zone. Never alter records outside the `rsa` subtree or change its NS delegation.

## Acceptance checks

- [ ] Either edge product can be switched off independently with no dangling resource, DNS, certificate, or policy references.
- [ ] Foundation exists if and only if at least one of the two edge flags is enabled.
- [ ] App Gateway exposes both hostnames with separate policies; only enabled backend products add their path rules.
- [ ] Front Door uses the Key Vault certificate, `TLS12` minimum, `TLS12_2023`, and the Static Website origin.
- [ ] TLS handshake and routed HTTP outcomes are recorded separately using [the T1–T6 protocol](certificates-and-testing.md).

## Evidence

Provider-schema findings are bounded to `hashicorp/azurerm` 4.81.0 and summarized in [the master spec](spec.md). Live DNS, certificate, listener, routing, and TLS results remain pending; record them using [the T1–T6 contract](certificates-and-testing.md).
