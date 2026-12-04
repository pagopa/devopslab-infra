resource "azurerm_user_assigned_identity" "apim" {
  count = var.enable_apim ? 1 : 0

  name                = "${local.project}-apim-id"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

resource "azurerm_key_vault_access_policy" "apim" {
  count = var.enable_apim ? 1 : 0

  key_vault_id            = data.azurerm_key_vault.core.id
  tenant_id               = data.azurerm_client_config.current.tenant_id
  object_id               = azurerm_user_assigned_identity.apim[0].principal_id
  secret_permissions      = ["Get"]
  certificate_permissions = ["Get"]
}

resource "azurerm_api_management" "this" {
  count = var.enable_apim ? 1 : 0

  name                = "${local.project}-apim"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  publisher_name      = var.apim_publisher_name
  publisher_email     = var.apim_publisher_email
  sku_name            = "Developer_1"
  tags                = local.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.apim[0].id]
  }

  security {
    frontend_ssl30_enabled                              = false
    frontend_tls10_enabled                              = false
    frontend_tls11_enabled                              = false
    backend_ssl30_enabled                               = false
    backend_tls10_enabled                               = false
    backend_tls11_enabled                               = false
    triple_des_ciphers_enabled                          = false
    tls_rsa_with_aes128_cbc_sha_ciphers_enabled         = false
    tls_rsa_with_aes128_cbc_sha256_ciphers_enabled      = false
    tls_rsa_with_aes128_gcm_sha256_ciphers_enabled      = false
    tls_rsa_with_aes256_cbc_sha_ciphers_enabled         = false
    tls_rsa_with_aes256_cbc_sha256_ciphers_enabled      = false
    tls_rsa_with_aes256_gcm_sha384_ciphers_enabled      = false
    tls_ecdhe_rsa_with_aes128_cbc_sha_ciphers_enabled   = false
    tls_ecdhe_rsa_with_aes256_cbc_sha_ciphers_enabled   = false
    tls_ecdhe_ecdsa_with_aes128_cbc_sha_ciphers_enabled = false
    tls_ecdhe_ecdsa_with_aes256_cbc_sha_ciphers_enabled = false
  }

  depends_on = [azurerm_key_vault_access_policy.apim]
}

resource "azurerm_dns_cname_record" "apim" {
  count = var.enable_apim ? 1 : 0

  name                = local.apim_dns_record_name
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = data.azurerm_dns_zone.public.resource_group_name
  ttl                 = 300
  record              = trimsuffix(trimprefix(azurerm_api_management.this[0].gateway_url, "https://"), "/")
}

resource "azurerm_api_management_custom_domain" "this" {
  count = var.enable_apim ? 1 : 0

  api_management_id = azurerm_api_management.this[0].id

  gateway {
    host_name                       = var.hostnames.apim
    key_vault_certificate_id        = data.azurerm_key_vault_certificate.apim[0].versionless_secret_id
    ssl_keyvault_identity_client_id = azurerm_user_assigned_identity.apim[0].client_id
    default_ssl_binding             = true
  }

  depends_on = [
    azurerm_dns_cname_record.apim,
    azurerm_key_vault_access_policy.apim,
  ]
}

resource "azurerm_api_management_api" "health" {
  count = var.enable_apim ? 1 : 0

  name                  = "tls-poc-health"
  api_management_name   = azurerm_api_management.this[0].name
  resource_group_name   = azurerm_resource_group.this.name
  revision              = "1"
  display_name          = "TLS PoC Health"
  path                  = "api"
  protocols             = ["https"]
  subscription_required = false
}

resource "azurerm_api_management_api_operation" "health_get" {
  count = var.enable_apim ? 1 : 0

  operation_id        = "get-health"
  api_name            = azurerm_api_management_api.health[0].name
  api_management_name = azurerm_api_management.this[0].name
  resource_group_name = azurerm_resource_group.this.name
  method              = "GET"
  url_template        = "/health"
  display_name        = "Health Check"
}

resource "azurerm_api_management_api_policy" "health_mock" {
  count = var.enable_apim ? 1 : 0

  api_name            = azurerm_api_management_api.health[0].name
  api_management_name = azurerm_api_management.this[0].name
  resource_group_name = azurerm_resource_group.this.name
  xml_content         = <<-XML
    <policies>
      <inbound>
        <return-response>
          <set-status code="200" reason="OK" />
          <set-header name="Content-Type" exists-action="override">
            <value>application/json</value>
          </set-header>
          <set-body>{"result":"ok","source":"apim-mock"}</set-body>
        </return-response>
      </inbound>
      <backend>
        <base />
      </backend>
      <outbound>
        <base />
      </outbound>
      <on-error>
        <base />
      </on-error>
    </policies>
  XML
}

resource "azurerm_api_management_api" "app_passthrough" {
  count = var.enable_apim && var.enable_app_service ? 1 : 0

  name                  = "tls-poc-app-passthrough"
  api_management_name   = azurerm_api_management.this[0].name
  resource_group_name   = azurerm_resource_group.this.name
  revision              = "1"
  display_name          = "TLS PoC App Service Passthrough"
  path                  = "api/app"
  protocols             = ["https"]
  subscription_required = false
  service_url           = "https://${azurerm_linux_web_app.this[0].default_hostname}"
}

resource "azurerm_api_management_api_operation" "app_passthrough_health" {
  count = var.enable_apim && var.enable_app_service ? 1 : 0

  operation_id        = "get-app-health"
  api_name            = azurerm_api_management_api.app_passthrough[0].name
  api_management_name = azurerm_api_management.this[0].name
  resource_group_name = azurerm_resource_group.this.name
  method              = "GET"
  url_template        = "/health"
  display_name        = "App Service Health Passthrough"
}
