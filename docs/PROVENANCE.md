# Provenance and publication boundary

This repository is a reconstructed, sanitized engineering export. It combines
original project code, configuration examples, synthetic fixtures, third-party
notices, and integration material derived from an observed local installation.

## Material covered by this repository's license

The root `LICENSE` applies only to original material for which the repository
owner holds the necessary rights. Third-party components, fonts, dependencies,
and notices retain their own licenses.

## SpiderFoot boundary

SpiderFoot itself is not vendored here. Files under `integrations/spiderfoot/`
are integration notes or candidate patches and must not be presented as the
code running on a real installation. Compatibility checks in `VALIDATION.md`
are not proof of authorship, deployment, or a right to redistribute an upstream
work.

Before reusing or publishing any candidate patch outside this repository:

1. identify its author and source commit;
2. compare it with the relevant upstream license and notices;
3. preserve required attribution;
4. record the review result next to the file.

Until those checks are documented, the candidate material is **unverified for
redistribution**. The rest of the repository must not imply otherwise.

## Operational evidence

Paths, service states and validation results describe a bounded historical
snapshot. They do not prove the current state of another machine or deployment.
No credentials, live databases, personal case data, recordings or production
logs are intended to be part of this export.
