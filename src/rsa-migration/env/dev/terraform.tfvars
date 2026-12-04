# Environment and naming
prefix         = "dvopla"
env            = "dev"
env_short      = "d"
domain         = "rsa"
location       = "italynorth"
location_short = "itn"

tags = {
  CreatedBy   = "Terraform"
  Environment = "dev"
  Owner       = "DevOps"
  Source      = "pagopa/devopslab-infra/src/rsa-migration"
}

# Existing Key Vault and public DNS zone
key_vault_name                = "dvopla-d-itn-core-kv"
key_vault_resource_group_name = "dvopla-d-itn-sec-rg"
dns_zone_name                 = "devopslab.pagopa.it"
dns_zone_resource_group_name  = "dvopla-d-itn-vnet-rg"

# Verified Microsoft first-party service principal object IDs
front_door_service_principal_object_id  = "f3b3f72f-4770-47a5-8c1e-aa298003be12"
app_service_service_principal_object_id = "bb319217-f6ab-45d9-833d-555ef1173316"

# Existing certificates in dvopla-d-itn-core-kv and their matching hostnames.
# App Service (app) and Container Apps (aca) stay null to test TLS 1.3 on native Azure HTTPS endpoints.
certificates = {
  app_gateway = "api-devopslab-pagopa-it"
  cdn         = "devopslab-pagopa-it"
  apim        = "api-internal-devopslab-pagopa-it"
  app         = null
  aca         = null
}

hostnames = {
  app_gateway = "api.devopslab.pagopa.it"
  cdn         = "devopslab.pagopa.it"
  apim        = "api.internal.devopslab.pagopa.it"
  app         = null
  aca         = null
}

# Application Gateway: single HTTPS listener in mixed TLS 1.2+1.3 mode ("mixed") or TLS 1.3-only ("tls13").
# Keep manage_app_gateway_dns = false while src/core owns the api.devopslab.pagopa.it A record.
app_gateway_tls_mode   = "mixed"
manage_app_gateway_dns = false

# Wave 1 (default: enabled)
enable_app_gateway = true
enable_front_door  = true

# Wave 2 (default: disabled)
enable_apim = false

# Wave 3 (default: disabled)
enable_app_service    = false
enable_container_apps = false

# Wave 4 (default: disabled)
enable_storage_public = false
enable_eventhub       = false
enable_servicebus     = false
