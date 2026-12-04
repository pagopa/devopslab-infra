resource "azurerm_public_ip" "app_gateway" {
  count = var.enable_app_gateway ? 1 : 0

  name                = "${local.project}-agw-pip"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  allocation_method   = "Static"
  sku                 = "Standard"
  tags                = local.tags
}

resource "azurerm_user_assigned_identity" "app_gateway" {
  count = var.enable_app_gateway ? 1 : 0

  name                = "${local.project}-agw-uai"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  tags                = local.tags
}

resource "azurerm_key_vault_access_policy" "app_gateway" {
  count = var.enable_app_gateway ? 1 : 0

  key_vault_id       = data.azurerm_key_vault.core.id
  tenant_id          = data.azurerm_client_config.current.tenant_id
  object_id          = azurerm_user_assigned_identity.app_gateway[0].principal_id
  secret_permissions = ["Get"]
  certificate_permissions = [
    "Get",
  ]
}

resource "azurerm_dns_a_record" "coexist" {
  count = var.enable_app_gateway ? 1 : 0

  name                = "coexist.${var.domain}"
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = var.dns_zone_resource_group_name
  ttl                 = 300
  records             = [azurerm_public_ip.app_gateway[0].ip_address]
}

resource "azurerm_dns_a_record" "tls13" {
  count = var.enable_app_gateway ? 1 : 0

  name                = "tls13.${var.domain}"
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = var.dns_zone_resource_group_name
  ttl                 = 300
  records             = [azurerm_public_ip.app_gateway[0].ip_address]
}

