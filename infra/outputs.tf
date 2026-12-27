output "url" {
  description = "Cloud Run service URL requiring authenticated access."
  value       = google_cloud_run_v2_service.web.uri
}
