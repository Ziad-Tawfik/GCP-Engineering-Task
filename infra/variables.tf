variable "project" {
  description = "Google Cloud project ID for the deployment."
  type        = string
}

variable "region" {
  description = "Region shared by Cloud Run, Firestore and Artifact Registry."
  type        = string
}

variable "invoker" {
  description = "IAM user or group allowed to invoke the service."
  type        = string
  validation {
    condition     = can(regex("^(user|group):[^@ ]+@[^@ ]+$", var.invoker))
    error_message = "Specify one user or group email with its IAM prefix."
  }
}

variable "image" {
  description = "Container image pinned by digest, supplied after registry creation."
  type        = string
  default     = null
}
