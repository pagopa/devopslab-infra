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

<!-- BEGIN_TF_DOCS -->
## Requirements

| Name | Version |
|------|---------|
| <a name="requirement_terraform"></a> [terraform](#requirement\_terraform) | >= 1.9.0 |
| <a name="requirement_azurerm"></a> [azurerm](#requirement\_azurerm) | ~> 4.81.0 |

## Modules

No modules.

## Resources

| Name | Type |
|------|------|
| [azurerm_api_management.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/api_management) | resource |
| [azurerm_api_management_api.app_passthrough](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/api_management_api) | resource |
| [azurerm_api_management_api.health](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/api_management_api) | resource |
| [azurerm_api_management_api_operation.app_passthrough_health](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/api_management_api_operation) | resource |
| [azurerm_api_management_api_operation.health_get](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/api_management_api_operation) | resource |
| [azurerm_api_management_api_policy.health_mock](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/api_management_api_policy) | resource |
| [azurerm_api_management_custom_domain.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/api_management_custom_domain) | resource |
| [azurerm_app_service_certificate.app](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/app_service_certificate) | resource |
| [azurerm_app_service_certificate_binding.app](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/app_service_certificate_binding) | resource |
| [azurerm_app_service_custom_hostname_binding.app](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/app_service_custom_hostname_binding) | resource |
| [azurerm_application_gateway.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/application_gateway) | resource |
| [azurerm_cdn_frontdoor_custom_domain.cdn](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cdn_frontdoor_custom_domain) | resource |
| [azurerm_cdn_frontdoor_endpoint.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cdn_frontdoor_endpoint) | resource |
| [azurerm_cdn_frontdoor_origin.static](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cdn_frontdoor_origin) | resource |
| [azurerm_cdn_frontdoor_origin_group.static](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cdn_frontdoor_origin_group) | resource |
| [azurerm_cdn_frontdoor_profile.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cdn_frontdoor_profile) | resource |
| [azurerm_cdn_frontdoor_route.static](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cdn_frontdoor_route) | resource |
| [azurerm_cdn_frontdoor_secret.cdn](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/cdn_frontdoor_secret) | resource |
| [azurerm_container_app.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/container_app) | resource |
| [azurerm_container_app_custom_domain.aca](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/container_app_custom_domain) | resource |
| [azurerm_container_app_environment.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/container_app_environment) | resource |
| [azurerm_container_app_environment_certificate.aca](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/container_app_environment_certificate) | resource |
| [azurerm_dns_a_record.app_gateway](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_a_record) | resource |
| [azurerm_dns_a_record.cdn_apex](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_a_record) | resource |
| [azurerm_dns_cname_record.aca](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_cname_record) | resource |
| [azurerm_dns_cname_record.apim](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_cname_record) | resource |
| [azurerm_dns_cname_record.app](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_cname_record) | resource |
| [azurerm_dns_cname_record.cdn](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_cname_record) | resource |
| [azurerm_dns_txt_record.aca_verification](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_txt_record) | resource |
| [azurerm_dns_txt_record.app_verification](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/dns_txt_record) | resource |
| [azurerm_eventhub.probe](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/eventhub) | resource |
| [azurerm_eventhub_namespace.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/eventhub_namespace) | resource |
| [azurerm_key_vault_access_policy.aca](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/key_vault_access_policy) | resource |
| [azurerm_key_vault_access_policy.apim](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/key_vault_access_policy) | resource |
| [azurerm_key_vault_access_policy.app_gateway](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/key_vault_access_policy) | resource |
| [azurerm_key_vault_access_policy.app_service](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/key_vault_access_policy) | resource |
| [azurerm_key_vault_access_policy.front_door](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/key_vault_access_policy) | resource |
| [azurerm_key_vault_access_policy.front_door_managed_identity](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/key_vault_access_policy) | resource |
| [azurerm_linux_web_app.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/linux_web_app) | resource |
| [azurerm_log_analytics_workspace.aca](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/log_analytics_workspace) | resource |
| [azurerm_public_ip.app_gateway](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/public_ip) | resource |
| [azurerm_resource_group.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/resource_group) | resource |
| [azurerm_service_plan.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/service_plan) | resource |
| [azurerm_servicebus_namespace.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/servicebus_namespace) | resource |
| [azurerm_servicebus_queue.probe](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/servicebus_queue) | resource |
| [azurerm_storage_account.public](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/storage_account) | resource |
| [azurerm_storage_account.static](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/storage_account) | resource |
| [azurerm_storage_account_static_website.static](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/storage_account_static_website) | resource |
| [azurerm_storage_blob.index](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/storage_blob) | resource |
| [azurerm_storage_container.public_probe](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/storage_container) | resource |
| [azurerm_subnet.app_gateway](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/subnet) | resource |
| [azurerm_user_assigned_identity.aca](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/user_assigned_identity) | resource |
| [azurerm_user_assigned_identity.apim](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/user_assigned_identity) | resource |
| [azurerm_user_assigned_identity.app_gateway](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/user_assigned_identity) | resource |
| [azurerm_virtual_network.this](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/resources/virtual_network) | resource |
| [azurerm_client_config.current](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/client_config) | data source |
| [azurerm_dns_zone.public](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/dns_zone) | data source |
| [azurerm_key_vault.core](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/key_vault) | data source |
| [azurerm_key_vault_certificate.aca](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/key_vault_certificate) | data source |
| [azurerm_key_vault_certificate.apim](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/key_vault_certificate) | data source |
| [azurerm_key_vault_certificate.app](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/key_vault_certificate) | data source |
| [azurerm_key_vault_certificate.app_gateway](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/key_vault_certificate) | data source |
| [azurerm_key_vault_certificate.cdn](https://registry.terraform.io/providers/hashicorp/azurerm/latest/docs/data-sources/key_vault_certificate) | data source |

## Inputs

| Name | Description | Type | Default | Required |
|------|-------------|------|---------|:--------:|
| <a name="input_apim_publisher_email"></a> [apim\_publisher\_email](#input\_apim\_publisher\_email) | Publisher email for the API Management service. | `string` | `"cloud-strategy@pagopa.it"` | no |
| <a name="input_apim_publisher_name"></a> [apim\_publisher\_name](#input\_apim\_publisher\_name) | Publisher name for the API Management service. | `string` | `"PagoPA DevOpsLab"` | no |
| <a name="input_app_gateway_subnet_prefixes"></a> [app\_gateway\_subnet\_prefixes](#input\_app\_gateway\_subnet\_prefixes) | Address prefixes for the dedicated Application Gateway subnet. | `list(string)` | <pre>[<br/>  "10.70.1.0/24"<br/>]</pre> | no |
| <a name="input_app_gateway_tls_mode"></a> [app\_gateway\_tls\_mode](#input\_app\_gateway\_tls\_mode) | TLS policy mode for the Application Gateway (applied to both gateway-level ssl\_policy and ssl\_profile): 'legacy\_custom' (Custom TLSv1\_2 + 2 RSA ECDHE-GCM ciphers, no TLS 1.3), 'custom\_v2' (CustomV2 TLSv1\_2 + 2 RSA ECDHE-GCM ciphers + automatic TLS 1.3), 'mixed' (Predefined AppGwSslPolicy20220101S: TLS 1.2 RSA/ECDSA + TLS 1.3), or 'tls13' (CustomV2 TLSv1\_3-only). | `string` | `"mixed"` | no |
| <a name="input_app_service_service_principal_object_id"></a> [app\_service\_service\_principal\_object\_id](#input\_app\_service\_service\_principal\_object\_id) | Microsoft Azure App Service service principal object ID used for Key Vault certificate access. | `string` | `"bb319217-f6ab-45d9-833d-555ef1173316"` | no |
| <a name="input_certificates"></a> [certificates](#input\_certificates) | Key Vault certificate names for each custom-domain product. Set app or aca to null to use only native Azure HTTPS endpoints. | <pre>object({<br/>    app_gateway = string<br/>    cdn         = string<br/>    apim        = string<br/>    app         = optional(string)<br/>    aca         = optional(string)<br/>  })</pre> | <pre>{<br/>  "aca": null,<br/>  "apim": "api-internal-devopslab-pagopa-it",<br/>  "app": null,<br/>  "app_gateway": "api-devopslab-pagopa-it",<br/>  "cdn": "devopslab-pagopa-it"<br/>}</pre> | no |
| <a name="input_dns_zone_name"></a> [dns\_zone\_name](#input\_dns\_zone\_name) | Name of the existing public DNS zone. | `string` | `"devopslab.pagopa.it"` | no |
| <a name="input_dns_zone_resource_group_name"></a> [dns\_zone\_resource\_group\_name](#input\_dns\_zone\_resource\_group\_name) | Resource group containing the existing public DNS zone. | `string` | `"dvopla-d-itn-vnet-rg"` | no |
| <a name="input_domain"></a> [domain](#input\_domain) | PoC domain name used in resource names and public DNS records. | `string` | `"rsa"` | no |
| <a name="input_enable_apim"></a> [enable\_apim](#input\_enable\_apim) | Enable APIM routing through the Application Gateway. | `bool` | `false` | no |
| <a name="input_enable_app_gateway"></a> [enable\_app\_gateway](#input\_enable\_app\_gateway) | Create the Wave 1 Application Gateway and its network dependencies. | `bool` | `true` | no |
| <a name="input_enable_app_service"></a> [enable\_app\_service](#input\_enable\_app\_service) | Enable App Service routing through the Application Gateway. | `bool` | `false` | no |
| <a name="input_enable_container_apps"></a> [enable\_container\_apps](#input\_enable\_container\_apps) | Enable Container Apps routing through the Application Gateway. | `bool` | `false` | no |
| <a name="input_enable_eventhub"></a> [enable\_eventhub](#input\_enable\_eventhub) | Enable the Wave 4 Event Hubs product. | `bool` | `false` | no |
| <a name="input_enable_front_door"></a> [enable\_front\_door](#input\_enable\_front\_door) | Create the Wave 1 Front Door endpoint and static origin. | `bool` | `true` | no |
| <a name="input_enable_servicebus"></a> [enable\_servicebus](#input\_enable\_servicebus) | Enable the Wave 4 Service Bus product. | `bool` | `false` | no |
| <a name="input_enable_storage_public"></a> [enable\_storage\_public](#input\_enable\_storage\_public) | Enable the Wave 4 public storage product. | `bool` | `false` | no |
| <a name="input_env"></a> [env](#input\_env) | Environment name. | `string` | `"dev"` | no |
| <a name="input_env_short"></a> [env\_short](#input\_env\_short) | Short environment name used in resource names. | `string` | `"d"` | no |
| <a name="input_front_door_service_principal_object_id"></a> [front\_door\_service\_principal\_object\_id](#input\_front\_door\_service\_principal\_object\_id) | Microsoft Azure Front Door service principal object ID used for Key Vault certificate access. | `string` | `"f3b3f72f-4770-47a5-8c1e-aa298003be12"` | no |
| <a name="input_hostnames"></a> [hostnames](#input\_hostnames) | Custom hostnames matching the certificates stored in Key Vault. Set app or aca to null to skip custom domain configuration. | <pre>object({<br/>    app_gateway = string<br/>    cdn         = string<br/>    apim        = string<br/>    app         = optional(string)<br/>    aca         = optional(string)<br/>  })</pre> | <pre>{<br/>  "aca": null,<br/>  "apim": "api.internal.devopslab.pagopa.it",<br/>  "app": null,<br/>  "app_gateway": "api.devopslab.pagopa.it",<br/>  "cdn": "devopslab.pagopa.it"<br/>}</pre> | no |
| <a name="input_key_vault_name"></a> [key\_vault\_name](#input\_key\_vault\_name) | Name of the existing Key Vault containing the PoC certificates. | `string` | `"dvopla-d-itn-core-kv"` | no |
| <a name="input_key_vault_resource_group_name"></a> [key\_vault\_resource\_group\_name](#input\_key\_vault\_resource\_group\_name) | Resource group containing the existing Key Vault. | `string` | `"dvopla-d-itn-sec-rg"` | no |
| <a name="input_location"></a> [location](#input\_location) | Azure region for regional resources. | `string` | `"italynorth"` | no |
| <a name="input_location_short"></a> [location\_short](#input\_location\_short) | Short Azure region name used in resource names. | `string` | `"itn"` | no |
| <a name="input_manage_app_gateway_dns"></a> [manage\_app\_gateway\_dns](#input\_manage\_app\_gateway\_dns) | Manage the public DNS A record for the Application Gateway hostname. Keep false when reusing api.devopslab.pagopa.it while src/core owns that record. | `bool` | `false` | no |
| <a name="input_mock_container_image"></a> [mock\_container\_image](#input\_mock\_container\_image) | Image used by the mock application backends. | `string` | `"pagopa/devops-app-status:v2.1.0"` | no |
| <a name="input_mock_container_port"></a> [mock\_container\_port](#input\_mock\_container\_port) | Listening port exposed by the mock application container. | `number` | `8080` | no |
| <a name="input_mock_container_registry_url"></a> [mock\_container\_registry\_url](#input\_mock\_container\_registry\_url) | Registry URL for the mock container image. | `string` | `"https://ghcr.io"` | no |
| <a name="input_prefix"></a> [prefix](#input\_prefix) | Resource naming prefix. | `string` | `"dvopla"` | no |
| <a name="input_tags"></a> [tags](#input\_tags) | Additional tags merged with the common resource tags. | `map(string)` | `{}` | no |
| <a name="input_vnet_address_space"></a> [vnet\_address\_space](#input\_vnet\_address\_space) | Address space for the App Gateway virtual network. | `list(string)` | <pre>[<br/>  "10.70.0.0/16"<br/>]</pre> | no |

## Outputs

| Name | Description |
|------|-------------|
| <a name="output_apim_endpoints"></a> [apim\_endpoints](#output\_apim\_endpoints) | API Management gateway, custom domain, and mock health endpoint. |
| <a name="output_app_gateway_endpoints"></a> [app\_gateway\_endpoints](#output\_app\_gateway\_endpoints) | Application Gateway HTTPS endpoint and active TLS mode, when Application Gateway is enabled. |
| <a name="output_app_gateway_public_ip"></a> [app\_gateway\_public\_ip](#output\_app\_gateway\_public\_ip) | Application Gateway public IPv4 address, when Application Gateway is enabled. |
| <a name="output_app_service_endpoints"></a> [app\_service\_endpoints](#output\_app\_service\_endpoints) | App Service native hostname, optional custom domain, and health endpoint. |
| <a name="output_container_app_endpoints"></a> [container\_app\_endpoints](#output\_container\_app\_endpoints) | Container Apps native hostname, optional custom domain, and health endpoint. |
| <a name="output_enabled_products"></a> [enabled\_products](#output\_enabled\_products) | Names of products enabled by the current configuration. |
| <a name="output_eventhub_hostname"></a> [eventhub\_hostname](#output\_eventhub\_hostname) | Event Hubs namespace hostname, when Event Hubs is enabled. |
| <a name="output_front_door_endpoints"></a> [front\_door\_endpoints](#output\_front\_door\_endpoints) | Front Door native and custom-domain endpoints, when Front Door is enabled. |
| <a name="output_key_vault_uri"></a> [key\_vault\_uri](#output\_key\_vault\_uri) | URI of the shared Key Vault used for service certificates. |
| <a name="output_resource_group_name"></a> [resource\_group\_name](#output\_resource\_group\_name) | Resource group containing the RSA migration proof of concept resources. |
| <a name="output_servicebus_hostname"></a> [servicebus\_hostname](#output\_servicebus\_hostname) | Service Bus namespace hostname, when Service Bus is enabled. |
| <a name="output_static_website_host"></a> [static\_website\_host](#output\_static\_website\_host) | Primary static website hostname, when the shared static storage account is enabled. |
| <a name="output_storage_public_blob_endpoint"></a> [storage\_public\_blob\_endpoint](#output\_storage\_public\_blob\_endpoint) | Blob service endpoint for the private probe container in the public-network-enabled account. |
<!-- END_TF_DOCS -->