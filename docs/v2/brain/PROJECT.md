# MeelMate ERP V2 Project

- **Product:** MeelMate (same brand as v1; reuse logos in `brand/`)
- **Company:** Danvelo Technologies
- **Branch:** `v2/foundation` (orphan — no code from `staging`)
- **Stack:** Django + DRF modular monolith, API `/api/v1/`; Next.js consumers later
- **Tenancy:** shared DB/schema, `tenant_id` on scoped models
- **Region:** India-first (GST via TaxProfile), global-ready (currency code, UTC, i18n wrappers)
- **Repo remote:** `restaurant-management` (GitHub)
- **V1 note:** OrderMate/MeelMate on `staging` remains separate; do not merge until intentional
- **Staging SHA at branch cut:** see `docs/v2/STAGING_REF.txt`
