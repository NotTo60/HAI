variable "aws_region" {
  description = "AWS region for all resources"
  type        = string
  default     = "us-east-1"
}

variable "availability_zone" {
  description = "Availability zone for resources"
  type        = string
  default     = "us-east-1a"
}

variable "vpc_cidr" {
  description = "CIDR block for VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "instance_type_linux" {
  description = "EC2 instance type for Linux"
  type        = string
  default     = "t3.micro"
}

variable "instance_type_windows" {
  description = "EC2 instance type for Windows"
  type        = string
  default     = "t3.micro"
}

variable "windows_password" {
  description = "Password for the Windows Administrator user. Set TF_VAR_windows_password. Do not commit a value."
  type        = string
  sensitive   = true
}

variable "workflow_run_id" {
  description = "Unique ID for the current workflow run"
  type        = string
  default     = "manual-run"  # Default for manual runs
}

variable "allowed_ingress_cidrs" {
  description = "CIDR blocks allowed to reach SSH (22), RDP (3389), SMB (445), and WinRM (5985-5986). CI sets this to the runner public IP as a /32."
  type        = list(string)

  validation {
    condition = length(var.allowed_ingress_cidrs) > 0 && alltrue([
      for cidr in var.allowed_ingress_cidrs : cidr != "0.0.0.0/0" && cidr != "::/0"
    ])
    error_message = "allowed_ingress_cidrs must be non-empty and must not contain 0.0.0.0/0 or ::/0."
  }
} 