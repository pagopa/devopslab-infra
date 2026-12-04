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
  description = "Key Vault certificate names for each hostname; values may be reused for a wildcard certificate."
  type = object({
    coexist = string
    tls13   = string
    cdn     = string
    apim    = string
    app     = string
    aca     = string
  })
  default = {
    coexist = "coexist-rsa-devopslab-pagopa-it"
    tls13   = "tls13-rsa-devopslab-pagopa-it"
    cdn     = "cdn-rsa-devopslab-pagopa-it"
    apim    = "apim-rsa-devopslab-pagopa-it"
    app     = "app-rsa-devopslab-pagopa-it"
    aca     = "aca-rsa-devopslab-pagopa-it"
  }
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
