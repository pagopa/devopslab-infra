Status: ready-for-agent

Area: Azure TLS 1.3 PoC
Topic: Operational prerequisites and verification
Feature: Certificates, DNS, state bootstrap, and T1–T6
Outcome: Make certificate consumption and test results reproducible without modifying shared DNS or Key Vault configuration.

# Certificates, DNS, State, and Testing Contract

## Scope

This spec defines external bootstrap prerequisites, the Key Vault certificate and DNS contracts, and the evidence required to report TLS and application outcomes. It does not create certificates, bootstrap state, mutate the shared DNS zone, or configure the existing Key Vault.

## Prerequisites

1. **Remote state:** Before `terraform init`, verify/create blob container `rsa-migration` in storage account `dvopladstinfraterraform`, resource group `io-infra-rg`. This container is a prerequisite; Terraform state cannot create its own backend container.
2. **Certificates:** Import the required X.509 certificates into the existing Key Vault `/subscriptions/ac17914c-79bf-48fa-831e-1359ef74c1d5/resourceGroups/dvopla-d-itn-sec-rg/providers/Microsoft.KeyVault/vaults/dvopla-d-itn-core-kv` before `apply`. The names below are the IaC contract, not a claim that these new certificate objects already exist. Use RSA 2048+ certificates with private key available to Key Vault's secret representation.
3. **DNS:** Use the existing `devopslab.pagopa.it` Azure DNS zone in `dvopla-d-itn-vnet-rg` as a read-only data source. Ensure product-gated DNS records and required validation TXT records have propagated before binding or certificate validation.
4. **Provider and identity:** Pin `hashicorp/azurerm ~> 4.81.0`; do not add `azuread`, `azapi`, modules, or third-party providers. Supply the verified Microsoft service-principal object IDs through `terraform.tfvars`.

## Key Vault certificate table

The `certificates` object variable in `terraform.tfvars` maps each custom hostname to a Key Vault certificate name. Data sources are gated by their consuming product. Use `versionless_secret_id` where the Azure resource consumes a secret URI; Front Door consumes a certificate URI and uses `versionless_id`.

| Hostname | `terraform.tfvars` `certificates` key / default KV certificate name | SAN required | Consumer | URI attribute |
| --- | --- | --- | --- | --- |
| `coexist.rsa.devopslab.pagopa.it` | `certificates.coexist = "coexist-rsa-devopslab-pagopa-it"` | Exact hostname or `*.rsa.devopslab.pagopa.it` | App Gateway coexist listener | `versionless_secret_id` |
| `tls13.rsa.devopslab.pagopa.it` | `certificates.tls13 = "tls13-rsa-devopslab-pagopa-it"` | Exact hostname or `*.rsa.devopslab.pagopa.it` | App Gateway TLS 1.3 listener | `versionless_secret_id` |
| `cdn.rsa.devopslab.pagopa.it` | `certificates.cdn = "cdn-rsa-devopslab-pagopa-it"` | Exact hostname or `*.rsa.devopslab.pagopa.it` | Front Door `CustomerCertificate` | `versionless_id` |
| `apim.rsa.devopslab.pagopa.it` | `certificates.apim = "apim-rsa-devopslab-pagopa-it"` | Exact hostname or `*.rsa.devopslab.pagopa.it` | APIM custom domain | `versionless_secret_id` |
| `app.rsa.devopslab.pagopa.it` | `certificates.app = "app-rsa-devopslab-pagopa-it"` | Exact hostname or `*.rsa.devopslab.pagopa.it` | App Service SNI certificate binding | `versionless_secret_id` |
| `aca.rsa.devopslab.pagopa.it` | `certificates.aca = "aca-rsa-devopslab-pagopa-it"` | Exact hostname or `*.rsa.devopslab.pagopa.it` | Container Apps Environment certificate | `versionless_secret_id` |

The wildcard SAN covers these one-label hostnames. To reuse one wildcard object, point multiple keys in `certificates` to the same Key Vault certificate name; no wildcard certificate is created by Terraform. The wildcard does not cover the zone apex or deeper names. A product-off flag must suppress its certificate data source, even if its `certificates` key is populated.

## Required Key Vault Access Policies

