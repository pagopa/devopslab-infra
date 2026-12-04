Status: ready-for-agent

Area: Azure TLS 1.3 PoC
Topic: Optional Waves 2–4
Feature: Independently gated APIM, application, and public PaaS products
Outcome: Enable each optional TLS target independently and keep gateway/APIM wiring conditional on the actual product flags.

# Waves 2–4 — Optional Products and Wiring

## Scope

This spec covers the six independently gated products in Waves 2–4 and their conditional wiring to App Gateway/APIM. It excludes Wave 1 resource definitions and changes to the existing Key Vault or DNS zone.

## Flags and files

There are no wave-wide switches. Each product has its own `terraform.tfvars` boolean, default `false`:

| Wave | Flag | File | Product and required behavior |
| --- | --- | --- | --- |
| 2 | `enable_apim` | `05_apim.tf` | `azurerm_api_management` `Developer_1` STv2 plus `azurerm_api_management_custom_domain` for `apim.rsa.devopslab.pagopa.it`, pre-created UAMI, Key Vault Access Policy, hardened security settings, `/api/health` mock and optional App Service passthrough. |
| 3 | `enable_app_service` | `06_app_service.tf` | `azurerm_service_plan` and `azurerm_linux_web_app` on Linux `B1`, image `ghcr.io/pagopa/devops-app-status:v2.1.0`, port `8080`, `minimum_tls_version = "1.3"`, `minimum_tls_cipher_suite = "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256"`, `scm_minimum_tls_version = "1.3"`, custom domain `app.rsa.devopslab.pagopa.it`, `asuid.app` TXT, CNAME, and SNI certificate binding. |
| 3 | `enable_container_apps` | `07_container_apps.tf` | `azurerm_container_app_environment` (Consumption, `identity = UserAssigned`) and `azurerm_container_app` using the same image on ingress port `8080` and `min_replicas = 0`; `azurerm_container_app_environment_certificate` uses `certificate_key_vault` and the UAMI. Bind `aca.rsa.devopslab.pagopa.it` with `asuid.aca` TXT, CNAME, and `SniEnabled`. |
| 4 | `enable_storage_public` | `08_storage_public.tf` | `azurerm_storage_account` StorageV2 `Standard_LRS` direct TLS target; set `min_tls_version = "TLS1_2"`. This is not the foundation Static Website account. |
| 4 | `enable_eventhub` | `09_eventhub.tf` | `azurerm_eventhub_namespace` `Standard` and `azurerm_eventhub`; set `minimum_tls_version = "1.2"`. Standard enables the optional Kafka TLS probe on port `9093`. |
| 4 | `enable_servicebus` | `10_servicebus.tf` | `azurerm_servicebus_namespace` `Basic` and `azurerm_servicebus_queue`; set `minimum_tls_version = "1.2"`. |

The existing `dvopla-d-itn-core-kv` is reused directly as the ninth Lane 3 TLS target; it is not recreated, reconfigured, or counted among these eight flags. Use `italynorth` and the `dvopla-d-itn-rsa-*` naming tuple for regional resources. Azure DNS, Front Door, and Entra ID are global services.

## Cross-product wiring matrix

| Product flag | If App Gateway is enabled | If APIM is enabled | If App Gateway is disabled |
| --- | --- | --- | --- |
| `enable_apim` | Add `/api*` route to APIM. | Create APIM and standalone `/api/health` mock regardless of gateway state. | No gateway route; APIM's custom hostname remains its independent direct endpoint. |
| `enable_app_service` | Add `/app*` route to App Service. | Add `/api/app` passthrough only when both `enable_apim` and `enable_app_service` are true. | No gateway route; App Service remains directly testable. |
| `enable_container_apps` | Add `/aca*` route to Container Apps. | No APIM dependency. | No gateway route; ACA remains directly testable. |
| `enable_storage_public` | No path rule; this is a separate public PaaS target. | No APIM dependency. | Direct public endpoint remains testable. |
| `enable_eventhub` | No path rule; test its native public endpoint/ports. | No APIM dependency. | Direct public endpoint remains testable. |
| `enable_servicebus` | No path rule; test its native public endpoint/ports. | No APIM dependency. | Direct public endpoint remains testable. |

