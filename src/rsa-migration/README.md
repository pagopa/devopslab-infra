# RSA migration TLS proof of concept

This Terraform root deploys a small Azure TLS comparison environment in `italynorth` reusing the existing certificates stored in Key Vault `dvopla-d-itn-core-kv` (`devopslab.pagopa.it` DNS zone). It uses the official `hashicorp/azurerm` provider and standalone AzureRM resources; it does not use Terraform modules or non-HashiCorp providers.

The mandatory Wave 1 baseline deploys a single Application Gateway HTTPS endpoint (`app_gateway_tls_mode` supports `"legacy_custom"`, `"custom_v2"`, `"mixed"`, and `"tls13"`; configured as `"custom_v2"` in `env/dev/terraform.tfvars`) and Azure Front Door on the zone apex. Waves 2–4 add API Management, application hosting, and PaaS probes. Product resources, including their identities, Key Vault policies, APIs, custom domains, and DNS records, are gated by their product flags.

## Files by technology

| File | Resources |
| --- | --- |
| `00_data.tf` | Shared Azure, Key Vault, and DNS data sources |
| `01_network.tf` | Resource group and shared network resources |
| `02_storage_static.tf` | Shared Storage static website origin |
| `03_app_gateway.tf` | Application Gateway and its DNS/TLS endpoints |
| `04_front_door.tf` | Front Door profile, endpoint, origin, routes, certificates, and DNS |
| `05_apim.tf` | API Management, custom domain, mock health API, and optional App Service passthrough |
| `06_app_service.tf` | Linux App Service, custom domain, certificate binding, and DNS verification |
| `07_container_apps.tf` | Container Apps environment/app, certificate, custom domain, and DNS verification |
| `08_storage_public.tf` | Public-network-enabled Storage account with a private probe container |
| `09_eventhub.tf` | Event Hubs namespace and probe hub |
| `10_servicebus.tf` | Service Bus namespace and probe queue |
| `99_main.tf` | Terraform/provider setup and project locals |
| `99_variables.tf` | Inputs and product feature flags |
| `99_outputs.tf` | Wave-safe outputs |

## Waves and product flags

Set flags in `env/dev/terraform.tfvars`. Wave 1 is the baseline; the flags let operators omit an individual product when needed. Later waves are optional.

| Wave | Flag | Product |
| --- | --- | --- |
| 1 | `enable_app_gateway` | Application Gateway TLS comparison endpoints |
| 1 | `enable_front_door` | Azure Front Door CDN endpoints |
| 2 | `enable_apim` | API Management custom gateway and mock API |
| 3 | `enable_app_service` | Linux App Service and APIM passthrough target |
| 3 | `enable_container_apps` | Azure Container Apps service endpoint |
| 4 | `enable_storage_public` | Public-network-enabled Storage probe |
| 4 | `enable_eventhub` | Event Hubs namespace and probe |
| 4 | `enable_servicebus` | Service Bus namespace and probe |

For example, set `enable_front_door = false` to disable Front Door and its associated resources as a unit. The same applies to the other product flags; dependent APIs such as APIM's App Service passthrough are only created when both related products are enabled.

## Prerequisites