The shared vault uses the Access Policy model. Add only standalone `azurerm_key_vault_access_policy` grants for PoC identities; do not manage the vault resource or use inline `access_policy` configuration that could overwrite other principals. `Get` is needed for Key Vault secret material; the Terraform reader also needs certificate metadata access.

| Principal | Object ID source | Minimum permissions | Applies when |
| --- | --- | --- | --- |
| Terraform execution identity | Identity used by the configured provider/backend | Certificates `Get`, `List`; Secrets `Get`, `List` | Any enabled Key Vault certificate data source |
| App Gateway user-assigned identity | Object ID of the PoC UAMI | Secrets `Get` | `enable_app_gateway` |
| Front Door Microsoft service principal | `front_door_service_principal_object_id = "f3b3f72f-4770-47a5-8c1e-aa298003be12"` | Secrets `Get` | `enable_front_door` |
| APIM user-assigned identity | Object ID of the pre-created PoC UAMI | Secrets `Get` | `enable_apim` |
| Microsoft Azure App Service service principal | `app_service_service_principal_object_id = "bb319217-f6ab-45d9-833d-555ef1173316"` | Secrets `Get` | `enable_app_service` |
| Container Apps Environment user-assigned identity | Object ID of the PoC UAMI | Secrets `Get` | `enable_container_apps` |

No `azuread` lookup is used: the two Microsoft first-party IDs above are explicit inputs. Validate the exact least-privilege permissions during implementation against each Azure service's Key Vault integration; do not broaden them pre-emptively. The existing vault's access model and unrelated policies remain unchanged.

## DNS record contract

All names below are relative to the existing `devopslab.pagopa.it` zone. The Terraform stack owns only the listed `rsa` records, and each record is gated by its product flag.

| Relative record name | Type | Target/value | Product gate |
| --- | --- | --- | --- |
| `coexist.rsa` | A | App Gateway public IPv4 | `enable_app_gateway` |
| `tls13.rsa` | A | App Gateway public IPv4 | `enable_app_gateway` |
| `cdn.rsa` | CNAME | Front Door endpoint hostname | `enable_front_door` |
| `_dnsauth.cdn.rsa` | TXT | Front Door custom-domain validation token | `enable_front_door` |
| `apim.rsa` | CNAME | APIM gateway hostname | `enable_apim` |
| `app.rsa` | CNAME | App Service default hostname | `enable_app_service` |
| `asuid.app.rsa` | TXT | App Service custom-domain verification ID | `enable_app_service` |
| `aca.rsa` | CNAME | Container Apps app/environment ingress hostname | `enable_container_apps` |
| `asuid.aca.rsa` | TXT | Container Apps custom-domain verification value | `enable_container_apps` |

The exact CNAME targets and TXT values are service outputs, not constants. Read them from the corresponding resource attributes. Do not create `cdn` or `_dnsauth.cdn` records when Front Door is disabled, or `asuid.*` records when their product is disabled. Never alter the parent zone, its NS records, or records outside `rsa`.

## T1–T6 verification protocol

Run tests from an external client against each enabled public boundary. Send SNI for the exact hostname and validate the certificate hostname and trust chain. Do not use `-k`, `--insecure`, `-verify_quiet` as a substitute for verification, or a self-signed bypass. For OpenSSL, use the system trust store or an approved CA bundle with `-CAfile "$CA_BUNDLE"`, plus `-servername "$HOST" -verify_hostname "$HOST" -verify_return_error`. Use normal CA validation with `curl`.

Record each outcome in two fields: (1) TLS handshake, negotiated protocol, cipher, and certificate-chain result; (2) HTTP status/body or application-protocol result. A successful handshake followed by HTTP 401/404/5xx is not a TLS failure. A failed handshake has no HTTP result. For non-HTTP ports, report TLS separately from the protocol negotiation.

### Endpoint × port × profile matrix

