data "azurerm_client_config" "current" {}

data "azurerm_key_vault" "core" {
  name                = var.key_vault_name
  resource_group_name = var.key_vault_resource_group_name
}

data "azurerm_dns_zone" "public" {
  name                = var.dns_zone_name
  resource_group_name = var.dns_zone_resource_group_name
}

data "azurerm_key_vault_certificate" "app_gateway" {
  count        = var.enable_app_gateway ? 1 : 0
  name         = var.certificates.app_gateway
  key_vault_id = data.azurerm_key_vault.core.id
}

data "azurerm_key_vault_certificate" "cdn" {
  count        = var.enable_front_door ? 1 : 0
  name         = var.certificates.cdn
  key_vault_id = data.azurerm_key_vault.core.id
}

data "azurerm_key_vault_certificate" "apim" {
  count        = var.enable_apim ? 1 : 0
  name         = var.certificates.apim
  key_vault_id = data.azurerm_key_vault.core.id
}

data "azurerm_key_vault_certificate" "app" {
  count        = local.enable_app_service_custom_domain ? 1 : 0
  name         = var.certificates.app
  key_vault_id = data.azurerm_key_vault.core.id
}

data "azurerm_key_vault_certificate" "aca" {
  count        = local.enable_container_apps_custom_domain ? 1 : 0
  name         = var.certificates.aca
  key_vault_id = data.azurerm_key_vault.core.id
}
