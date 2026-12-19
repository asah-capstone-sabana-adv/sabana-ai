# Router v3 backup

Router locked on dataset v3 (564 training questions, threshold 0.80), kept for rollback after the
router was relocked on dataset v3.1 on 20 Dec 2026. `router_config.json` here still holds the
one-time test result on the v3 test set (`test_metrics`, run on 19 Dec 2026), which is the held-out
baseline of the assistant router.

To roll back, copy both files back to `app/model/` and redeploy; the loader checks that
`artifact_sha256` matches `router.joblib`.
