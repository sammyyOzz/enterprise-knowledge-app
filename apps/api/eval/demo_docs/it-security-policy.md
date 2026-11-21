# IT Security Policy

Aldermoor Systems. Version 2.4, effective 1 February 2026. Owner: Security team.

## 1. Accounts and passwords

Passwords must be at least 14 characters long and must be unique to each system. All employees must use VaultKey, the company password manager. Passwords are changed only when a compromise is suspected, not on a fixed schedule.

Multi-factor authentication (MFA) is required on every company system. Administrators must use hardware security keys (FIDO2) instead of phone-based codes.

## 2. Laptops and devices

All company laptops must have full-disk encryption turned on. Screens lock automatically after 5 minutes of inactivity. USB storage devices are blocked by default; request an exception with Form SEC-9.

To check that disk encryption is on for a Mac, run this command in Terminal:

```bash
fdesetup status
```

Report a lost or stolen device to the Security Desk within 2 hours. Email security@aldermoor.example or call extension 5000.

## 3. Patching and vulnerabilities

Critical vulnerabilities must be patched within 72 hours. High-severity vulnerabilities must be patched within 14 days. Medium and low severity vulnerabilities must be patched within 30 days.

## 4. Data classification

Company data has four levels: Public, Internal, Confidential and Restricted. Restricted data (customer personal data, payroll and financial records) must never be stored on personal devices or sent through personal email accounts.

## 5. Software and vendors

New software must be approved by the Security team before it is installed. Request approval with Form SEC-7. Vendors that handle Confidential or Restricted data need a security review.

## 6. Incident response

Incidents are rated SEV1 (service outage or data breach), SEV2 (major degradation) or SEV3 (minor issue). For a SEV1 incident, the on-call incident commander must be engaged within 15 minutes. Do not investigate a suspected breach yourself; report it to the Security Desk.

*Sample data for demonstration. Aldermoor Systems is a fictional company.*
