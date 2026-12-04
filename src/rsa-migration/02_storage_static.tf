resource "azurerm_storage_account" "static" {
  count = local.enable_storage_static ? 1 : 0

  name                            = "${local.project_compact}stweb"
  resource_group_name             = azurerm_resource_group.this.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  allow_nested_items_to_be_public = false
  public_network_access_enabled   = true
  tags                            = local.tags
}

resource "azurerm_storage_account_static_website" "static" {
  count = local.enable_storage_static ? 1 : 0

  storage_account_id = azurerm_storage_account.static[0].id
  index_document     = "index.html"
  error_404_document = "index.html"
}

resource "azurerm_storage_blob" "index" {
  count = local.enable_storage_static ? 1 : 0

  name                   = "index.html"
  storage_account_name   = azurerm_storage_account.static[0].name
  storage_container_name = "$web"
  type                   = "Block"
  content_type           = "text/html"
  source_content         = "<!doctype html><html><body><h1>RSA Migration TLS 1.3 PoC - Static Origin OK</h1></body></html>"

  depends_on = [azurerm_storage_account_static_website.static]
}
