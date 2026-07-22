-- Account segmentation for analyst triage and differential transaction limits.
--
-- The tier is driven by STRUCTURE — fan-out, fan-in, cross-bank behaviour — and not
-- by the account's own laundering history. Two reasons. A tier computed from the
-- label only ever re-identifies the accounts already caught, which is useless for
-- finding the next mule. And this table is read by humans, who need the tier to say
-- something they can act on.
--
-- laundering_tx_count is carried for investigation, and is deliberately absent from
-- the CASE below.
{{ config(materialized='table') }}

WITH profile AS (
    SELECT * FROM {{ ref('int_account_risk_profile') }}
)

SELECT
    account,

    sent_tx_count,
    received_tx_count,
    sent_amount,
    received_amount,
    distinct_receivers,
    distinct_senders,
    distinct_receiver_banks,
    laundering_tx_count,

    CASE
        WHEN sent_tx_count > 0
            THEN ROUND(cross_bank_tx_count * 1.0 / sent_tx_count, 4)
        ELSE 0
    END                                     AS cross_bank_ratio,

    -- Fan-out (SCATTER) and fan-in (GATHER) are symmetric here on purpose: a mule
    -- collecting from fifty senders is as interesting as a hub paying fifty.
    CASE
        WHEN distinct_receivers >= 50 OR distinct_senders >= 50 THEN 'HIGH'
        WHEN distinct_receivers >= 15 OR distinct_senders >= 15 THEN 'MEDIUM'
        WHEN distinct_receivers >= 5  OR distinct_senders >= 5  THEN 'LOW'
        ELSE 'MINIMAL'
    END                                     AS structural_risk_tier,

    CURRENT_TIMESTAMP                       AS computed_at

FROM profile
WHERE account IS NOT NULL
