# MeelMate ERP V2 Project

- **Product:** MeelMate (same brand as v1; reuse logos in `brand/`)
- **Company:** MeelMate
- **Branch:** `v2/foundation` (orphan — no code from `staging`)
- **Stack:** Django + DRF modular monolith, API `/api/v1/`; Next.js UI in `web/` (`/pos` `/kds` `/admin` `/superadmin`)
- **Tenancy:** shared DB/schema, `tenant_id` on scoped models
- **Region:** India-first (GST via TaxProfile), global-ready (currency code, UTC, i18n wrappers)
- **Repo remote:** GitLab `minhajsinan/meelmate` (`origin`); GitHub kept as `github` if needed
- **V1 note:** OrderMate/MeelMate on `staging` remains separate; do not merge until intentional
- **Staging SHA at branch cut:** see `docs/v2/STAGING_REF.txt`
