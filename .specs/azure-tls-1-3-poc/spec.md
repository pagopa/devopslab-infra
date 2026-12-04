Status: ready-for-agent

Area: Azure TLS 1.3 PoC
Topic: Azure edge, application, and PaaS TLS posture
Feature: `rsa` domain PoC
Outcome: Deliver a reproducible, opt-in Azure TLS 1.3 and Static RSA retirement evaluation using only `hashicorp/azurerm` 4.81.x resources.

# Master PoC Specification

## Problem and outcome

Demonstrate on Azure where TLS 1.3 and hardened TLS 1.2 can coexist, where TLS 1.3-only can be enforced, and which platform or Terraform-provider limits prevent tighter controls. Distinguish TLS protocol versions, TLS 1.2 cipher suites, and the server certificate's public-key algorithm: an RSA certificate is not Static RSA key exchange.

The PoC evaluates eight toggleable products across four waves and reuses the existing Key Vault as the ninth direct TLS target. A separate Static Website storage account is a supporting foundation resource, not an additional toggleable product. Wave 1 is the default-on baseline; Waves 2–4 are default-off. This specification authorizes implementation, not a live `apply` or production change.

## Region, naming, DNS, and certificates

- Deploy regional resources in Azure `italynorth` (`itn`). Use `prefix = "dvopla"`, `env = "dev"`, `env_short = "d"`, `domain = "rsa"`, and `location_short = "itn"`; regional resource names follow `dvopla-d-itn-rsa-*`.
- Azure Front Door, Azure DNS, and Microsoft Entra ID are global Azure services. `itn` in a Front Door resource name is the naming token, not a claim that Front Door is region-scoped.
- Read, never create or replace, the existing Azure DNS zone `devopslab.pagopa.it` in `dvopla-d-itn-vnet-rg` with `data "azurerm_dns_zone"`. The stack owns only records within `*.rsa.devopslab.pagopa.it`; it must not change the zone or parent-zone delegation.
- Store every custom-domain TLS certificate in the existing Access Policy–model Key Vault `/subscriptions/ac17914c-79bf-48fa-831e-1359ef74c1d5/resourceGroups/dvopla-d-itn-sec-rg/providers/Microsoft.KeyVault/vaults/dvopla-d-itn-core-kv`. `src/core` is currently deactivated. Read certificates with product-gated `data "azurerm_key_vault_certificate"` sources. Provide one certificate-name variable per hostname in `terraform.tfvars`; the same wildcard certificate name may be reused across those variables. Certificate issuance/import is a prerequisite, not a resource this stack performs.

## Provider and implementation constraints

- Use only `hashicorp/azurerm` with constraint `~> 4.81.0`; use explicit provider resources/data sources, no Terraform modules, no third-party providers, no `azapi`, and no `azuread`.
- Pass the Microsoft first-party service-principal object IDs through `terraform.tfvars`: Front Door `f3b3f72f-4770-47a5-8c1e-aa298003be12`; App Service `bb319217-f6ab-45d9-833d-555ef1173316`.
- Use `ghcr.io/pagopa/devops-app-status:v2.1.0` for both Linux App Service and Container Apps. The image was verified as anonymously pullable from GHCR; it is an Alpine Go server on port `8080`, with `/`, `/health`, `/status`, and other health/status endpoints.
- Terraform state initialization requires the `rsa-migration` container in storage account `dvopladstinfraterraform` / resource group `io-infra-rg`. Verify or bootstrap this prerequisite before `terraform init`.

## Architecture and waves

