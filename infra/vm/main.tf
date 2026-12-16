# One small VM that runs the service on k3s: a single node, no cluster fee, no SSH and
# no inbound port. Visitors reach it through a Cloudflare Tunnel that the VM opens.

data "aws_availability_zones" "available" {
  state = "available"
}

# The current Ubuntu 24.04 image for arm64, as Canonical publishes it.
data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
}

resource "aws_vpc" "this" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_hostnames = true

  tags = { Name = var.name }
}

resource "aws_internet_gateway" "this" {
  vpc_id = aws_vpc.this.id

  tags = { Name = var.name }
}

# A public subnet. One VM needs no NAT gateway.
resource "aws_subnet" "public" {
  vpc_id            = aws_vpc.this.id
  cidr_block        = "10.20.0.0/24"
  availability_zone = data.aws_availability_zones.available.names[0]

  tags = { Name = var.name }
}

resource "aws_route_table" "public" {
  vpc_id = aws_vpc.this.id

  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.this.id
  }

  tags = { Name = var.name }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# Nothing comes in: there is no ingress rule. The tunnel and Session Manager are
# connections that the VM opens itself.
resource "aws_security_group" "vm" {
  name        = var.name
  description = "No inbound traffic, outbound only"
  vpc_id      = aws_vpc.this.id

  tags = { Name = var.name }
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.vm.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# Empties the default group the VPC comes with. Its rules allow traffic otherwise.
resource "aws_default_security_group" "default" {
  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name}-default" }
}

# Shell access goes through Session Manager, so the VM needs no key and no open port.
resource "aws_iam_role" "vm" {
  name = var.name

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.vm.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "vm" {
  name = var.name
  role = aws_iam_role.vm.name
}

resource "aws_instance" "vm" {
  # insecure_value, as value is marked sensitive and would hide the image in a plan.
  ami                    = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.vm.id]
  iam_instance_profile   = aws_iam_instance_profile.vm.name

  # For outbound traffic only: images, the tunnel, Claude. The security group lets
  # nothing in, so the address can change on a stop and start.
  associate_public_ip_address = true

  # k3s as a single node, at a pinned version. Runs once, on the first boot.
  user_data = <<-EOT
    #!/bin/sh
    curl -sfL https://get.k3s.io | INSTALL_K3S_VERSION="${var.k3s_version}" sh -
  EOT

  metadata_options {
    # IMDSv2 only, and one hop, so a pod cannot read the VM's credentials.
    http_tokens                 = "required"
    http_put_response_hop_limit = 1
  }

  root_block_device {
    volume_type = "gp3"
    volume_size = var.disk_gb
    encrypted   = true
  }

  lifecycle {
    # A newer Ubuntu image must not replace a VM that holds the database.
    ignore_changes = [ami]
  }

  tags = { Name = var.name }
}