1. Install Terraform and Azure CLI, authenticate with `az login`, and select an identity with permission to deploy the resources and manage the shared Key Vault/DNS zone.
2. Create the remote-state container `rsa-migration` in storage account `dvopladstinfraterraform` in resource group `io-infra-rg` before initializing the `dev` backend. The backend configuration is in `env/dev/backend.tfvars`.
3. Confirm the required service certificates exist in Key Vault `dvopla-d-itn-core-kv` before enabling any custom-domain product:
   - Application Gateway: `api-devopslab-pagopa-it` (`api.devopslab.pagopa.it`, single listener with gateway-level `ssl_policy` and `ssl_profile` aligned via `app_gateway_tls_mode` — `"legacy_custom"`, `"custom_v2"`, `"mixed"`, or `"tls13"`). Keep `manage_app_gateway_dns = false`: `src/core` owns the `api` DNS A record and reads this gateway's public IP. The RSA gateway public IP must exist when planning `src/core`. Before removing the RSA gateway or its public IP, repoint the DNS record in its owning stack.
   - Azure Front Door: `devopslab-pagopa-it` (`devopslab.pagopa.it` apex via Azure DNS Alias `A` record `@`). Front Door validates ownership through the customer certificate when its CN or SAN matches the hostname, so Terraform does not create a `_dnsauth` TXT record.
   - API Management (Wave 2): `api-internal-devopslab-pagopa-it` (`api.internal.devopslab.pagopa.it` via public `CNAME` `api.internal`).
   - App Service and Container Apps (Wave 3): `certificates.app`/`hostnames.app` and `certificates.aca`/`hostnames.aca` default to `null`, so both services deploy immediately on their native Azure HTTPS endpoints (`*.azurewebsites.net` and `*.azurecontainerapps.io`) without requiring extra certificates.
   The Azure identity used for the deployment must be able to manage access policies on `dvopla-d-itn-core-kv`. Front Door uses its system-assigned managed identity to read the certificate secret. Terraform grants that identity `Get` and `List` on Key Vault secrets before creating the Front Door secret. The existing grant for `front_door_service_principal_object_id` remains unchanged; confirm that no other profile uses it before removing it. App Service (when a custom domain is enabled) uses `app_service_service_principal_object_id` for its Microsoft first-party Key Vault reader.
4. Confirm the public DNS zone `devopslab.pagopa.it` exists and that the deployment identity can create records in it.
5. Set the mock registry URL, image, port, publisher details, and feature flags in `env/dev/terraform.tfvars`. The mock container image must be reachable by App Service and Container Apps.

## Terraform workflow

Run commands from this directory. `terraform.sh` selects the Azure subscription from `env/dev/backend.ini` and loads the environment's variable and backend configuration.

```sh
./terraform.sh list
./terraform.sh init dev
terraform validate
./terraform.sh plan dev -out=tfplan
```

Review the saved plan before applying it. Apply only the reviewed plan artifact, using the initialized Terraform working directory:

```sh
terraform apply tfplan
```

Do not use `-auto-approve` for a production deployment. Keep the plan and its review evidence with the deployment record.

### Enable managed identity on an existing Front Door profile

When the existing profile has no managed identity, AzureRM `4.81.0` does not expose the new principal ID in the plan that enables the identity. Bootstrap the profile in a separate deployment before planning the Key Vault grant and Front Door secret:

1. Create a targeted plan: `./terraform.sh plan dev -out=front-door-identity.tfplan -- -target='azurerm_cdn_frontdoor_profile.this[0]'`.
2. Verify that the plan only updates the existing profile in place to add its system-assigned identity. Apply the reviewed plan with `terraform apply front-door-identity.tfplan`.
3. Confirm that Front Door shows a system-assigned identity with a non-empty principal ID. Then run the normal, untargeted workflow above. Review that it adds the managed identity's Key Vault policy and leaves the legacy grant unchanged.

Do not use the targeted workflow for subsequent deployments once the profile has a principal ID.

## TLS 1.3 provider and service limitations

The configuration reflects the AzureRM `4.81.0` provider/service surface and does not claim that every service can be forced to TLS 1.3:

- Front Door's AzureRM `tls.minimum_version` setting is capped at `"TLS12"` (`"TLS13"` is rejected by `azurerm` `4.81.0`); `tls.cipher_suite { type = "TLS12_2023" }` enforces modern non-RSA TLS 1.2 ciphers and negotiates TLS 1.3.
- Event Hubs and Service Bus are configured with `minimum_tls_version = "1.2"`; AzureRM `4.81.0` rejects `"1.3"` for these namespace resources.
- Storage Accounts cap `min_tls_version` at `"TLS1_2"` (`"TLS1_3"` is not supported).
- API Management explicitly disables SSL 3.0, TLS 1.0/1.1, and the listed legacy cipher suites, but this provider configuration does not set a TLS 1.3 minimum.
- Container Apps TLS termination is platform-managed; the environment does not expose a configurable TLS minimum version or cipher-suite list.

Use the test matrix and service-specific notes in the [TLS PoC specification](../../.specs/azure-tls-1-3-poc/spec.md) when interpreting results.

## Run the HTTPS TLS checks

Run the parallel HTTPS/TLS report for the endpoints in `tests/endpoints.local.json` with:

```sh
./tests/run.sh
```

