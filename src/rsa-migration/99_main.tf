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
  enable_storage_static = var.enable_app_gateway || var.enable_front_door

  enable_app_service_custom_domain    = var.enable_app_service && var.certificates.app != null && var.hostnames.app != null
  enable_container_apps_custom_domain = var.enable_container_apps && var.certificates.aca != null && var.hostnames.aca != null

  app_gateway_dns_record_name = var.hostnames.app_gateway == var.dns_zone_name ? "@" : trimsuffix(var.hostnames.app_gateway, ".${var.dns_zone_name}")

  cdn_is_apex             = var.hostnames.cdn == var.dns_zone_name
  cdn_dns_record_name     = local.cdn_is_apex ? "@" : trimsuffix(var.hostnames.cdn, ".${var.dns_zone_name}")
  cdn_dnsauth_record_name = local.cdn_is_apex ? "_dnsauth" : "_dnsauth.${local.cdn_dns_record_name}"

  apim_dns_record_name = var.hostnames.apim == var.dns_zone_name ? "@" : trimsuffix(var.hostnames.apim, ".${var.dns_zone_name}")

  app_is_apex         = local.enable_app_service_custom_domain ? var.hostnames.app == var.dns_zone_name : false
  app_dns_record_name = local.enable_app_service_custom_domain ? (local.app_is_apex ? "@" : trimsuffix(var.hostnames.app, ".${var.dns_zone_name}")) : null
  app_asuid_record    = local.enable_app_service_custom_domain ? (local.app_is_apex ? "asuid" : "asuid.${local.app_dns_record_name}") : null
  aca_is_apex         = local.enable_container_apps_custom_domain ? var.hostnames.aca == var.dns_zone_name : false
  aca_dns_record_name = local.enable_container_apps_custom_domain ? (local.aca_is_apex ? "@" : trimsuffix(var.hostnames.aca, ".${var.dns_zone_name}")) : null
  aca_asuid_record    = local.enable_container_apps_custom_domain ? (local.aca_is_apex ? "asuid" : "asuid.${local.aca_dns_record_name}") : null

  tags = merge({
    Environment = var.env
    Domain      = var.domain
    ManagedBy   = "Terraform"
    Source      = "pagopa/devopslab-infra/src/rsa-migration"
  }, var.tags)
}
