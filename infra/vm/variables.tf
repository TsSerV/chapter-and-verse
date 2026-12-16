variable "region" {
  type    = string
  default = "eu-west-2"
}

variable "name" {
  type    = string
  default = "chapter-and-verse-vm"
}

variable "instance_type" {
  description = "An arm64 type. 4 GB holds k3s, Postgres and two API pods with the embedding model."
  type        = string
  default     = "t4g.medium"
}

variable "disk_gb" {
  type    = number
  default = 30
}

variable "k3s_version" {
  description = "A release from https://github.com/k3s-io/k3s/releases, pinned so a rebuild gives the same cluster."
  type        = string
  default     = "v1.37.3+k3s1"
}