The runner resolves DNS and executes all TLS probes in parallel, then prints a
deterministic report at the end with:

- an **Overview** matrix across all endpoints comparing `TLS 1.2` and `TLS 1.3`
  (status, negotiated bulk cipher, and TLS handshake latency), `1.2 kRSA`,
  certificate key type, days to expiry, and HSTS;
- **Per-endpoint details** with assertion verdicts, a side-by-side
  **TLS 1.2 vs TLS 1.3** comparison table (protocol, cipher suite, bit strength
  and AEAD/CBC mode, key exchange & Forward Secrecy, TLS 1.2 Static RSA `kRSA`
  vs TLS 1.3 removal, auth/certificate key, handshake timing delta, ALPN/HTTP),
  a `Key differences (TLS 1.2 -> TLS 1.3)` summary, HSTS header, and verified
  leaf certificate & chain details (subject, issuer, SANs, key algorithm/size,
  signature algorithm, validity, SHA-256 fingerprint);
- a final **Summary** with counts, failed/inconclusive checks, informational
  TLS posture notes, and wall vs cumulative timing.

From this directory, copy the [example configuration](tests/endpoints.example.json). Keep only endpoints that are deployed. Replace the example URLs using values you already have from the deployment outputs:

| Endpoint | Output field | Path |
| --- | --- | --- |
| Application Gateway | `app_gateway_endpoints.endpoint` | `/` |
| Front Door | `front_door_endpoints.endpoint` and `custom_host` | `/` |
| API Management | `apim_endpoints.gateway` and `custom_host` | `/api/health` |
| App Service | `app_service_endpoints.native` and `custom_host` | `/health` |
| Container Apps | `container_app_endpoints.native` and `custom_host` | `/health` |

Use separate entries for native and custom hostnames. Omit missing or disabled hosts. For Application Gateway, use the test only when the hostname resolves to the intended deployment. If the DNS record still points at another gateway, use the manual `--resolve` check above instead.

```sh
cp tests/endpoints.example.json tests/endpoints.local.json
# Edit endpoints.local.json before running the checks.
./tests/run.sh
./tests/run.sh --workers 8 --timeout 5 tests/endpoints.local.json
```

Useful options (`./tests/run.sh --help`):

- `-w, --workers N`: maximum parallel probe workers (default: auto up to 12; use `1` for sequential execution).
- `-t, --timeout SECONDS`: per-connection timeout in seconds (default: `5`).
- `--no-color`: disable ANSI colors (also disabled automatically when output is not a TTY or `NO_COLOR` is set).
- `-q, --quiet`: suppress live progress output on `stderr`.

The Bash wrapper needs Python 3.10 or newer with TLS 1.2 and 1.3 support. It creates and reuses `tests/.venv` without installing packages. The runner does not invoke Terraform, access its state, or change Azure resources.

When `dig` is available, the runner tries its fresh DNS response before addresses
from the operating system resolver. This avoids stale macOS DNS cache entries and
the report identifies the address used for each connection.

Set `tls12` and `tls13` to `accept` or `reject` for each endpoint and scenario. For Application Gateway, `legacy_custom` expects 1.2 only, `custom_v2` and `mixed` expect both, and `tls13` expects 1.3 only. Treat the other example expectations as starting points to confirm against the deployment.

Each asserted check sends a `GET` with exactly one TLS version (TLS 1.2 or TLS 1.3). It verifies the certificate and hostname, and does not follow redirects. The report shows the requested and negotiated versions separately from the HTTP status. Only an explicit peer protocol-version alert counts as a rejection; DNS, timeouts, certificate failures and ambiguous handshake errors are inconclusive. `health: true` also requires HTTP `2xx` for an accepted version. Other HTTP statuses are reported but not asserted. The additional handshake-only Static RSA (`kRSA` on TLS 1.2) posture probe is informational and does not change the exit code.

The report omits query strings and arbitrary headers (only `Strict-Transport-Security` is inspected for HSTS reporting). To include a body excerpt, set `preview: true` only on a trusted health endpoint known to return no sensitive data. It enables up to 160 bytes of a successful, uncompressed text or JSON response. Exit codes: `0` all checks matched, `1` at least one check failed or was inconclusive, `2` invalid configuration or setup error.
