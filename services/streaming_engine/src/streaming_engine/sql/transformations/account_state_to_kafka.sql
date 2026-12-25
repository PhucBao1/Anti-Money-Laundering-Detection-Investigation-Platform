INSERT INTO account_state_sink
SELECT account, out_degree, out_amount, in_degree, in_amount
FROM account_state;
