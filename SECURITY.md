# Security Policy

## Supported versions

Security fixes are applied on the default branch.

## Reporting a vulnerability

Report security issues privately through [GitHub Security Advisories](https://github.com/NotTo60/HAI/security/advisories/new).

Do not open a public GitHub issue for a suspected vulnerability.

Include the affected component, the impact, and a way to reproduce the problem. We will acknowledge the report and follow up with a fix or a mitigation.

## Credentials and CI

Do not commit credentials, private keys, passwords, or cloud secrets. Workflows in this repository provision short-lived AWS instances. Treat workflow logs and artifacts as sensitive until they have been deleted, and rotate any credential that has appeared in a log or artifact.
