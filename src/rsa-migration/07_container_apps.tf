resource "azurerm_log_analytics_workspace" "aca" {
  count = var.enable_container_apps ? 1 : 0

  name                = "${local.project}-aca-law"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = local.tags
}

resource "azurerm_user_assigned_identity" "aca" {
  count = local.enable_container_apps_custom_domain ? 1 : 0

  name                = "${local.project}-aca-id"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

resource "azurerm_key_vault_access_policy" "aca" {
  count = local.enable_container_apps_custom_domain ? 1 : 0

  key_vault_id            = data.azurerm_key_vault.core.id
  tenant_id               = data.azurerm_client_config.current.tenant_id
  object_id               = azurerm_user_assigned_identity.aca[0].principal_id
  secret_permissions      = ["Get"]
  certificate_permissions = ["Get"]
}

resource "azurerm_container_app_environment" "this" {
  count = var.enable_container_apps ? 1 : 0

  name                       = "${local.project}-cae"
  location                   = var.location
  resource_group_name        = azurerm_resource_group.this.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.aca[0].id
  tags                       = local.tags

  dynamic "identity" {
    for_each = local.enable_container_apps_custom_domain ? [1] : []

    content {
      type         = "UserAssigned"
      identity_ids = [azurerm_user_assigned_identity.aca[0].id]
    }
  }

  depends_on = [azurerm_key_vault_access_policy.aca]
}

resource "azurerm_container_app" "this" {
  count = var.enable_container_apps ? 1 : 0

  name                         = "${local.project}-aca"
  container_app_environment_id = azurerm_container_app_environment.this[0].id
  resource_group_name          = azurerm_resource_group.this.name
  revision_mode                = "Single"
  tags                         = local.tags

  template {
    min_replicas = 0
    max_replicas = 1

    container {
      name   = "devops-app-status"
      image  = "${trimprefix(var.mock_container_registry_url, "https://")}/${var.mock_container_image}"
      cpu    = 0.25
      memory = "0.5Gi"

      liveness_probe {
        transport = "HTTP"
        port      = var.mock_container_port
        path      = "/health"
      }

      readiness_probe {
        transport = "HTTP"
        port      = var.mock_container_port
        path      = "/health"
      }
    }
  }

  ingress {
    external_enabled = true
    target_port      = var.mock_container_port
    transport        = "auto"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }
}

resource "azurerm_container_app_environment_certificate" "aca" {
  count = local.enable_container_apps_custom_domain ? 1 : 0

  name                         = "${local.project}-aca-cert"
  container_app_environment_id = azurerm_container_app_environment.this[0].id

  certificate_key_vault {
    identity            = azurerm_user_assigned_identity.aca[0].id
    key_vault_secret_id = data.azurerm_key_vault_certificate.aca[0].versionless_secret_id
  }

  depends_on = [azurerm_key_vault_access_policy.aca]
}

resource "azurerm_dns_cname_record" "aca" {
  count = local.enable_container_apps_custom_domain ? 1 : 0

  name                = local.aca_dns_record_name
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = data.azurerm_dns_zone.public.resource_group_name
  ttl                 = 300
  record              = azurerm_container_app.this[0].ingress[0].fqdn
}

resource "azurerm_dns_txt_record" "aca_verification" {
  count = local.enable_container_apps_custom_domain ? 1 : 0

  name                = local.aca_asuid_record
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = data.azurerm_dns_zone.public.resource_group_name
  ttl                 = 300

  record {
    value = azurerm_container_app_environment.this[0].custom_domain_verification_id
  }
}

resource "azurerm_container_app_custom_domain" "aca" {
  count = local.enable_container_apps_custom_domain ? 1 : 0

  name                                     = var.hostnames.aca
  container_app_id                         = azurerm_container_app.this[0].id
  container_app_environment_certificate_id = azurerm_container_app_environment_certificate.aca[0].id
  certificate_binding_type                 = "SniEnabled"
  depends_on = [
    azurerm_dns_cname_record.aca,
    azurerm_dns_txt_record.aca_verification,
  ]
}
