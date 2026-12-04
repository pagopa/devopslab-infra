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

# Point multiple keys to the same certificate name to reuse a wildcard certificate.
certificates = {
  coexist = "coexist-rsa-devopslab-pagopa-it"
  tls13   = "tls13-rsa-devopslab-pagopa-it"
  cdn     = "cdn-rsa-devopslab-pagopa-it"
  apim    = "apim-rsa-devopslab-pagopa-it"
  app     = "app-rsa-devopslab-pagopa-it"
  aca     = "aca-rsa-devopslab-pagopa-it"
}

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
