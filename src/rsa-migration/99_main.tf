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

  app_gateway_rsa_gcm_ciphers = [
    "TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256",
    "TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384",
  ]

  app_gateway_ssl_policies = {
    legacy_custom = {
      policy_type          = "Custom"
      policy_name          = null
      min_protocol_version = "TLSv1_2"
      cipher_suites        = local.app_gateway_rsa_gcm_ciphers
    }
    custom_v2 = {
      policy_type          = "CustomV2"
      policy_name          = null
      min_protocol_version = "TLSv1_2"
      cipher_suites        = local.app_gateway_rsa_gcm_ciphers
    }
    mixed = {
      policy_type          = "Predefined"
      policy_name          = "AppGwSslPolicy20220101S"
      min_protocol_version = null
      cipher_suites        = null
    }
    tls13 = {
      policy_type          = "CustomV2"
      policy_name          = null
      min_protocol_version = "TLSv1_3"
      cipher_suites        = null
    }
  }

  app_gateway_ssl_policy = local.app_gateway_ssl_policies[var.app_gateway_tls_mode]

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
