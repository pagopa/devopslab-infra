resource "azurerm_eventhub_namespace" "this" {
  count = var.enable_eventhub ? 1 : 0

  name                = "${local.project}-evhns"
  location            = var.location
  resource_group_name = azurerm_resource_group.this.name
  sku                 = "Standard"
  capacity            = 1
  # AzureRM 4.81.0 only accepts 1.2 for Event Hubs minimum TLS.
  minimum_tls_version = "1.2"
  tags                = local.tags
}

resource "azurerm_eventhub" "probe" {
  count = var.enable_eventhub ? 1 : 0

  name              = "tls-probe"
  namespace_id      = azurerm_eventhub_namespace.this[0].id
  partition_count   = 1
  message_retention = 1
}
