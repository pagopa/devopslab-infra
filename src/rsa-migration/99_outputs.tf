output "enabled_products" {
  description = "Names of products enabled by the current configuration."
  value = compact([
    var.enable_app_gateway ? "app_gateway" : "",
    var.enable_front_door ? "front_door" : "",
    var.enable_apim ? "apim" : "",
    var.enable_app_service ? "app_service" : "",
    var.enable_container_apps ? "container_apps" : "",
    var.enable_storage_public ? "storage_public" : "",
    var.enable_eventhub ? "eventhub" : "",
    var.enable_servicebus ? "servicebus" : "",
  ])
}

output "resource_group_name" {
  description = "Resource group containing the RSA migration proof of concept resources."
  value       = azurerm_resource_group.this.name
}

output "static_website_host" {
  description = "Primary static website hostname, when the shared static storage account is enabled."
  value       = local.enable_storage_static ? azurerm_storage_account.static[0].primary_web_host : null
}

output "app_gateway_public_ip" {
  description = "Application Gateway public IPv4 address, when Application Gateway is enabled."
  value       = var.enable_app_gateway ? azurerm_public_ip.app_gateway[0].ip_address : null
}

output "app_gateway_endpoints" {
  description = "Application Gateway HTTPS endpoint and active TLS mode, when Application Gateway is enabled."
  value = var.enable_app_gateway ? {
    endpoint = "https://${var.hostnames.app_gateway}"
    tls_mode = var.app_gateway_tls_mode
  } : null
}

output "front_door_endpoints" {
  description = "Front Door native and custom-domain endpoints, when Front Door is enabled."
  value = var.enable_front_door ? {
    endpoint    = "https://${azurerm_cdn_frontdoor_endpoint.this[0].host_name}"
    custom_host = "https://${var.hostnames.cdn}"
  } : null
}

output "apim_endpoints" {
  description = "API Management gateway, custom domain, and mock health endpoint."
  value = var.enable_apim ? {
    gateway      = azurerm_api_management.this[0].gateway_url
    custom_host  = "https://${var.hostnames.apim}"
    health_check = "https://${var.hostnames.apim}/api/health"
  } : null
}

output "app_service_endpoints" {
  description = "App Service native hostname, optional custom domain, and health endpoint."
  value = var.enable_app_service ? {
    native       = "https://${azurerm_linux_web_app.this[0].default_hostname}"
    custom_host  = local.enable_app_service_custom_domain ? "https://${var.hostnames.app}" : null
    health_check = "https://${local.enable_app_service_custom_domain ? var.hostnames.app : azurerm_linux_web_app.this[0].default_hostname}/health"
  } : null
}

output "container_app_endpoints" {
  description = "Container Apps native hostname, optional custom domain, and health endpoint."
  value = var.enable_container_apps ? {
    native       = "https://${azurerm_container_app.this[0].ingress[0].fqdn}"
    custom_host  = local.enable_container_apps_custom_domain ? "https://${var.hostnames.aca}" : null
    health_check = "https://${local.enable_container_apps_custom_domain ? var.hostnames.aca : azurerm_container_app.this[0].ingress[0].fqdn}/health"
  } : null
}

output "storage_public_blob_endpoint" {
  description = "Blob service endpoint for the private probe container in the public-network-enabled account."
  value       = var.enable_storage_public ? azurerm_storage_account.public[0].primary_blob_endpoint : null
}

output "eventhub_hostname" {
  description = "Event Hubs namespace hostname, when Event Hubs is enabled."
  value       = var.enable_eventhub ? "${azurerm_eventhub_namespace.this[0].name}.servicebus.windows.net" : null
}

output "servicebus_hostname" {
  description = "Service Bus namespace hostname, when Service Bus is enabled."
  value       = var.enable_servicebus ? "${azurerm_servicebus_namespace.this[0].name}.servicebus.windows.net" : null
}

output "key_vault_uri" {
  description = "URI of the shared Key Vault used for service certificates."
  value       = data.azurerm_key_vault.core.vault_uri
}