| Endpoint | Port(s) | TLS profile / gate | Verification scope |
| --- | --- | --- | --- |
| `coexist.rsa.devopslab.pagopa.it` | 443 | App Gateway `AppGwSslPolicy20220101S` / `enable_app_gateway` | T1–T6. Also exercise `/static*` and enabled `/api*`, `/app*`, `/aca*` routes. |
| `tls13.rsa.devopslab.pagopa.it` | 443 | App Gateway `CustomV2`, `TLSv1_3` / `enable_app_gateway` | T1–T6; TLS 1.2 and TLS 1.1 handshakes must fail. Exercise each enabled route over TLS 1.3. |
| `cdn.rsa.devopslab.pagopa.it` | 443 | Front Door `TLS12_2023` / `enable_front_door` | T1–T6; T6 must fetch the Static Website page. |
| `apim.rsa.devopslab.pagopa.it` | 443 | APIM `security` settings / `enable_apim` | T1–T6; validate `/api/health`; validate `/api/app` only when App Service is enabled. No TLS 1.3-only expectation. |
| `app.rsa.devopslab.pagopa.it` | 443 | App Service min TLS `1.3` / `enable_app_service` | T1–T6; only TLS 1.3 should negotiate. Check SNI certificate binding and health response. |
| `aca.rsa.devopslab.pagopa.it` | 443 | Container Apps platform-managed ingress / `enable_container_apps` | T1–T6 directly. Also send HTTP health request via `/aca*` through each enabled App Gateway listener; edge TLS profile is the listener's profile. |
| Static Website `primary_web_host` | 443 | Azure Storage website endpoint / Foundation | T1–T6 directly; use `/` or a known page. Also fetch via App Gateway `/static*` and Front Door. |
| Public Storage blob hostname | 443 | Azure Storage platform / `enable_storage_public` | T1–T5; T6 uses the `probe` container (`private`, so unauthenticated `GET` returns an authorization/not-found HTTP response while proving the TLS handshake, or use an authorized request). |
| `dvopla-d-itn-core-kv.vault.azure.net` | 443 | Existing Key Vault platform / always in Lane 3 | T1–T5; T6 may return authorization failure and is not expected to return 200 without an authorized request. Correlate a probe request with AuditEvent diagnostics. |
| `<namespace>.servicebus.windows.net` (Event Hubs) | 443, 5671, 9093 | Event Hubs Standard / `enable_eventhub` | T1–T5 on HTTPS, AMQP TLS, and Kafka TLS where supported; T6/HTTP only on 443. |
| `<namespace>.servicebus.windows.net` (Service Bus) | 443, 5671 | Service Bus Basic / `enable_servicebus` | T1–T5 on HTTPS and AMQP TLS; T6/HTTP only on 443. |

For routes, verify both App Gateway listeners independently. On `coexist`, TLS 1.2 ECDHE-GCM and TLS 1.3 should reach the enabled backend; on `tls13`, only TLS 1.3 should reach it. Backend health probes use explicit paths (`/` for Static Website, `/health` for App Service and Container Apps, and `/api/health` for APIM) so a route prefix does not cause a false unhealthy backend.

### Test cases and expected outcomes

| Test | Client probe | Configured-profile expectation | Platform-managed endpoint expectation |
| --- | --- | --- | --- |
| T1 — TLS 1.3 | Force TLS 1.3; record negotiated TLS 1.3 AEAD suite and chain validation. | Pass on App Gateway coexist and strict listeners, Front Door, APIM, App Service, and ACA. | TLS 1.3 negotiation is expected on Azure Storage, Key Vault, Event Hubs, and Service Bus; measure it. |
| T2 — TLS 1.2 ECDHE-GCM | Force TLS 1.2 with `ECDHE-RSA-AES128-GCM-SHA256` and `ECDHE-RSA-AES256-GCM-SHA384`. | Pass on coexistence profiles and APIM; fail on App Gateway strict TLS 1.3 and TLS 1.3-minimum App Service. Front Door `TLS12_2023` is expected to accept hardened TLS 1.2. | Measure direct PaaS and ACA behavior. |
| T3 — TLS 1.2 Static RSA | Probe the locally available `TLS_RSA_*` suite families, including RSA AES-GCM, AES-CBC, and 3DES-CBC where the client supports them. | Fail on hardened App Gateway, Front Door, APIM, App Service, and TLS 1.3-only profiles. | Cipher behavior is platform-managed; capture rather than assume the result. |
| T4 — TLS 1.2 CBC | Probe every locally available TLS 1.2 `*_CBC_*` family (RSA, ECDHE, and DHE variants); record unsupported local suites as client limitations. | Fail on hardened App Gateway, Front Door, APIM, and App Service. | Cipher behavior is platform-managed; capture rather than assume the result. |
| T5 — TLS 1.1 | Force TLS 1.1 with SNI and chain verification enabled. | Fail on all configured Azure endpoints. | TLS 1.1 rejection is expected from Azure platform endpoints; measure each service. |
| T6 — HTTP/application | Use `curl` with TLS pinned to `1.3`, then `1.2` where T2 is expected to pass; request health paths and routed paths. | Expect HTTP 200 on configured healthy routes. TLS 1.3-only profiles should return application responses only over TLS 1.3. | Use service-appropriate requests; HTTP status is independent evidence and may be 401/403 for an unauthenticated Key Vault request. |

