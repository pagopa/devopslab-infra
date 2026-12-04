resource "azurerm_key_vault_access_policy" "app_service" {
  count = local.enable_app_service_custom_domain ? 1 : 0

  key_vault_id            = data.azurerm_key_vault.core.id
  tenant_id               = data.azurerm_client_config.current.tenant_id
  object_id               = var.app_service_service_principal_object_id
  secret_permissions      = ["Get"]
  certificate_permissions = ["Get"]
}

resource "azurerm_service_plan" "this" {
  count = var.enable_app_service ? 1 : 0

  name                = "${local.project}-asp"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  os_type             = "Linux"
  sku_name            = "B1"
  tags                = local.tags
}

resource "azurerm_linux_web_app" "this" {
  count = var.enable_app_service ? 1 : 0

  name                = "${local.project}-app"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  service_plan_id     = azurerm_service_plan.this[0].id
  https_only          = true
  app_settings = {
    WEBSITES_PORT                       = tostring(var.mock_container_port)
    WEBSITES_ENABLE_APP_SERVICE_STORAGE = "false"
  }
  tags = local.tags

  site_config {
    always_on                         = true
    minimum_tls_version               = "1.3"
    minimum_tls_cipher_suite          = "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256"
    scm_minimum_tls_version           = "1.3"
    health_check_path                 = "/health"
    health_check_eviction_time_in_min = 10

    application_stack {
      docker_image_name   = var.mock_container_image
      docker_registry_url = var.mock_container_registry_url
    }
  }
}

resource "azurerm_dns_cname_record" "app" {
  count = local.enable_app_service_custom_domain ? 1 : 0

  name                = local.app_dns_record_name
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = data.azurerm_dns_zone.public.resource_group_name
  ttl                 = 300
  record              = azurerm_linux_web_app.this[0].default_hostname
}

resource "azurerm_dns_txt_record" "app_verification" {
  count = local.enable_app_service_custom_domain ? 1 : 0

  name                = local.app_asuid_record
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = data.azurerm_dns_zone.public.resource_group_name
  ttl                 = 300

  record {
    value = azurerm_linux_web_app.this[0].custom_domain_verification_id
  }
}

resource "azurerm_app_service_certificate" "app" {
  count = local.enable_app_service_custom_domain ? 1 : 0

  name                = "${local.project}-app-cert"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  key_vault_secret_id = data.azurerm_key_vault_certificate.app[0].versionless_secret_id
  app_service_plan_id = azurerm_service_plan.this[0].id
  depends_on          = [azurerm_key_vault_access_policy.app_service]
}

resource "azurerm_app_service_custom_hostname_binding" "app" {
  count = local.enable_app_service_custom_domain ? 1 : 0

  hostname            = var.hostnames.app
  app_service_name    = azurerm_linux_web_app.this[0].name
  resource_group_name = azurerm_resource_group.this.name
  depends_on = [
    azurerm_dns_cname_record.app,
    azurerm_dns_txt_record.app_verification,
  ]
}

resource "azurerm_app_service_certificate_binding" "app" {
  count = local.enable_app_service_custom_domain ? 1 : 0

  hostname_binding_id = azurerm_app_service_custom_hostname_binding.app[0].id
  certificate_id      = azurerm_app_service_certificate.app[0].id
  ssl_state           = "SniEnabled"
}
