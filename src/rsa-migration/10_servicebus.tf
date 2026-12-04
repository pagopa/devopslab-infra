resource "azurerm_servicebus_namespace" "this" {
  count = var.enable_servicebus ? 1 : 0

  name                = "${local.project}-sbns"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  sku                 = "Basic"
  # AzureRM 4.81.0 rejects 1.3 for Service Bus minimum TLS.
  minimum_tls_version = "1.2"
  tags                = local.tags
}

resource "azurerm_servicebus_queue" "probe" {
  count = var.enable_servicebus ? 1 : 0

  name         = "tls-probe"
  namespace_id = azurerm_servicebus_namespace.this[0].id
}