resource "azurerm_application_gateway" "this" {
  count = var.enable_app_gateway ? 1 : 0

  name                = "${local.project}-agw"
  resource_group_name = azurerm_resource_group.this.name
  location            = var.location
  tags                = local.tags

  sku {
    name     = "Standard_v2"
    tier     = "Standard_v2"
    capacity = 1
  }

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.app_gateway[0].id]
  }

  gateway_ip_configuration {
    name      = "gateway-ip-configuration"
    subnet_id = azurerm_subnet.app_gateway[0].id
  }

  frontend_port {
    name = "frontend-https"
    port = 443
  }

  frontend_ip_configuration {
    name                 = "frontend-public"
    public_ip_address_id = azurerm_public_ip.app_gateway[0].id
  }

  backend_address_pool {
    name  = "static-pool"
    fqdns = [azurerm_storage_account.static[0].primary_web_host]
  }

  dynamic "backend_address_pool" {
    for_each = var.enable_apim ? [1] : []

    content {
      name  = "apim-pool"
      fqdns = [trimsuffix(trimprefix(azurerm_api_management.this[0].gateway_url, "https://"), "/")]
    }
  }

  dynamic "backend_address_pool" {
    for_each = var.enable_app_service ? [1] : []

    content {
      name  = "app-pool"
      fqdns = [azurerm_linux_web_app.this[0].default_hostname]
    }
  }

  dynamic "backend_address_pool" {
    for_each = var.enable_container_apps ? [1] : []

    content {
      name  = "aca-pool"
      fqdns = [azurerm_container_app.this[0].ingress[0].fqdn]
    }
  }

  backend_http_settings {
    name                                = "static-https"
    cookie_based_affinity               = "Disabled"
    path                                = "/"
    port                                = 443
    protocol                            = "Https"
    request_timeout                     = 30
    pick_host_name_from_backend_address = true
    probe_name                          = "probe-static"
  }

  dynamic "backend_http_settings" {
    for_each = var.enable_apim ? [1] : []

    content {
      name                                = "apim-https"
      cookie_based_affinity               = "Disabled"
      port                                = 443
      protocol                            = "Https"
      request_timeout                     = 30
      pick_host_name_from_backend_address = true
      probe_name                          = "probe-apim"
    }
  }

  dynamic "backend_http_settings" {
    for_each = var.enable_app_service ? [1] : []

    content {
      name                                = "app-https"
      cookie_based_affinity               = "Disabled"
      path                                = "/"
      port                                = 443
      protocol                            = "Https"
      request_timeout                     = 30
      pick_host_name_from_backend_address = true
      probe_name                          = "probe-app"
    }
  }

  dynamic "backend_http_settings" {
    for_each = var.enable_container_apps ? [1] : []

    content {
      name                                = "aca-https"
      cookie_based_affinity               = "Disabled"
      path                                = "/"
      port                                = 443
      protocol                            = "Https"
      request_timeout                     = 30
      pick_host_name_from_backend_address = true
      probe_name                          = "probe-aca"
    }
  }

  probe {
    name                                      = "probe-static"
    protocol                                  = "Https"
    path                                      = "/"
    interval                                  = 30
    timeout                                   = 30
    unhealthy_threshold                       = 3
    pick_host_name_from_backend_http_settings = true
  }

  dynamic "probe" {
    for_each = var.enable_apim ? [1] : []

    content {
      name                                      = "probe-apim"
      protocol                                  = "Https"
      path                                      = "/api/health"
      interval                                  = 30
      timeout                                   = 30
      unhealthy_threshold                       = 3
      pick_host_name_from_backend_http_settings = true
    }
  }

  dynamic "probe" {
    for_each = var.enable_app_service ? [1] : []

    content {
      name                                      = "probe-app"
      protocol                                  = "Https"
      path                                      = "/health"
      interval                                  = 30
      timeout                                   = 30
      unhealthy_threshold                       = 3
      pick_host_name_from_backend_http_settings = true
    }
  }

  dynamic "probe" {
    for_each = var.enable_container_apps ? [1] : []

    content {
      name                                      = "probe-aca"
      protocol                                  = "Https"
      path                                      = "/health"
      interval                                  = 30
      timeout                                   = 30
      unhealthy_threshold                       = 3
      pick_host_name_from_backend_http_settings = true
    }
  }

  ssl_certificate {
    name                = "coexist"
    key_vault_secret_id = data.azurerm_key_vault_certificate.coexist[0].versionless_secret_id
  }

  ssl_certificate {
    name                = "tls13"
    key_vault_secret_id = data.azurerm_key_vault_certificate.tls13[0].versionless_secret_id
  }

  ssl_profile {
    name = "ssl-coexist"

    ssl_policy {
      policy_type = "Predefined"
      policy_name = "AppGwSslPolicy20220101S"
    }
  }

  ssl_profile {
    name = "ssl-tls13"

    ssl_policy {
      policy_type          = "CustomV2"
      min_protocol_version = "TLSv1_3"
    }
  }

  http_listener {
    name                           = "listener-coexist"
    frontend_ip_configuration_name = "frontend-public"
    frontend_port_name             = "frontend-https"
    protocol                       = "Https"
    host_name                      = local.hostnames.coexist
    require_sni                    = true
    ssl_certificate_name           = "coexist"
    ssl_profile_name               = "ssl-coexist"
  }

  http_listener {
    name                           = "listener-tls13"
    frontend_ip_configuration_name = "frontend-public"
    frontend_port_name             = "frontend-https"
    protocol                       = "Https"
    host_name                      = local.hostnames.tls13
    require_sni                    = true
    ssl_certificate_name           = "tls13"
    ssl_profile_name               = "ssl-tls13"
  }

  url_path_map {
    name                               = "poc-path-map"
    default_backend_address_pool_name  = "static-pool"
    default_backend_http_settings_name = "static-https"

    path_rule {
      name                       = "static"
      paths                      = ["/static", "/static/*"]
      backend_address_pool_name  = "static-pool"
      backend_http_settings_name = "static-https"
    }

    dynamic "path_rule" {
      for_each = var.enable_apim ? [1] : []

      content {
        name                       = "apim"
        paths                      = ["/api", "/api/*"]
        backend_address_pool_name  = "apim-pool"
        backend_http_settings_name = "apim-https"
      }
    }

    dynamic "path_rule" {
      for_each = var.enable_app_service ? [1] : []

      content {
        name                       = "app-service"
        paths                      = ["/app", "/app/*"]
        backend_address_pool_name  = "app-pool"
        backend_http_settings_name = "app-https"
      }
    }

    dynamic "path_rule" {
      for_each = var.enable_container_apps ? [1] : []

      content {
        name                       = "container-apps"
        paths                      = ["/aca", "/aca/*"]
        backend_address_pool_name  = "aca-pool"
        backend_http_settings_name = "aca-https"
      }
    }
  }

  request_routing_rule {
    name               = "rule-coexist"
    priority           = 100
    rule_type          = "PathBasedRouting"
    http_listener_name = "listener-coexist"
    url_path_map_name  = "poc-path-map"
  }

  request_routing_rule {
    name               = "rule-tls13"
    priority           = 200
    rule_type          = "PathBasedRouting"
    http_listener_name = "listener-tls13"
    url_path_map_name  = "poc-path-map"
  }

  depends_on = [azurerm_key_vault_access_policy.app_gateway]
}