Example OpenSSL probes (substitute a tested hostname and use an approved trust bundle):

```sh
openssl s_client -connect "$HOST:443" -servername "$HOST" -verify_hostname "$HOST" -verify_return_error -CAfile "$CA_BUNDLE" -tls1_3
openssl s_client -connect "$HOST:443" -servername "$HOST" -verify_hostname "$HOST" -verify_return_error -CAfile "$CA_BUNDLE" -tls1_2 -cipher 'ECDHE-RSA-AES128-GCM-SHA256:ECDHE-RSA-AES256-GCM-SHA384'
openssl s_client -connect "$HOST:443" -servername "$HOST" -verify_hostname "$HOST" -verify_return_error -CAfile "$CA_BUNDLE" -tls1_2 -cipher 'AES128-SHA:AES256-SHA:AES128-SHA256:AES256-SHA256:AES128-GCM-SHA256:AES256-GCM-SHA384:DES-CBC3-SHA'
curl --fail-with-body --show-error --tlsv1.3 --tls-max 1.3 "https://$HOST/health"
curl --fail-with-body --show-error --tlsv1.2 --tls-max 1.2 "https://$HOST/health"
```

For CBC coverage, use a client-supported list containing every available TLS 1.2 CBC family (for example `ECDHE-RSA-AES128-SHA`, `ECDHE-RSA-AES256-SHA`, `ECDHE-RSA-AES128-SHA256`, `ECDHE-RSA-AES256-SHA384`, corresponding ECDHE-ECDSA suites, DHE-RSA CBC suites, and the `TLS_RSA_*` CBC suites). Test each offered cipher or an exhaustive locally generated list; do not infer “all CBC rejected” from one ECDHE example. Test TLS 1.1 only if the local OpenSSL build still permits offering it; otherwise record the client limitation.

### Key Vault diagnostic correlation

Confirm `AuditEvent` diagnostics are routed to the configured Log Analytics workspace. For an authorized test request to `dvopla-d-itn-core-kv.vault.azure.net`, record UTC timestamp, request/correlation ID, operation, status, and client IP, then verify the matching audit event. Audit correlation proves the request reached Key Vault; do not claim that AuditEvent reports the negotiated TLS version or cipher unless the emitted event actually contains those fields.

## Acceptance checks

- [ ] Every enabled custom hostname resolves to a pre-created Key Vault certificate with a matching SAN and the correct versionless URI type.
- [ ] Key Vault Access Policies are limited to the reader and enabled service identities; existing vault configuration and unrelated policies remain unchanged.
- [ ] Each enabled DNS record is confined to the `rsa` subtree, with service outputs used for CNAME/TXT values.
- [ ] T1–T6 results capture SNI, certificate-chain validation, handshake/cipher, and HTTP/application outcomes separately; no test uses an insecure certificate bypass.

## Evidence

Verified schema facts are limited to `hashicorp/azurerm` 4.81.0 as stated in the master spec. DNS target values, certificate imports and bindings, managed-service negotiation, App Gateway route health, HTTP responses, and Key Vault diagnostic correlation are runtime checks and remain **not run** until the PoC prerequisites are satisfied. Record actual commands, timestamp, endpoint, TLS result, chain result, negotiated cipher, and HTTP/application result in the implementation run evidence.
