terraform {
  required_version = ">= 1.9.0"

  backend "azurerm" {}

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.81.0"
    }
  }
}

provider "azurerm" {
  features {}
}

locals {
  project               = "${var.prefix}-${var.env_short}-${var.location_short}-${var.domain}"
  project_compact       = lower("${var.prefix}${var.env_short}${var.location_short}${var.domain}")
  domain_fqdn           = "${var.domain}.${var.dns_zone_name}"
  enable_storage_static = var.enable_app_gateway || var.enable_front_door

  hostnames = {
    coexist = "coexist.${local.domain_fqdn}"
    tls13   = "tls13.${local.domain_fqdn}"
    cdn     = "cdn.${local.domain_fqdn}"
    apim    = "apim.${local.domain_fqdn}"
    app     = "app.${local.domain_fqdn}"
    aca     = "aca.${local.domain_fqdn}"
  }

  tags = merge({
    Environment = var.env
    Domain      = var.domain
    ManagedBy   = "Terraform"
    Source      = "pagopa/devopslab-infra/src/rsa-migration"
  }, var.tags)
}
