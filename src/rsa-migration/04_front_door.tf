resource "azurerm_key_vault_access_policy" "front_door" {
  count = var.enable_front_door ? 1 : 0

  key_vault_id       = data.azurerm_key_vault.core.id
  tenant_id          = data.azurerm_client_config.current.tenant_id
  object_id          = var.front_door_service_principal_object_id
  secret_permissions = ["Get"]
  certificate_permissions = [
    "Get",
  ]
}

resource "azurerm_cdn_frontdoor_profile" "this" {
  count = var.enable_front_door ? 1 : 0

  name                = "${local.project}-afd"
  resource_group_name = azurerm_resource_group.this.name
  sku_name            = "Standard_AzureFrontDoor"
  tags                = local.tags
}

resource "azurerm_cdn_frontdoor_endpoint" "this" {
  count = var.enable_front_door ? 1 : 0

  name                     = "${local.project}-afd-ep"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[0].id
}

resource "azurerm_cdn_frontdoor_origin_group" "static" {
  count = var.enable_front_door ? 1 : 0

  name                     = "${local.project}-afd-static-og"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[0].id
  session_affinity_enabled = false

  health_probe {
    protocol            = "Https"
    path                = "/"
    request_type        = "GET"
    interval_in_seconds = 100
  }

  load_balancing {
    sample_size                        = 4
    successful_samples_required        = 3
    additional_latency_in_milliseconds = 50
  }
}

resource "azurerm_cdn_frontdoor_origin" "static" {
  count = var.enable_front_door ? 1 : 0

  name                           = "${local.project}-afd-static-origin"
  cdn_frontdoor_origin_group_id  = azurerm_cdn_frontdoor_origin_group.static[0].id
  enabled                        = true
  certificate_name_check_enabled = true
  host_name                      = azurerm_storage_account.static[0].primary_web_host
  origin_host_header             = azurerm_storage_account.static[0].primary_web_host
  http_port                      = 80
  https_port                     = 443
  priority                       = 1
  weight                         = 1000
}

resource "azurerm_cdn_frontdoor_secret" "cdn" {
  count = var.enable_front_door ? 1 : 0

  name                     = "${local.project}-afd-cdn-cert"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[0].id

  secret {
    customer_certificate {
      key_vault_certificate_id = data.azurerm_key_vault_certificate.cdn[0].versionless_id
    }
  }

  depends_on = [azurerm_key_vault_access_policy.front_door]
}

resource "azurerm_cdn_frontdoor_custom_domain" "cdn" {
  count = var.enable_front_door ? 1 : 0

  name                     = "${local.project}-cdn-domain"
  cdn_frontdoor_profile_id = azurerm_cdn_frontdoor_profile.this[0].id
  dns_zone_id              = data.azurerm_dns_zone.public.id
  host_name                = var.hostnames.cdn

  tls {
    certificate_type        = "CustomerCertificate"
    minimum_version         = "TLS12"
    cdn_frontdoor_secret_id = azurerm_cdn_frontdoor_secret.cdn[0].id

    # azurerm 4.81.0 only accepts TLS12 for minimum_version; TLS12_2023 enforces modern non-RSA TLS 1.2 ciphers and negotiates TLS 1.3.
    cipher_suite {
      type = "TLS12_2023"
    }
  }
}

resource "azurerm_dns_a_record" "cdn_apex" {
  count = var.enable_front_door && local.cdn_is_apex ? 1 : 0

  name                = "@"
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = var.dns_zone_resource_group_name
  ttl                 = 300
  target_resource_id  = azurerm_cdn_frontdoor_endpoint.this[0].id

  depends_on = [azurerm_cdn_frontdoor_route.static]
}

resource "azurerm_dns_cname_record" "cdn" {
  count = var.enable_front_door && !local.cdn_is_apex ? 1 : 0

  name                = local.cdn_dns_record_name
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = var.dns_zone_resource_group_name
  ttl                 = 300
  record              = azurerm_cdn_frontdoor_endpoint.this[0].host_name

  depends_on = [azurerm_cdn_frontdoor_route.static]
}

resource "azurerm_dns_txt_record" "cdn_validation" {
  count = var.enable_front_door ? 1 : 0

  name                = local.cdn_dnsauth_record_name
  zone_name           = data.azurerm_dns_zone.public.name
  resource_group_name = var.dns_zone_resource_group_name
  ttl                 = 300

  record {
    value = azurerm_cdn_frontdoor_custom_domain.cdn[0].validation_token
  }
}

resource "azurerm_cdn_frontdoor_route" "static" {
  count = var.enable_front_door ? 1 : 0

  name                          = "${local.project}-afd-static-route"
  cdn_frontdoor_endpoint_id     = azurerm_cdn_frontdoor_endpoint.this[0].id
  cdn_frontdoor_origin_group_id = azurerm_cdn_frontdoor_origin_group.static[0].id
  cdn_frontdoor_origin_ids      = [azurerm_cdn_frontdoor_origin.static[0].id]
  enabled                       = true
  https_redirect_enabled        = true
  forwarding_protocol           = "HttpsOnly"
  supported_protocols           = ["Http", "Https"]
  patterns_to_match             = ["/*"]
  cdn_frontdoor_custom_domain_ids = [
    azurerm_cdn_frontdoor_custom_domain.cdn[0].id,
  ]
  link_to_default_domain = true

  depends_on = [azurerm_dns_txt_record.cdn_validation]
}
