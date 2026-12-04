resource "azurerm_storage_account" "public" {
  count = var.enable_storage_public ? 1 : 0

  name                            = "${local.project_compact}stpub"
  location                        = var.location
  resource_group_name             = azurerm_resource_group.this.name
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  public_network_access_enabled   = true
  tags                            = local.tags
}

resource "azurerm_storage_container" "public_probe" {
  count = var.enable_storage_public ? 1 : 0

  name                  = "probe"
  storage_account_id    = azurerm_storage_account.public[0].id
  container_access_type = "private"
}
