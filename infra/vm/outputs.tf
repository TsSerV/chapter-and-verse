output "shell" {
  description = "Opens a shell on the VM through Session Manager."
  value       = "aws ssm start-session --region ${var.region} --target ${aws_instance.vm.id}"
}
