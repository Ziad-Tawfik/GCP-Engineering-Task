terraform {
  required_version = ">= 1.17.3, < 2"
  backend "gcs" {}
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "~> 8.12.0"
    }
  }
}

provider "google" {
  project = var.project
  region  = var.region
}

resource "google_project_service" "api" {
  for_each           = toset(["artifactregistry", "run", "firestore", "iam", "cloudresourcemanager"])
  service            = "${each.key}.googleapis.com"
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = "hello"
  format        = "DOCKER"
  depends_on    = [google_project_service.api]
}

resource "google_firestore_database" "db" {
  name                    = "hello-db"
  location_id             = var.region
  type                    = "FIRESTORE_NATIVE"
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  deletion_policy         = "DELETE"
  depends_on              = [google_project_service.api]
}

resource "google_firestore_document" "home" {
  database    = google_firestore_database.db.name
  collection  = "messages"
  document_id = "home"
  fields      = jsonencode({ text = { stringValue = "Hello world" } })
}

resource "google_service_account" "runtime" {
  account_id = "hello-runtime"
  depends_on = [google_project_service.api]
}

resource "google_project_iam_custom_role" "reader" {
  role_id     = "helloMessageReader"
  title       = "Hello document reader"
  permissions = ["datastore.entities.get"]
  depends_on  = [google_project_service.api]
}

resource "google_project_iam_member" "read" {
  project = var.project
  role    = google_project_iam_custom_role.reader.name
  member  = "serviceAccount:${google_service_account.runtime.email}"
  condition {
    title      = "Hello database only"
    expression = "resource.name == 'projects/${var.project}/databases/${google_firestore_database.db.name}'"
  }
}

resource "google_cloud_run_v2_service" "web" {
  name                = "hello"
  location            = var.region
  deletion_protection = false
  template {
    service_account                  = google_service_account.runtime.email
    timeout                          = "15s"
    max_instance_request_concurrency = 8
    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }
    containers {
      image = var.image
      startup_probe {
        timeout_seconds   = 2
        period_seconds    = 5
        failure_threshold = 12
        http_get {
          path = "/healthz"
          port = 8080
        }
      }
      env {
        name  = "FIRESTORE_DB"
        value = google_firestore_database.db.name
      }
      env {
        name  = "PROJECT_ID"
        value = var.project
      }
    }
  }
  lifecycle {
    precondition {
      condition     = can(regex("^${var.region}-docker[.]pkg[.]dev/${var.project}/hello/web@sha256:[a-f0-9]{64}$", var.image))
      error_message = "Use the installer to supply a digest from this project's repository."
    }
  }
  depends_on = [google_project_iam_member.read, google_firestore_document.home, google_artifact_registry_repository.images]
}

resource "google_cloud_run_v2_service_iam_member" "tester" {
  location = var.region
  name     = google_cloud_run_v2_service.web.name
  role     = "roles/run.invoker"
  member   = var.invoker
}