| Wave | Flag(s) | Product and implementation file | Contract |
| --- | --- | --- | --- |
| Foundation | Automatically enabled when `enable_app_gateway || enable_front_door` | `00_data.tf`, `01_network.tf`, `02_storage_static.tf` | Read existing DNS zone and Key Vault; create the isolated network and Static Website (`index.html`). Static Website is the default App Gateway backend and Front Door origin; its endpoint comes from `primary_web_host`. |
| 1 — mandatory baseline | `enable_app_gateway = true`; `enable_front_door = true` | `03_app_gateway.tf`, `04_front_door.tf` | Application Gateway `Standard_v2` with `coexist.rsa.devopslab.pagopa.it` (`AppGwSslPolicy20220101S`) and `tls13.rsa.devopslab.pagopa.it` (`CustomV2`, `TLSv1_3`, omit `cipher_suites`). Front Door `Standard_AzureFrontDoor`, Key Vault `CustomerCertificate`, `tls.minimum_version = "TLS12"`, and `tls.cipher_suite { type = "TLS12_2023" }`. Front Door origin is Static Website `primary_web_host`. |
| 2 — optional | `enable_apim = false` | `05_apim.tf` | API Management `Developer_1` STv2, pre-created UAMI and Key Vault Access Policy, custom host `apim.rsa.devopslab.pagopa.it`, hardened `security` block, `/api/health` mock, and `/api/app` passthrough only when App Service is enabled. |
| 3 — optional | `enable_app_service = false`; `enable_container_apps = false` | `06_app_service.tf`, `07_container_apps.tf` | Linux App Service `B1`, TLS 1.3 minimum and configured minimum cipher; Consumption Container Apps Environment and Container App with platform-managed TLS. Both run the verified mock image. |
| 4 — optional | `enable_storage_public = false`; `enable_eventhub = false`; `enable_servicebus = false` | `08_storage_public.tf`, `09_eventhub.tf`, `10_servicebus.tf` | Public StorageV2 `Standard_LRS`, Event Hubs `Standard`, and Service Bus `Basic`; test their direct public endpoints. Reuse the existing Key Vault directly as the ninth TLS target (Lane 3), without managing its vault configuration. |

The eight independent product flags are exactly `enable_app_gateway`, `enable_front_door`, `enable_apim`, `enable_app_service`, `enable_container_apps`, `enable_storage_public`, `enable_eventhub`, and `enable_servicebus`. Wave 1 flags are explicitly `true` in `terraform.tfvars`; all six later-wave flags are explicitly `false`. There are no wave-level umbrella flags. Turning a product off must remove its resources, DNS records, Key Vault access policy, and certificate data lookup without leaving dangling references. The Static Website foundation exists if either Wave 1 product is on; it is absent if both are off. See [Wave 1 edge and App Gateway](wave-1-edge-appgw-cdn.md) and [optional products and wiring](wave-2-3-4-optional-products.md).

## TLS policy and verified provider facts

The target hardened coexistence posture is TLS 1.3 plus TLS 1.2 ECDHE-GCM, with Static RSA and CBC rejected. Application Gateway's strict listener is TLS 1.3-only; the coexistence listener and Front Door use hardened mixed-version policies. App Service is configured TLS 1.3-only. APIM disables weak suites but does not offer a TLS 1.3-only switch. Container Apps has platform-managed ingress TLS and no configurable minimum protocol or cipher list.

The following are **verified `azurerm` 4.81.0 schema/provider findings**, not live handshake results:

1. Front Door supports `TLS12_2023`, but its provider schema rejects `tls.minimum_version = "TLS13"`; configure `"TLS12"` and retain `TLS12_2023`.
2. Event Hubs accepts `minimum_tls_version = "1.2"`; the provider rejects `"1.3"`.
3. Service Bus accepts `minimum_tls_version = "1.2"`; the provider rejects `"1.3"`.
4. Application Gateway `CustomV2` accepts `TLSv1_3`; omit `cipher_suites` because TLS 1.3 suites are implicit. Use separate per-listener SSL profiles.
5. Storage Account's supported `min_tls_version` tops out at `"TLS1_2"`; `"TLS1_3"` is rejected by the provider/Azure. Azure can negotiate TLS 1.3 without a TLS 1.3 minimum or cipher control.

### Hypotheses to validate

