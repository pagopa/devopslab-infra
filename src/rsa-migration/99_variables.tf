variable "prefix" {
  description = "Resource naming prefix."
  type        = string
  default     = "dvopla"
}

variable "env" {
  description = "Environment name."
  type        = string
  default     = "dev"
}

variable "env_short" {
  description = "Short environment name used in resource names."
  type        = string
  default     = "d"
}

variable "domain" {
  description = "PoC domain name used in resource names and public DNS records."
  type        = string
  default     = "rsa"
}

variable "location" {
  description = "Azure region for regional resources."
  type        = string
  default     = "italynorth"
}

variable "location_short" {
  description = "Short Azure region name used in resource names."
  type        = string
  default     = "itn"
}

variable "tags" {
  description = "Additional tags merged with the common resource tags."
  type        = map(string)
  default     = {}
}

variable "key_vault_name" {
  description = "Name of the existing Key Vault containing the PoC certificates."
  type        = string
  default     = "dvopla-d-itn-core-kv"
}

variable "key_vault_resource_group_name" {
  description = "Resource group containing the existing Key Vault."
  type        = string
  default     = "dvopla-d-itn-sec-rg"
}

variable "dns_zone_name" {
  description = "Name of the existing public DNS zone."
  type        = string
  default     = "devopslab.pagopa.it"
}

variable "dns_zone_resource_group_name" {
  description = "Resource group containing the existing public DNS zone."
  type        = string
  default     = "dvopla-d-itn-vnet-rg"
}

variable "front_door_service_principal_object_id" {
  description = "Microsoft Azure Front Door service principal object ID used for Key Vault certificate access."
  type        = string
  default     = "f3b3f72f-4770-47a5-8c1e-aa298003be12"
}

variable "app_service_service_principal_object_id" {
  description = "Microsoft Azure App Service service principal object ID used for Key Vault certificate access."
  type        = string
  default     = "bb319217-f6ab-45d9-833d-555ef1173316"
}

variable "vnet_address_space" {
  description = "Address space for the App Gateway virtual network."
  type        = list(string)
  default     = ["10.70.0.0/16"]
}

variable "app_gateway_subnet_prefixes" {
  description = "Address prefixes for the dedicated Application Gateway subnet."
  type        = list(string)
  default     = ["10.70.1.0/24"]
}

variable "mock_container_registry_url" {
  description = "Registry URL for the mock container image."
  type        = string
  default     = "https://ghcr.io"
}

variable "mock_container_image" {
  description = "Image used by the mock application backends."
  type        = string
  default     = "pagopa/devops-app-status:v2.1.0"
}

variable "mock_container_port" {
  description = "Listening port exposed by the mock application container."
  type        = number
  default     = 8080
}

variable "apim_publisher_name" {
  description = "Publisher name for the API Management service."
  type        = string
  default     = "PagoPA DevOpsLab"
}

variable "apim_publisher_email" {
  description = "Publisher email for the API Management service."
  type        = string
  default     = "cloud-strategy@pagopa.it"
}

variable "certificates" {
  description = "Key Vault certificate names for each custom-domain product. Set app or aca to null to use only native Azure HTTPS endpoints."
  type = object({
    app_gateway = string
    cdn         = string
    apim        = string
    app         = optional(string)
    aca         = optional(string)
  })
  default = {
    app_gateway = "api-devopslab-pagopa-it"
    cdn         = "devopslab-pagopa-it"
    apim        = "api-internal-devopslab-pagopa-it"
    app         = null
    aca         = null
  }
}

variable "hostnames" {
  description = "Custom hostnames matching the certificates stored in Key Vault. Set app or aca to null to skip custom domain configuration."
  type = object({
    app_gateway = string
    cdn         = string
    apim        = string
    app         = optional(string)
    aca         = optional(string)
  })
  default = {
    app_gateway = "api.devopslab.pagopa.it"
    cdn         = "devopslab.pagopa.it"
    apim        = "api.internal.devopslab.pagopa.it"
    app         = null
    aca         = null
  }
}

variable "app_gateway_tls_mode" {
  description = "TLS policy mode for the Application Gateway (applied to both gateway-level ssl_policy and ssl_profile): 'legacy_custom' (Custom TLSv1_2 + 2 RSA ECDHE-GCM ciphers, no TLS 1.3), 'custom_v2' (CustomV2 TLSv1_2 + 2 RSA ECDHE-GCM ciphers + automatic TLS 1.3), 'mixed' (Predefined AppGwSslPolicy20220101S: TLS 1.2 RSA/ECDSA + TLS 1.3), or 'tls13' (CustomV2 TLSv1_3-only)."
  type        = string
  default     = "mixed"

  validation {
    condition     = contains(["legacy_custom", "custom_v2", "mixed", "tls13"], var.app_gateway_tls_mode)
    error_message = "app_gateway_tls_mode must be one of \"legacy_custom\", \"custom_v2\", \"mixed\", or \"tls13\"."
  }
}

variable "manage_app_gateway_dns" {
  description = "Manage the public DNS A record for the Application Gateway hostname. Keep false when reusing api.devopslab.pagopa.it while src/core owns that record."
  type        = bool
  default     = false
}

# Wave 1: mandatory TLS comparison entry points.
variable "enable_app_gateway" {
  description = "Create the Wave 1 Application Gateway and its network dependencies."
  type        = bool
  default     = true
}

variable "enable_front_door" {
  description = "Create the Wave 1 Front Door endpoint and static origin."
  type        = bool
  default     = true
}

# Wave 2: optional API Management backend.
variable "enable_apim" {
  description = "Enable APIM routing through the Application Gateway."
  type        = bool
  default     = false
}

# Wave 3: optional application backends.
variable "enable_app_service" {
  description = "Enable App Service routing through the Application Gateway."
  type        = bool
  default     = false
}

variable "enable_container_apps" {
  description = "Enable Container Apps routing through the Application Gateway."
  type        = bool
  default     = false
}

# Wave 4: optional storage and messaging products.
variable "enable_storage_public" {
  description = "Enable the Wave 4 public storage product."
  type        = bool
  default     = false
}

variable "enable_eventhub" {
  description = "Enable the Wave 4 Event Hubs product."
  type        = bool
  default     = false
}

variable "enable_servicebus" {
  description = "Enable the Wave 4 Service Bus product."
  type        = bool
  default     = false
}