If `enable_app_gateway` is false, remove its routes, listeners, public IP, and DNS A records without disabling otherwise enabled products. If any product flag is false, its own resources, DNS records, Key Vault policy, certificate data lookup, and outputs must be absent. Wave 3 and Wave 4 products do not implicitly enable APIM or App Gateway.

## Product-specific contracts

### Wave 2 — API Management

- Use `Developer_1` STv2. Allow for its comparatively long provisioning time (approximately 30–45 minutes).
- Create the UAMI before APIM and its custom-domain configuration; grant its Key Vault secret-read policy before the certificate is consumed. This avoids an identity/policy dependency cycle.
- Use the `apim` hostname and its Key Vault certificate. Configure APIM's `security` block to disable all `tls_rsa_*`, `tls_ecdhe_*_cbc_*`, and `triple_des` suites. APIM does not expose a TLS 1.3-only minimum switch.
- Always provide a standalone mock `GET /api/health`; create `/api/app` passthrough only when App Service is enabled. With App Gateway enabled, route `/api*` to APIM.

### Wave 3 — App Service and Container Apps

- App Service runs the verified image on `8080`, sets `WEBSITES_PORT = "8080"`, configures both `minimum_tls_version = "1.3"` and `scm_minimum_tls_version = "1.3"`, and uses the stated minimum TLS 1.2 cipher suite. Bind the `app` certificate with SNI after the `asuid.app` TXT and CNAME are present.
- Container Apps uses Consumption, a Consumption Environment and a user-assigned identity. Its Key Vault-backed environment certificate supplies the `aca` SNI binding; create the `asuid.aca` TXT and CNAME first. Configure ingress for the mock's port `8080` and `min_replicas = 0`.
- Container Apps TLS minimum and cipher suites are platform-managed and are not configurable through this design. Treat TLS 1.2/1.3 negotiation and Static RSA/CBC rejection as runtime questions: run T1–T6 both against the direct ACA hostname and through each enabled App Gateway listener's `/aca*` route.

### Wave 4 — Direct PaaS targets

- Public Storage has `min_tls_version = "TLS1_2"`; TLS 1.3 may negotiate but cannot be required through this property, and cipher suites are platform-managed.
- Event Hubs Standard and Service Bus Basic both set `minimum_tls_version = "1.2"`. Their platform owns cipher selection. Test HTTPS on `443`, AMQP TLS on `5671`, and Event Hubs Kafka TLS on `9093` where the client/protocol setup permits.
- Reuse the existing Key Vault's native `*.vault.azure.net` endpoint for Lane 3. Do not alter the vault or claim that its diagnostics expose the negotiated TLS cipher; use the diagnostic contract in `certificates-and-testing.md` to correlate service requests.

## Verified `azurerm` 4.81.0 TLS 1.3 provider gaps

These are provider-schema findings, not claims about what the underlying Azure APIs or platform may support:

1. **Front Door:** `tls.minimum_version = "TLS13"` is rejected by `azurerm` 4.81.0. `"TLS12"` is accepted, and `tls.cipher_suite { type = "TLS12_2023" }` is supported.
2. **Event Hubs:** `minimum_tls_version = "1.3"` is rejected; `"1.2"` is accepted.
3. **Service Bus:** `minimum_tls_version = "1.3"` is rejected; `"1.2"` is accepted.

Storage's `"TLS1_3"` minimum is also unavailable (provider/Azure ceiling is `"TLS1_2"`), but this is documented separately as a Storage platform capability boundary, not one of the three provider gaps above. Do not add `azapi` to work around any gap.

## Acceptance checks

- [ ] All six optional flags default off and act independently.
- [ ] The wiring matrix is reflected in conditional resources and App Gateway path rules; APIM passthrough exists only when both relevant flags are true.
- [ ] Each custom hostname's DNS, certificate lookup, and access policy exist only with its product.
- [ ] The three provider gaps are documented and the HCL uses the accepted `1.2`/`TLS12` values.
- [ ] T1–T6 results distinguish provider-schema evidence, platform hypotheses, TLS handshakes, and HTTP/application responses.

## Evidence

The three provider gaps are verified against `hashicorp/azurerm` 4.81.0 and summarized in [the master spec](spec.md). Managed-service TLS behavior, deployments, and cross-product HTTP routing remain hypotheses until the [T1–T6 checks](certificates-and-testing.md) are run.