- The two hardened Application Gateway/Front Door coexistence profiles and APIM's security settings reject TLS 1.2 Static RSA and CBC while accepting TLS 1.2 ECDHE-GCM and TLS 1.3.
- Container Apps and native Storage, Key Vault, Event Hubs, and Service Bus endpoints negotiate TLS 1.3, reject TLS 1.1, and reject Static RSA/CBC; these platform-managed outcomes are not inferred from provider schema.
- Each enabled direct and routed application path returns the expected healthy HTTP response after valid DNS, certificate, and backend configuration.

### Empirical checks not yet run

No live apply or endpoint test is claimed. Terraform formatting/validation/plan, DNS propagation and certificate binding, the full endpoint/port/profile T1–T6 matrix, App Gateway route health, HTTP responses, and Key Vault AuditEvent correlation remain to be executed after prerequisites are met. Capture measured outcomes separately from the hypotheses above using [Certificates and testing](certificates-and-testing.md).

## Changes from the previous `needs-info` specification

- Replaced the proposed new delegated zone `azure-sandbox.cloudstrategy.pagopa.it` and its NS bootstrap with read-only reuse of `devopslab.pagopa.it`; the PoC owns only its `rsa` records.
- Replaced the previous certificate alternatives (managed certificates, Let's Encrypt, self-signed, or BYO choices) with certificates pre-stored in the existing shared Key Vault and product-gated data sources.
- Closed the provider choice to `hashicorp/azurerm ~> 4.81.0` only, with no modules, third-party providers, `azapi`, or `azuread`; pass the two required Microsoft SP object IDs as variables.
- Fixed the region/naming inputs to `italynorth` and `dvopla-d-itn-rsa-*`.
- Replaced coarse wave toggles with eight independent product booleans. Wave 1 App Gateway and Front Door default on; APIM, App Service, Container Apps, public Storage, Event Hubs, and Service Bus default off.
- Added Container Apps and the verified mock image to both compute products; fixed Event Hubs at Standard and Service Bus at Basic.
- Corrected the Front Door, Event Hubs, and Service Bus TLS 1.3 provider findings; retained Storage's TLS 1.2 minimum ceiling as a platform/provider capability limit.
- Replaced previous open design questions with an implementation-ready contract and explicit bootstrap/test prerequisites.

## Acceptance checks

- [ ] `terraform.tfvars` has all eight flags and the required Key Vault, DNS-zone, and Microsoft SP inputs; the exact values and scope are documented in the companion specs.
- [ ] Disabling any individual flag leaves no product resources, DNS records, certificate reads, or Key Vault permissions for that product. Foundation storage follows the OR of the two Wave 1 flags.
- [ ] Static validation with the pinned provider passes `terraform fmt -check`, `terraform validate`, and `terraform plan` after state-container and certificate prerequisites are met.
- [ ] Run and record the direct and routed TLS/HTTP verification matrix in [Certificates and testing](certificates-and-testing.md); do not report the expected results above as measured results.

## Companion specifications

- [Wave 1 — Foundation, edge, App Gateway, and Front Door](wave-1-edge-appgw-cdn.md)
- [Waves 2–4 — optional products and cross-product wiring](wave-2-3-4-optional-products.md)
- [Certificate, DNS, state, and TLS testing contract](certificates-and-testing.md)

## Scope

This isolated `dev` PoC includes its regional resources and `rsa` DNS records, Key Vault certificate consumption, direct/native service TLS comparison, and HTTP routing checks. It excludes production traffic, changes to the DNS zone itself, certificate issuance, changes to the existing Key Vault's access model, and a live Azure deployment without its prerequisites and explicit operational authorization.

## Evidence

Evidence paths: this master spec and the three linked companion specs. Provider-schema facts are bounded to `hashicorp/azurerm` 4.81.0. Runtime TLS, DNS propagation, application responses, and Key Vault diagnostic observations are unverified until the documented tests are run.
